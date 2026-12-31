import json
import os
import re
import threading
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ["PICCIE_CAMERA"] = "mock"

TEST_SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAID7xmMhz1/FKQxq0ML54lMRKG/th7+UEMiaq7HLEJHNC test-deploy"

from engine.api.routes import router
from engine.camera import CameraService
from engine.capture_delivery import CaptureDelivery
from engine.config import ConfigStore
from engine.storage import Storage
from engine.templates import TemplateRegistry
from engine.upload_queue import UploadQueue


class FakeUploadQueue:
    cloud_health = (True, None)
    carry_out_deletion = UploadQueue.carry_out_deletion

    def enqueue_best_effort(self, _job):
        return True

    def retry_pending_deletions_async(self):
        return None

    def check_cloud_health(self):
        return self.cloud_health

    def check_cloud_health_async(self):
        return None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PICCIE_ONBOARDING_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("engine.config.LOCAL_CONFIG_PATH", tmp_path / "local.json")
    monkeypatch.setattr(
        "engine.ssh_access.AUTHORIZED_KEYS_PATH",
        tmp_path / "ssh" / "authorized_keys",
    )
    monkeypatch.setattr("engine.storage.DATA_DIR", tmp_path)

    app = FastAPI()
    app.include_router(router)
    app.state.config_store = ConfigStore(tmp_path / "config.json")
    app.state.storage = Storage(tmp_path / "piccie.db", tmp_path / "events")
    app.state.templates = TemplateRegistry(custom_templates_dir=tmp_path / "templates")
    app.state.camera = CameraService()
    app.state.upload_queue = FakeUploadQueue()
    app.state.capture_delivery = CaptureDelivery(
        app.state.storage,
        app.state.camera,
        app.state.templates,
        app.state.upload_queue,
    )
    app.state.admin_tokens = set()
    app.state.onboarding_lock = threading.Lock()
    app.state.kiosk_watchdog = None
    try:
        with TestClient(app) as test_client:
            yield test_client, app
    finally:
        app.state.camera.close()


def test_operator_auth_event_and_capture_flow(client):
    test_client, app = client
    app.state.storage.event_list_repaired = True
    status = test_client.get("/api/status").json()
    assert status["event_list_repaired"] is True
    assert status["version"] == (Path(__file__).parents[1] / "VERSION").read_text().strip()
    assert status["build"]
    app.state.config_store.set_admin_pin("2468")
    event_body = {
        "name": "Launch test",
        "line1": "SAM & ALEX",
        "line2": "WEDDING",
        "date": "2099-08-01",
        "ends_at": "2099-08-01T23:00:00",
        "date_separator": "/",
        "template_id": "classic",
    }

    assert test_client.post("/api/events", json=event_body).status_code == 401
    assert test_client.post("/api/admin/unlock", json={"pin": "123"}).status_code == 422
    assert test_client.post("/api/admin/unlock", json={"pin": "12345"}).status_code == 422
    assert test_client.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 401
    token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    headers = {"X-Admin-Token": token}

    created = test_client.post("/api/events", json=event_body, headers=headers)
    assert created.status_code == 200
    event = created.json()
    assert event["date_separator"] == "/"
    assert event["ends_at"] == "2099-08-01T23:00:00"
    assert event["concluded"] is False

    active = test_client.put(
        "/api/admin/active-event",
        json={"event_id": event["id"]},
        headers=headers,
    )
    assert active.status_code == 200
    assert test_client.get("/api/status").json()["active_event_id"] == event["id"]

    started = test_client.post(f"/api/events/{event['id']}/sessions")
    assert started.status_code == 200
    session_id = started.json()["id"]
    for index in (1, 2, 3):
        capture = test_client.post(f"/api/sessions/{session_id}/capture/{index}")
        assert capture.status_code == 200
        assert capture.json()["local_url"].endswith(f"/photos/{index}")

    finalized = test_client.post(f"/api/sessions/{session_id}/finalize")
    assert finalized.status_code == 200
    assert finalized.json()["strip_local_url"].endswith("/strip")
    assert test_client.get(finalized.json()["strip_local_url"]).status_code == 200
    assert app.state.storage.get_event(event["id"]).photo_count == 1

    # Simulate power loss after strip.jpg was atomically written but before the
    # final DB/meta transaction completed. Retrying must repair, not double count.
    with app.state.storage._connect() as conn:
        conn.execute(
            "UPDATE sessions SET finalized_at = NULL WHERE id = ?", (session_id,)
        )
        conn.execute(
            "UPDATE events SET photo_count = 0 WHERE id = ?", (event["id"],)
        )
    app.state.storage.session_meta_path(
        app.state.storage.get_session(session_id)
    ).unlink(missing_ok=True)
    repaired = test_client.post(f"/api/sessions/{session_id}/finalize")
    assert repaired.status_code == 200
    assert app.state.storage.get_event(event["id"]).photo_count == 1
    assert app.state.storage.get_session_meta(
        app.state.storage.get_session(session_id)
    )["r2_target"].endswith(":launch-test-strip-00001")

    cleared = test_client.put(
        "/api/admin/active-event", json={"event_id": None}, headers=headers
    )
    assert cleared.status_code == 200


def test_concluded_event_cannot_launch_or_start_session(client):
    test_client, app = client
    event = app.state.storage.create_event(
        "Old event", "2020-01-01", "classic", ends_at="2020-01-01T20:00:00"
    )
    response = test_client.put("/api/admin/active-event", json={"event_id": event.id})
    assert response.status_code == 409
    assert "concluded" in response.json()["detail"]
    assert test_client.post(f"/api/events/{event.id}/sessions").status_code == 409


def test_operator_can_delete_one_gallery_strip_without_removing_others(client):
    test_client, app = client
    from PIL import Image

    app.state.config_store.set_admin_pin("2468")
    token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    headers = {"X-Admin-Token": token}
    event = app.state.storage.create_event("Wedding", "2026-08-01", "classic")
    first = app.state.storage.create_session(event.id)
    second = app.state.storage.create_session(event.id)
    for session in (first, second):
        Image.new("RGB", (2, 6)).save(Path(session.local_path) / "strip.jpg")
        Image.new("RGB", (2, 2)).save(Path(session.local_path) / "photo-1.jpg")
        app.state.storage.mark_session_finalized(session.id)

    assert test_client.delete(f"/api/sessions/{first.id}").status_code == 401
    deleted = test_client.delete(f"/api/sessions/{first.id}", headers=headers)

    assert deleted.json() == {"ok": True, "share_disabled": False}
    assert test_client.get(f"/api/sessions/{first.id}").status_code == 404
    remaining = test_client.get(f"/api/events/{event.id}/sessions").json()
    assert [session["id"] for session in remaining] == [second.id]
    assert app.state.storage.get_event(event.id).photo_count == 1
    assert app.state.storage.pending_r2_deletions() == [
        f"named-event-session:{event.id}:{first.id}:{event.r2_folder}:wedding-strip-00001",
        f"event-archive:{event.id}",
        f"named-event-archive:{event.id}:{event.r2_folder}",
    ]
    assert test_client.delete(f"/api/sessions/{first.id}", headers=headers).status_code == 404


def test_guest_qr_uses_direct_private_r2_page(client):
    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2026-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    signed_url = (
        "https://acct.r2.cloudflarestorage.com/photos/events/event/session/index.html"
        "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=long"
    )
    app.state.storage.update_session_upload(
        session.id,
        "complete",
        signed_url,
    )

    response = test_client.get(f"/api/sessions/{session.id}")
    qr_url = response.json()["guest_qr_url"]

    assert qr_url == signed_url
    assert qr_url.startswith("https://")
    assert "192.168." not in qr_url
    assert "localhost" not in qr_url


def test_expired_guest_link_is_not_offered_as_a_qr_code(client):
    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2026-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    expired = "https://r2.example/s?X-Amz-Date=20200101T000000Z&X-Amz-Expires=604800"
    app.state.storage.update_session_upload(session.id, "complete", expired)

    strip = test_client.get(f"/api/sessions/{session.id}").json()

    assert strip["guest_qr_url"] is None
    assert strip["r2_strip_url"] == expired  # still says the strip was uploaded


def test_qr_endpoint_renders_signed_r2_link_locally(client):
    test_client, _app = client
    signed_url = (
        "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/"
        "piccie-photos/events/11111111-1111-4111-8111-111111111111/sessions/"
        "22222222-2222-4222-8222-222222222222/index.html"
        "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
        "&X-Amz-Content-Sha256=UNSIGNED-PAYLOAD"
        "&X-Amz-Credential=CFEXAMPLEKEY12345%2F20260801%2Fauto%2Fs3%2Faws4_request"
        "&X-Amz-Date=20260801T120000Z"
        "&X-Amz-Expires=604800"
        "&X-Amz-Signature=8c3ac40fa6c83d64b4516e0c9e5fa94c998bb79131be9ddadf90cefc5ec31033"
        "&X-Amz-SignedHeaders=host&x-id=GetObject"
    )

    response = test_client.get(
        "/api/qr",
        params={"data": signed_url},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    image = cv2.imdecode(np.frombuffer(response.content, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    decoded, _points, _straight = cv2.QRCodeDetector().detectAndDecode(image)
    assert decoded == signed_url


def test_degraded_storage_blocks_capture_session(client, monkeypatch):
    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    monkeypatch.setattr("engine.capture_delivery.data_degraded", lambda: True)

    response = test_client.post(f"/api/events/{event.id}/sessions")

    assert response.status_code == 503
    assert "degraded" in response.json()["detail"]


def test_preflight_checks_capture_and_guest_delivery(client, monkeypatch):
    test_client, app = client
    monkeypatch.setattr("engine.api.routes.current_ssid", lambda: "Venue")

    ready = test_client.post("/api/admin/preflight").json()
    assert ready["ready"] is True
    assert ready["capture_ready"] is True
    assert ready["r2_reachable"] is True

    app.state.upload_queue.cloud_health = (False, "R2 unavailable")
    not_ready = test_client.post("/api/admin/preflight").json()
    assert not_ready["ready"] is False
    assert not_ready["capture_ready"] is True
    assert "R2 unavailable" in not_ready["warnings"][0]

    monkeypatch.setattr(
        app.state.camera,
        "capture_to_file",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("sensor stalled")),
    )
    camera_failed = test_client.post("/api/admin/preflight").json()
    assert camera_failed["capture_ready"] is False
    assert camera_failed["camera_available"] is False
    assert "sensor stalled" in camera_failed["errors"][0]


def test_performance_mode_requires_matching_device_and_warning(client, monkeypatch):
    test_client, app = client
    applied = []
    monkeypatch.setattr("engine.api.routes.detect_device", lambda: "pi4")
    monkeypatch.setattr("engine.api.routes.detected_memory_gb", lambda: 4)
    monkeypatch.setattr(
        "engine.api.routes.apply_performance_profile",
        lambda device, mode: applied.append((device, mode)),
    )

    settings = test_client.get("/api/settings/performance").json()
    assert settings["detected_device"] == "pi4"
    assert settings["detected_memory_gb"] == 4
    assert settings["mode"] == "standard"

    assert test_client.put(
        "/api/settings/performance",
        json={"device": "pi4", "mode": "performance"},
    ).status_code == 422
    assert test_client.put(
        "/api/settings/performance",
        json={"device": "pi5", "mode": "standard"},
    ).status_code == 409

    changed = test_client.put(
        "/api/settings/performance",
        json={
            "device": "pi4",
            "mode": "performance",
            "warning_acknowledged": True,
        },
    )
    assert changed.json() == {"ok": True, "restarting": True}
    assert applied == [("pi4", "performance")]
    assert app.state.config_store.ensure().performance_mode == "performance"


def test_operator_can_update_pin_from_settings(client):
    test_client, app = client
    app.state.config_store.set_admin_pin("2468")
    old_token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    old_headers = {"X-Admin-Token": old_token}

    assert test_client.get("/api/settings/access").status_code == 401
    access = test_client.get("/api/settings/access", headers=old_headers)
    assert access.status_code == 200
    assert access.json()["ssh_key_configured"] is False

    invalid_pin = test_client.put(
        "/api/settings/access/pin",
        json={"pin": "12345"},
        headers=old_headers,
    )
    assert invalid_pin.status_code == 422

    changed = test_client.put(
        "/api/settings/access/pin",
        json={"pin": "8642"},
        headers=old_headers,
    )
    assert changed.status_code == 200
    new_headers = {"X-Admin-Token": changed.json()["token"]}
    assert test_client.get("/api/settings/access", headers=old_headers).status_code == 401
    assert test_client.get("/api/settings/access", headers=new_headers).status_code == 200

    assert test_client.post("/api/admin/unlock", json={"pin": "2468"}).status_code == 401
    assert test_client.post("/api/admin/unlock", json={"pin": "8642"}).status_code == 200


def test_safe_shutdown_requires_operator_and_schedules_poweroff(client, monkeypatch):
    test_client, app = client
    scheduled = []
    app.state.config_store.set_admin_pin("2468")
    monkeypatch.setattr(
        "engine.api.routes.schedule_poweroff", lambda: scheduled.append(True)
    )

    assert test_client.post("/api/system/shutdown").status_code == 401
    token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    response = test_client.post(
        "/api/system/shutdown", headers={"X-Admin-Token": token}
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "shutting_down": True}
    assert scheduled == [True]


def test_safe_shutdown_reports_helper_failure(client, monkeypatch):
    test_client, _app = client

    def fail():
        raise RuntimeError("systemd refused shutdown")

    monkeypatch.setattr("engine.api.routes.schedule_poweroff", fail)
    response = test_client.post("/api/system/shutdown")

    assert response.status_code == 500
    assert response.json()["detail"] == "systemd refused shutdown"


def test_system_update_needs_the_pin_and_shows_progress(client, monkeypatch, tmp_path):
    test_client, app = client
    app.state.config_store.set_admin_pin("2468")
    calls = []

    class Done:
        returncode = 0

    monkeypatch.setattr("engine.os_update.HELPER", str(tmp_path))
    monkeypatch.setattr("engine.os_update.IMAGE_VERSION_FILE", tmp_path / "VERSION")
    monkeypatch.setattr("engine.os_update._check", lambda _force: None)
    monkeypatch.setattr("engine.os_update._latest", {"version": "1.10.0", "size_mb": 1016})
    monkeypatch.setattr("engine.os_update.subprocess.run", lambda command, **_kwargs: calls.append(command) or Done)
    monkeypatch.setattr("engine.api.routes.DATA_DIR", tmp_path)
    (tmp_path / "VERSION").write_text("1.9.0\n")

    assert test_client.get("/api/system/update").status_code == 401
    assert test_client.post("/api/system/update/start").status_code == 401
    assert calls == []

    token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    headers = {"X-Admin-Token": token}
    status = test_client.get("/api/system/update", headers=headers).json()
    assert (status["available"], status["phase"]) == (True, "idle")
    assert test_client.post("/api/system/update/confirm", headers=headers).status_code == 422
    assert test_client.post("/api/system/update/start", headers=headers).status_code == 200
    assert calls[-1] == ["sudo", "-n", str(tmp_path), "start"]

    (tmp_path / "update").mkdir()
    (tmp_path / "update" / "state.json").write_text('{"phase": "downloading", "progress": 40}')
    assert test_client.get("/api/system/update", headers=headers).json()["progress"] == 40
    Done.returncode = 3  # the installer died without a word
    assert test_client.get("/api/system/update", headers=headers).json()["phase"] == "failed"


def test_phone_studio_pairs_installs_and_archives_template(client, monkeypatch):
    test_client, app = client
    monkeypatch.setattr("engine.api.routes._lan_ip", lambda: "192.168.1.40")
    pairing = test_client.post("/api/templates/pair")
    assert pairing.status_code == 200
    assert pairing.json()["url"].startswith("http://192.168.1.40:8080/studio.html#token=")
    token = pairing.json()["url"].split("#token=", 1)[1]
    headers = {"X-Studio-Token": token}
    bootstrap = test_client.get("/api/studio/bootstrap", headers=headers)
    assert bootstrap.status_code == 200
    assert any(font["id"] == "playfair-display" for font in bootstrap.json()["fonts"])
    assert any(font["id"] == "dancing-script" for font in bootstrap.json()["fonts"])
    assert len(bootstrap.json()["fonts"]) >= 20

    installed = test_client.post(
        "/api/studio/templates",
        headers=headers,
        json={
            "name": "Phone template",
            "background": "#ffffff",
            "assets": [],
            "layers": [{
                "id": "heading",
                "type": "text",
                "source": "line1",
                "x": 50,
                "y": 1380,
                "w": 500,
                "h": 90,
                "font": "sans",
                "font_size": 60,
                "fill": "#29231e",
                "align": "center",
            }],
        },
    )
    assert installed.status_code == 200
    template_id = installed.json()["id"]
    event = app.state.storage.create_event("Uses custom", "2026-08-01", template_id)
    archived = test_client.post(f"/api/templates/{template_id}/archive")
    assert archived.status_code == 200
    assert archived.json()["archived"] is True
    assert app.state.templates.load(event.template_id).archived is True
    assert test_client.delete(f"/api/templates/{template_id}").status_code == 409

    restored = test_client.post(f"/api/templates/{template_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["archived"] is False
    assert app.state.templates.load(template_id).archived is False

    assert installed.json()["created_at"]
    assert test_client.delete("/api/templates/classic").status_code == 400
    # Once no event uses it, an active custom template deletes without archiving first.
    assert test_client.delete(f"/api/events/{event.id}").status_code == 200
    assert test_client.delete(f"/api/templates/{template_id}").status_code == 204
    with pytest.raises(FileNotFoundError):
        app.state.templates.load(template_id)

    # Deleted while the phone still had it open.
    assert test_client.put(f"/api/studio/templates/{template_id}", headers=headers, json={}).status_code == 404

    replacement = test_client.post("/api/templates/pair")
    replacement_token = replacement.json()["url"].split("#token=", 1)[1]
    assert replacement_token != token
    assert test_client.get("/api/studio/bootstrap", headers=headers).status_code == 401
    assert test_client.get(
        "/api/studio/bootstrap",
        headers={"X-Studio-Token": replacement_token},
    ).status_code == 200


def test_phone_studio_edits_a_saved_template(client):
    test_client, app = client
    headers = {"X-Studio-Token": test_client.post("/api/templates/pair").json()["url"].split("#token=", 1)[1]}
    shape = {"id": "bar", "type": "shape", "x": 0, "y": 1400, "w": 600, "h": 40, "fill": "#df6c3f", "radius": 0}
    body = {"name": "Party", "background": "#ffffff", "assets": [], "layers": [shape]}
    saved = test_client.post("/api/studio/templates", headers=headers, json=body).json()
    url = f"/api/studio/templates/{saved['id']}"
    event = app.state.storage.create_event("Uses it", "2099-08-01", saved["id"])

    opened = test_client.get(url, headers=headers).json()
    assert opened == {**body, "created_at": saved["created_at"]}
    opened["background"] = "#2f4a6b"
    updated = test_client.put(url, headers=headers, json=opened)
    assert updated.status_code == 200
    assert updated.json()["id"] == saved["id"]
    # The phone tells by this that its unsaved changes belong to an older version.
    assert updated.json()["created_at"] > saved["created_at"]
    assert app.state.templates.load(event.template_id).colors["strip_background"] == "#2f4a6b"
    assert len([item for item in app.state.templates.list_templates() if item.custom]) == 1

    assert test_client.put(url, headers=headers, json={**body, "layers": []}).status_code == 400
    for call in (test_client.get, lambda path, headers: test_client.put(path, headers=headers, json=body)):
        assert call("/api/studio/templates/classic", headers=headers).status_code == 404
        assert call("/api/studio/templates/gone", headers=headers).status_code == 404
        assert call(url, headers={"X-Studio-Token": "wrong"}).status_code == 401


def test_phone_saves_land_in_order_and_never_revive_a_deleted_template(client, monkeypatch):
    test_client, app = client
    headers = {"X-Studio-Token": test_client.post("/api/templates/pair").json()["url"].split("#token=", 1)[1]}
    shape = {"id": "bar", "type": "shape", "x": 0, "y": 1400, "w": 600, "h": 40, "fill": "#df6c3f", "radius": 0}
    body = {"name": "Party", "background": "#ffffff", "assets": [], "layers": [shape]}
    template_id = test_client.post("/api/studio/templates", headers=headers, json=body).json()["id"]
    url = f"/api/studio/templates/{template_id}"

    install, started, finish = app.state.templates.install, threading.Event(), threading.Event()

    def slow_install(folder, *args, **kwargs):  # Stands in for a slow font download.
        if not started.is_set():
            started.set()
            finish.wait(5)
        install(folder, *args, **kwargs)

    monkeypatch.setattr(app.state.templates, "install", slow_install)
    save = lambda colour: test_client.put(url, headers=headers, json={**body, "background": colour})  # noqa: E731
    first, second = (threading.Thread(target=save, args=(colour,)) for colour in ("#111111", "#222222"))
    first.start()
    assert started.wait(5)
    second.start()
    second.join(0.3)
    finish.set()
    first.join(5)
    second.join(5)
    assert app.state.templates.load(template_id).colors["strip_background"] == "#222222"

    def deleted_meanwhile(folder, *args, **kwargs):
        assert test_client.delete(f"/api/templates/{template_id}").status_code == 204
        install(folder, *args, **kwargs)

    monkeypatch.setattr(app.state.templates, "install", deleted_meanwhile)
    assert save("#333333").status_code == 404
    assert not [item for item in app.state.templates.list_templates() if item.custom]


VALID_R2 = {
    "account_id": "0123456789ABCDEF0123456789abcdef",
    "access_key_id": "access-key-id-0001",
    "secret_access_key": "s" * 40,
    "bucket": "photo-strips",
    "jurisdiction": "default",
}


def _phone(test_client, admin_headers=None):
    link = test_client.post("/api/setup-link", headers=admin_headers or {})
    assert link.status_code == 200
    return {"X-Setup-Code": link.json()["code"]}


def test_phone_setup_connects_r2_and_finishes_onboarding(client, monkeypatch, tmp_path):
    test_client, app = client
    probed = []
    monkeypatch.setattr("engine.api.routes._r2_probe", probed.append)
    monkeypatch.setattr("engine.provisioning._r2_probe", lambda _config: None)
    connection = {"ssid": None}
    monkeypatch.setattr("engine.api.routes.current_ssid", lambda: connection["ssid"])

    assert test_client.get("/api/setup/state").status_code == 401
    link = test_client.post("/api/setup-link").json()
    assert re.fullmatch(r"[a-z2-9]{4}-[a-z2-9]{4}", link["code"])
    assert link["link"] == f"{link['url']}#{link['code']}"
    # A kiosk reload must keep the code an open phone page is already using.
    assert test_client.post("/api/setup-link").json()["code"] == link["code"]
    phone = {"X-Setup-Code": link["code"]}
    assert test_client.get("/api/setup/state", headers={"X-Setup-Code": "wrong-code"}).status_code == 401
    assert test_client.get("/api/setup/state", headers=phone).json()["r2"] is None

    invalid_pin = test_client.post("/api/setup/finish", json={"admin_pin": "12345"}, headers=phone)
    assert invalid_pin.status_code == 422
    no_wifi = test_client.post("/api/setup/finish", json={"admin_pin": "2468"}, headers=phone)
    assert "Wi-Fi first" in no_wifi.json()["detail"]
    connection["ssid"] = "Venue"
    no_r2 = test_client.post("/api/setup/finish", json={"admin_pin": "2468"}, headers=phone)
    assert no_r2.status_code == 400
    assert "Connect Cloudflare R2 first" in no_r2.json()["detail"]

    bad = test_client.post("/api/setup/r2", json={**VALID_R2, "account_id": "short"}, headers=phone)
    assert bad.status_code == 400
    assert "Account ID" in bad.json()["detail"]
    assert probed == []

    saved = test_client.post("/api/setup/r2", json=VALID_R2, headers=phone)
    assert saved.status_code == 200
    assert saved.json()["r2"] == {
        "account_id": VALID_R2["account_id"].lower(),
        "bucket": "photo-strips",
        "jurisdiction": "default",
    }
    assert VALID_R2["secret_access_key"] not in saved.text
    assert probed[0].secret_key == VALID_R2["secret_access_key"]
    assert (tmp_path / "local.json").stat().st_mode & 0o777 == 0o600
    assert test_client.get("/api/status").json()["r2_configured"] is True

    completed = test_client.post(
        "/api/setup/finish",
        json={"admin_pin": "2468", "ssh_authorized_key": TEST_SSH_KEY},
        headers=phone,
    )
    assert completed.status_code == 200
    assert (tmp_path / ".provisioned").exists()
    assert (tmp_path / "ssh" / "authorized_keys").read_text() == TEST_SSH_KEY + "\n"
    assert app.state.config_store.ensure().r2.bucket == "photo-strips"
    assert test_client.post("/api/admin/unlock", json={"pin": "2468"}).status_code == 200
    # Finishing setup retires the code.
    assert test_client.get("/api/setup/state", headers=phone).status_code == 401


def test_setup_can_be_finished_after_a_power_cut_that_saved_the_pin(client, monkeypatch, tmp_path):
    test_client, app = client
    monkeypatch.setenv("PICCIE_ONBOARDING", "1")
    monkeypatch.setattr("engine.api.routes.appliance_qemu", lambda: False)
    monkeypatch.setattr("engine.api.routes._r2_probe", lambda _config: None)
    monkeypatch.setattr("engine.api.routes.current_ssid", lambda: "Venue")
    phone = _phone(test_client)
    assert test_client.post("/api/setup/r2", json=VALID_R2, headers=phone).status_code == 200

    def power_cut(*_args):
        raise OSError("power cut")

    with monkeypatch.context() as interrupted:
        interrupted.setattr("engine.provisioning.write_text_atomic", power_cut)
        test_client.post("/api/setup/finish", json={"admin_pin": "2468"}, headers=phone)
    assert app.state.config_store.ensure().admin_pin_set
    assert not (tmp_path / ".provisioned").exists()

    phone = _phone(test_client)
    finished = test_client.post("/api/setup/finish", json={"admin_pin": "1357"}, headers=phone)
    assert finished.status_code == 200
    # From here on the PIN is needed, and setup cannot be run a second time.
    assert test_client.post("/api/setup-link").status_code == 401
    token = test_client.post("/api/admin/unlock", json={"pin": "1357"}).json()["token"]
    phone = _phone(test_client, {"X-Admin-Token": token})
    again = test_client.post("/api/setup/finish", json={"admin_pin": "0000"}, headers=phone)
    assert again.status_code == 409


def test_phone_setup_refuses_keys_that_cannot_delete_public_copies(client, monkeypatch, tmp_path):
    test_client, _app = client
    phone = _phone(test_client)
    monkeypatch.setattr("engine.api.routes._r2_probe", lambda _config: RuntimeError("AccessDenied"))
    refused = test_client.post("/api/setup/r2", json=VALID_R2, headers=phone)
    assert refused.status_code == 400
    assert "read and write photo-strips" in refused.json()["detail"]
    assert not (tmp_path / "local.json").exists()


def test_phone_setup_rejected_r2_keys_are_not_saved(client, monkeypatch, tmp_path):
    test_client, _app = client

    def failing_probe(_config):
        raise RuntimeError("guest link unavailable")

    monkeypatch.setattr("engine.api.routes._r2_probe", failing_probe)
    response = test_client.post("/api/setup/r2", json=VALID_R2, headers=_phone(test_client))

    assert response.status_code == 400
    assert "guest link unavailable" in response.json()["detail"]
    assert not (tmp_path / "local.json").exists()


def test_phone_setup_explains_common_r2_mistakes(client, monkeypatch):
    from botocore.exceptions import ClientError

    test_client, _app = client

    def wrong_secret(_config):
        raise ClientError({"Error": {"Code": "SignatureDoesNotMatch"}}, "PutObject")

    monkeypatch.setattr("engine.api.routes._r2_probe", wrong_secret)
    response = test_client.post("/api/setup/r2", json=VALID_R2, headers=_phone(test_client))

    assert response.json()["detail"] == "The Secret Access Key doesn't match the Access Key ID."


def test_phone_setup_custom_domain_needs_a_second_bucket(client, monkeypatch, tmp_path):
    test_client, app = client
    phone = _phone(test_client)
    no_r2 = test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "piccie-links", "public_domain": "piccie.link"},
        headers=phone,
    )
    assert "Connect Cloudflare R2 first" in no_r2.json()["detail"]
    monkeypatch.setattr("engine.api.routes._r2_probe", lambda _config: None)
    assert test_client.post("/api/setup/r2", json=VALID_R2, headers=phone).status_code == 200

    same = test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "photo-strips", "public_domain": "piccie.link"},
        headers=phone,
    )
    assert same.status_code == 400
    assert "second bucket" in same.json()["detail"]
    bad = test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "piccie-links", "public_domain": "not a domain"},
        headers=phone,
    )
    assert bad.status_code == 400

    checked = []
    monkeypatch.setattr(
        "engine.api.routes.R2Uploader.check_public_domain",
        lambda self: checked.append(self.config),
    )
    on = test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "piccie-links", "public_domain": "https://Piccie.link/"},
        headers=phone,
    )
    assert on.status_code == 200
    assert on.json()["domain"] == {"public_bucket": "piccie-links", "public_domain": "piccie.link"}
    assert checked[0].public_domain == "piccie.link"
    secret = app.state.config_store.r2_from_local().link_secret
    assert len(secret) >= 32

    off = test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "piccie-links", "public_domain": ""},
        headers=phone,
    )
    stored = app.state.config_store.r2_from_local()
    assert off.json()["domain"]["public_domain"] == ""
    # Kept so deleting a strip still removes its public copy.
    assert (stored.public_bucket, stored.link_secret) == ("piccie-links", secret)
    test_client.post(
        "/api/setup/domain",
        json={"public_bucket": "piccie-links", "public_domain": "piccie.link"},
        headers=phone,
    )
    assert app.state.config_store.r2_from_local().link_secret == secret


def test_phone_setup_link_needs_the_operator_pin_after_setup(client):
    test_client, app = client
    app.state.config_store.set_admin_pin("2468")
    assert test_client.post("/api/setup-link").status_code == 401
    token = test_client.post("/api/admin/unlock", json={"pin": "2468"}).json()["token"]
    admin = {"X-Admin-Token": token}
    phone = _phone(test_client, admin)

    saved = test_client.post("/api/setup/ssh", json={"ssh_authorized_key": TEST_SSH_KEY}, headers=phone)
    assert saved.json()["ssh_authorized_key"] == TEST_SSH_KEY
    invalid = test_client.post("/api/setup/ssh", json={"ssh_authorized_key": "not-a-key"}, headers=phone)
    assert invalid.status_code == 422

    assert test_client.delete("/api/setup-link", headers=admin).status_code == 204
    assert test_client.get("/api/setup/state", headers=phone).status_code == 401


# Everything guests, the kiosk screens and the sign-in itself need without the PIN.
PUBLIC_ROUTES = {
    "GET /api/status",
    "POST /api/admin/unlock",
    "GET /api/wifi/networks",
    "GET /api/settings/camera",
    "GET /api/settings/performance",
    "GET /api/events",
    "GET /api/events/{event_id}",
    "GET /api/events/{event_id}/share/progress",
    "GET /api/events/{event_id}/sessions",
    "POST /api/events/{event_id}/sessions",
    "GET /api/templates",
    "GET /api/templates/{template_id}/preview",
    "GET /api/sessions/{session_id}",
    "GET /api/sessions/{session_id}/photos/{photo_index}",
    "GET /api/sessions/{session_id}/strip",
    "POST /api/sessions/{session_id}/capture/{photo_index}",
    "POST /api/sessions/{session_id}/finalize",
    "POST /api/kiosk/heartbeat",
    "GET /api/kiosk/status",
    "GET /api/qr",
    "GET /api/camera/frame",
    "GET /api/camera/preview",
}
# Valid bodies, because a body is checked before the PIN. Setup and Studio routes use their own code.
EVENT_BODY = {
    "name": "x", "line1": "x", "line2": "x", "date": "2099-08-01",
    "ends_at": "2099-08-01T23:00:00", "template_id": "classic",
}
ROUTE_BODIES = {
    "PUT /api/settings/access/pin": {"pin": "0000"},
    "POST /api/wifi/connect": {"ssid": "x"},
    "PUT /api/settings/performance": {"device": "pi4", "mode": "standard"},
    "POST /api/events": EVENT_BODY,
    "PATCH /api/events/{event_id}": EVENT_BODY,
    "POST /api/setup/finish": {"admin_pin": "0000"},
}


def test_every_other_route_needs_the_pin_or_a_code(client):
    test_client, app = client
    app.state.config_store.set_admin_pin("2468")
    routes = {f"{method} {route.path}" for route in router.routes for method in route.methods}
    assert PUBLIC_ROUTES <= routes

    answers = {}
    for name in routes - PUBLIC_ROUTES:
        method, path = name.split(" ")
        url = path.replace("{action}", "start")
        answers[name] = test_client.request(method, url, json=ROUTE_BODIES.get(name, {})).status_code

    assert {name: code for name, code in answers.items() if code != 401} == {}


def test_removed_setup_endpoints_are_not_exposed(client):
    test_client, _app = client
    assert test_client.post("/api/onboarding/pair").status_code == 404
    assert test_client.post("/api/onboarding/complete", json={}).status_code == 404
    assert test_client.put("/api/settings/access/ssh", json={}).status_code == 404
    assert test_client.post("/api/setup/complete", json={}).status_code == 404


def test_event_share_builds_archive_and_can_be_disabled(client, monkeypatch):
    test_client, app = client
    from engine import config as config_module

    config_module.LOCAL_CONFIG_PATH.write_text(json.dumps({
        "r2": {
            "account_id": "acct",
            "access_key": "key",
            "secret_key": "secret",
            "bucket": "photos",
        }
    }))
    event = app.state.storage.create_event("Wedding", "2026-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    from PIL import Image
    Image.new("RGB", (2, 6)).save(Path(session.local_path) / "strip.jpg")
    for photo_index in range(1, 4):
        Image.new("RGB", (2, 2)).save(
            Path(session.local_path) / f"photo-{photo_index}.jpg"
        )

    class FakeUploader:
        tokens = []
        disabled = []

        def __init__(self, _config):
            pass

        def publish_event(
            self,
            event_id,
            _name,
            _date,
            archive,
            token,
            event_folder=None,
            on_progress=None,
        ):
            from engine.api import routes

            size = archive.stat().st_size
            on_progress(size)
            assert routes.event_share_progress(event_id) == {
                "event_id": event_id, "stage": "uploading", "done": size, "total": size,
            }
            assert routes.event_share_progress("other-event") == {"stage": "idle"}
            with zipfile.ZipFile(archive) as bundle:
                assert bundle.namelist() == [
                    "strips/wedding-strip-00001.jpg",
                    "photos/wedding-strip-00001-photo-01.jpg",
                    "photos/wedding-strip-00001-photo-02.jpg",
                    "photos/wedding-strip-00001-photo-03.jpg",
                ]
            assert event_folder == event.r2_folder
            self.tokens.append(token)
            return f"https://gallery.example/g/{token}"

        def disable_share(self, event_id, token):
            self.disabled.append((event_id, token))

    monkeypatch.setattr("engine.api.routes.R2Uploader", FakeUploader)
    created = test_client.post(f"/api/events/{event.id}/share")
    assert created.status_code == 200
    assert created.json()["enabled"] is True
    assert test_client.get(f"/api/events/{event.id}/share/progress").json() == {"stage": "idle"}
    assert app.state.storage.get_event(event.id).share_token == FakeUploader.tokens[0]

    regenerated = test_client.post(f"/api/events/{event.id}/share/regenerate")
    assert regenerated.status_code == 200
    first, second = FakeUploader.tokens
    assert first != second

    disabled = test_client.delete(f"/api/events/{event.id}/share")
    assert disabled.json() == {"enabled": False, "url": None}
    assert FakeUploader.disabled == [(event.id, second)]
    assert app.state.storage.get_event(event.id).share_url is None


def test_gallery_changes_wait_for_a_running_publish(client):
    from engine.api import routes

    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    app.state.storage.create_session(event.id)
    with routes._publish_lock:
        assert test_client.post(f"/api/events/{event.id}/share").status_code == 409
        assert test_client.delete(f"/api/events/{event.id}/share").status_code == 409
        assert test_client.post(f"/api/events/{event.id}/clear-photos").status_code == 409
        assert test_client.delete(f"/api/events/{event.id}").status_code == 409
    assert len(app.state.storage.list_event_sessions(event.id)) == 1




def test_share_link_near_expiry_is_rebuilt(client, monkeypatch):
    import engine.config as config_module

    test_client, app = client
    config_module.LOCAL_CONFIG_PATH.write_text(json.dumps({
        "r2": {"account_id": "acct", "access_key": "key", "secret_key": "secret", "bucket": "photos"}
    }))
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    from PIL import Image
    Image.new("RGB", (2, 6)).save(Path(session.local_path) / "strip.jpg")
    stale = "https://r2.example/g?X-Amz-Date=20200101T000000Z&X-Amz-Expires=604800"
    app.state.storage.set_event_share(event.id, stale, f"{event.id}.old")

    class FakeUploader:
        def __init__(self, _config):
            pass

        def publish_event(self, *_args, **_kwargs):
            return "https://gallery.example/fresh"

    monkeypatch.setattr("engine.api.routes.R2Uploader", FakeUploader)

    response = test_client.post(f"/api/events/{event.id}/share")

    assert response.json()["url"] == "https://gallery.example/fresh"
    assert app.state.storage.pending_r2_deletions() == [
        f"event-share:{event.id}:{event.id}.old", f"named-event-archive:{event.id}:{event.r2_folder}"
    ]


class FakeR2:
    """The two buckets behind R2Uploader, in memory. `broken` names a call that fails."""

    def __init__(self):
        self.objects, self.broken = set(), None

    def _call(self, name):
        if name == self.broken:
            raise RuntimeError("venue network dropped")

    def upload_file(self, _path, bucket, key, **_kwargs):
        self.objects.add((bucket, key))

    def copy_object(self, *, Bucket, Key, **_kwargs):
        self.objects.add((Bucket, Key))

    def put_object(self, *, Bucket, Key, **_kwargs):
        self._call("put_object")
        self.objects.add((Bucket, Key))

    def delete_object(self, *, Bucket, Key):
        self._call("delete_object")
        self.objects.discard((Bucket, Key))

    def delete_objects(self, *, Bucket, Delete):
        self.objects -= {(Bucket, item["Key"]) for item in Delete["Objects"]}
        return {}

    def list_objects_v2(self, *, Bucket, Prefix):
        return {"Contents": [
            {"Key": key} for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix)
        ]}

    def generate_presigned_url(self, _operation, *, Params, ExpiresIn):
        return f"https://signed.example/{Params['Key']}?X-Amz-Signature=1"


@pytest.fixture(params=["", "photos.example.com"], ids=["signed", "domain"])
def cloud(client, monkeypatch, tmp_path, request):
    """An event with two uploaded strips on a booth connected to FakeR2."""
    from PIL import Image

    from engine.r2 import R2Uploader

    test_client, app = client
    storage, r2 = app.state.storage, FakeR2()
    uploads = app.state.upload_queue
    uploads.storage, uploads._deletion_lock = storage, threading.Lock()
    monkeypatch.setattr("engine.r2.boto3.client", lambda *_args, **_kwargs: r2)
    (tmp_path / "local.json").write_text(json.dumps({"r2": {
        "account_id": "acct", "access_key": "key", "secret_key": "secret", "bucket": "photos",
        "public_bucket": "links", "public_domain": request.param, "link_secret": "s" * 32,
    }}))
    event = storage.create_event("Wedding", "2099-08-01", "classic")
    sessions = [storage.create_session(event.id) for _ in range(2)]
    uploader = R2Uploader(app.state.config_store.ensure().r2)
    for session in sessions:
        for name in ("strip", "photo-1", "photo-2", "photo-3"):
            Image.new("RGB", (2, 6)).save(Path(session.local_path) / f"{name}.jpg")
        storage.mark_session_finalized(session.id)
        uploader.upload_session(
            Path(session.local_path), event.id, session.id,
            cloud_target=storage.get_session_target(session.id),
        )

    def rescan():
        for target in storage.pending_r2_deletions():
            uploads.carry_out_deletion(uploader, target)

    return test_client, r2, event, sessions, rescan


def _zips(r2):
    return [key for _bucket, key in r2.objects if key.endswith(".zip")]


def _online(r2, url):
    """Whether the file behind a guest link still exists."""
    key = url.split("?")[0].split("/", 3)[3]
    return any(name == key for _bucket, name in r2.objects)


def test_deleted_strip_leaves_no_cloud_zip_after_sharing_was_disabled(cloud):
    test_client, r2, event, sessions, rescan = cloud
    test_client.post(f"/api/events/{event.id}/share")
    assert _zips(r2)
    assert test_client.delete(f"/api/events/{event.id}/share").status_code == 200
    rescan()
    assert _zips(r2) == []

    # A publish that fails after its ZIP was uploaded leaves no link, only the ZIP.
    r2.broken = "put_object"
    assert test_client.post(f"/api/events/{event.id}/share").status_code == 502
    assert _zips(r2)
    test_client.delete(f"/api/sessions/{sessions[0].id}")
    rescan()
    assert _zips(r2) == []


def test_an_old_zip_link_stays_dead_after_sharing_again(cloud):
    test_client, r2, event, _sessions, rescan = cloud
    share = f"/api/events/{event.id}/share"
    test_client.post(share)
    [first] = [name for name in _zips(r2) if name.startswith("events/")]
    test_client.delete(share)
    rescan()
    test_client.post(share)
    [second] = [name for name in _zips(r2) if name.startswith("events/")]
    test_client.post(f"{share}/regenerate")
    rescan()

    [third] = [name for name in _zips(r2) if name.startswith("events/")]
    assert len({first, second, third}) == 3


def test_sharing_again_is_not_undone_by_an_older_deletion(cloud):
    test_client, r2, event, sessions, rescan = cloud
    test_client.post(f"/api/events/{event.id}/share")
    test_client.delete(f"/api/sessions/{sessions[0].id}")  # its cloud deletions are still queued

    shared = test_client.post(f"/api/events/{event.id}/share").json()
    rescan()

    assert _online(r2, shared["url"]) and _zips(r2)


def test_deletes_work_after_the_public_bucket_was_deleted(cloud):
    from botocore.exceptions import ClientError

    test_client, r2, event, _sessions, rescan = cloud
    test_client.post(f"/api/events/{event.id}/share")
    delete, listing = r2.delete_object, r2.list_objects_v2

    def refuse(call):
        def checked(**kwargs):
            if kwargs["Bucket"] == "links":
                raise ClientError({"Error": {"Code": "NoSuchBucket"}}, "DeleteObject")
            return call(**kwargs)
        return checked

    r2.delete_object, r2.list_objects_v2 = refuse(delete), refuse(listing)

    assert test_client.delete(f"/api/events/{event.id}/share").status_code == 200
    assert test_client.delete(f"/api/events/{event.id}").status_code == 200
    rescan()
    assert test_client.app.state.storage.pending_r2_deletions() == []
    assert not [key for bucket, key in r2.objects if bucket == "photos"]


def test_cleared_photos_leave_nothing_behind_after_a_failed_publish(cloud):
    test_client, r2, event, _sessions, rescan = cloud
    r2.broken = "put_object"
    assert test_client.post(f"/api/events/{event.id}/share").status_code == 502
    r2.broken = None

    test_client.post(f"/api/events/{event.id}/clear-photos")
    rescan()

    assert r2.objects == set()


def test_new_link_is_saved_before_the_old_one_is_deleted(cloud):
    test_client, r2, event, _sessions, rescan = cloud
    old = test_client.post(f"/api/events/{event.id}/share").json()["url"]
    r2.broken = "delete_object"  # Wi-Fi drops while the old link is being deleted

    new = test_client.post(f"/api/events/{event.id}/share/regenerate")

    assert new.status_code == 200
    assert test_client.post(f"/api/events/{event.id}/share").json() == new.json()
    r2.broken = None
    rescan()
    assert _online(r2, new.json()["url"]) and not _online(r2, old)


def test_failed_publish_says_why(client, monkeypatch):
    import engine.config as config_module

    test_client, app = client
    config_module.LOCAL_CONFIG_PATH.write_text(json.dumps({
        "r2": {"account_id": "acct", "access_key": "key", "secret_key": "secret", "bucket": "photos"}
    }))
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    from PIL import Image
    Image.new("RGB", (2, 6)).save(Path(session.local_path) / "strip.jpg")

    class BrokenUploader:
        def __init__(self, _config):
            pass

        def publish_event(self, *_args, **_kwargs):
            raise RuntimeError("NotImplemented: CompleteMultipartUpload")

    monkeypatch.setattr("engine.api.routes.R2Uploader", BrokenUploader)

    response = test_client.post(f"/api/events/{event.id}/share")

    assert response.status_code == 502
    assert "NotImplemented: CompleteMultipartUpload" in response.json()["detail"]



def test_gallery_thumbnail_is_small_and_cached(client):
    from PIL import Image

    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    photo = Path(session.local_path) / "photo-1.jpg"
    Image.new("RGB", (1280, 720), "#c0ffee").save(photo)

    response = test_client.get(f"/api/sessions/{session.id}/photos/1?thumb=1")

    assert response.status_code == 200
    assert "immutable" in response.headers["cache-control"]
    import io

    assert Image.open(io.BytesIO(response.content)).size == (240, 135)
    cached = photo.with_name("thumb-photo-1.jpg")
    assert cached.exists()
    stamp = cached.stat().st_mtime_ns
    assert test_client.get(f"/api/sessions/{session.id}/photos/1?thumb=1").status_code == 200
    assert cached.stat().st_mtime_ns == stamp
    # The full photo is unchanged for everything else that uses it.
    assert test_client.get(f"/api/sessions/{session.id}/photos/1").content == photo.read_bytes()


def test_the_start_screen_gets_a_small_strip(client):
    import io

    from PIL import Image

    test_client, app = client
    event = app.state.storage.create_event("Wedding", "2099-08-01", "classic")
    session = app.state.storage.create_session(event.id)
    strip = Path(session.local_path) / "strip.jpg"
    Image.new("RGB", (600, 1800), "#c0ffee").save(strip)

    small = test_client.get(f"/api/sessions/{session.id}/strip?thumb=1")

    assert Image.open(io.BytesIO(small.content)).size == (110, 330)
    assert test_client.get(f"/api/sessions/{session.id}/strip").content == strip.read_bytes()


def test_degraded_storage_never_asks_for_first_time_setup(tmp_path, monkeypatch):
    from engine.api import routes

    monkeypatch.setenv("PICCIE_ONBOARDING", "1")
    monkeypatch.setenv("PICCIE_ONBOARDING_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "appliance_qemu", lambda: False)
    monkeypatch.setattr(routes, "data_degraded", lambda: False)
    assert routes._onboarding_required()
    monkeypatch.setattr(routes, "data_degraded", lambda: True)
    assert not routes._onboarding_required()
