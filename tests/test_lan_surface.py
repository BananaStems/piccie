import logging
import resource
import socket
import threading
import time
from urllib.request import urlopen

import pytest
import uvicorn

from engine import main
from engine.camera import CameraService
from engine.main import lan_request_allowed


def test_lan_only_exposes_token_protected_phone_surfaces():
    assert lan_request_allowed("127.0.0.1", "/api/events") is True
    assert lan_request_allowed("192.168.1.50", "/studio.html") is True
    assert lan_request_allowed("192.168.1.50", "/api/studio/bootstrap") is True
    assert lan_request_allowed("192.168.1.50", "/assets/piccie-wordmark.svg") is True
    assert lan_request_allowed("192.168.1.50", "/studio.html.evil") is False
    assert lan_request_allowed("192.168.1.50", "/setup.html.evil") is False
    assert lan_request_allowed("192.168.1.50", "/setup.html") is True
    assert lan_request_allowed("192.168.1.50", "/js/setup.js") is True
    assert lan_request_allowed("192.168.1.50", "/api/setup/state") is True
    # Only the booth itself may mint or revoke a setup code.
    assert lan_request_allowed("192.168.1.50", "/api/setup-link") is False
    assert lan_request_allowed("192.168.1.50", "/api/events") is False
    assert lan_request_allowed("192.168.1.50", "/api/wifi/networks") is False
    assert lan_request_allowed("192.168.1.50", "/api/onboarding/pair") is False
    assert lan_request_allowed("192.168.1.50", "/api/onboarding/complete") is False
    assert lan_request_allowed("192.168.1.50", "/api/d/session-id") is False
    assert lan_request_allowed("192.168.1.50", "/") is False


def _phone_client():
    from fastapi.testclient import TestClient

    from engine.main import app

    return app, TestClient(app, client=("192.168.1.50", 50000))


def test_venue_wifi_never_reaches_the_booths_own_pages(monkeypatch):
    _app, phone = _phone_client()
    requests = [
        ("GET", "/"),
        ("GET", "/api/status"),
        ("GET", "/api/events"),
        ("GET", "/api/sessions/x/strip"),
        ("GET", "/api/camera/frame"),
        ("POST", "/api/setup-link"),
        ("POST", "/api/admin/unlock"),
    ]
    for method, path in requests:
        response = phone.request(method, path)
        assert (response.status_code, response.text) == (404, "Not found"), path
    # The Host header must not be able to change the path that is checked.
    response = phone.get("/api/events", headers={"Host": "x/healthz?"})
    assert response.status_code in (400, 404)


def test_unpaired_phone_is_refused_before_the_body_is_read(monkeypatch):
    app, phone = _phone_client()
    monkeypatch.setattr(app.state, "template_pairings", {}, raising=False)

    # Invalid JSON: if the body were parsed first, FastAPI would answer 422.
    response = phone.post("/api/studio/templates", content=b"not json")

    assert response.status_code == 401
    assert "no longer active" in response.json()["detail"]


def test_paired_phone_cannot_send_an_oversized_body(monkeypatch):
    app, phone = _phone_client()
    monkeypatch.setattr(app.state, "template_pairings", {"token": True}, raising=False)
    monkeypatch.setattr("engine.main.MAX_STUDIO_BODY_BYTES", 10)

    response = phone.post(
        "/api/studio/templates",
        content=b"x" * 11,
        headers={"X-Studio-Token": "token"},
    )

    assert response.status_code == 413


def test_phone_without_the_setup_code_is_refused_before_the_body_is_read(monkeypatch):
    app, phone = _phone_client()
    monkeypatch.setattr(app.state, "setup_pairings", {"abcd-efgh"}, raising=False)

    response = phone.post("/api/setup/r2", content=b"not json")

    assert response.status_code == 401
    assert "no longer active" in response.json()["detail"]


def test_paired_setup_page_cannot_send_an_oversized_body(monkeypatch):
    app, phone = _phone_client()
    monkeypatch.setattr(app.state, "setup_pairings", {"abcd-efgh"}, raising=False)
    monkeypatch.setattr("engine.main.MAX_SETUP_BODY_BYTES", 10)

    response = phone.post(
        "/api/setup/r2",
        content=b"x" * 11,
        headers={"X-Setup-Code": "abcd-efgh"},
    )

    assert response.status_code == 413


@pytest.fixture
def server(monkeypatch):
    """The real server with the settings run() uses, on a free loopback port."""
    options = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: options.update(kwargs, app=app))
    main.run()
    options.update(host="127.0.0.1", port=0, lifespan="off")
    options["timeout_graceful_shutdown"] = min(1, options["timeout_graceful_shutdown"])
    running = uvicorn.Server(uvicorn.Config(**options))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        assert thread.is_alive()
        time.sleep(0.01)
    running.port = running.servers[0].sockets[0].getsockname()[1]
    running.thread = thread
    yield running
    running.force_exit = running.should_exit = True
    thread.join(timeout=5)


def test_idle_wifi_connections_cannot_lock_out_the_kiosk(server, monkeypatch):
    monkeypatch.setattr(main, "MAX_LAN_CONNECTIONS", 3)
    with monkeypatch.context() as patch:
        patch.setattr(main, "_local_client", lambda _host: False)
        strangers = [
            socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(6)
        ]
        # The newest three stay, so the operator's phone still gets in.
        for stranger in strangers[:3]:
            assert stranger.recv(1) == b""
        for stranger in strangers[3:]:
            stranger.settimeout(0.05)
            with pytest.raises(TimeoutError):
                stranger.recv(1)

    kiosk = [socket.create_connection(("127.0.0.1", server.port)) for _ in range(6)]
    assert urlopen(f"http://127.0.0.1:{server.port}/healthz", timeout=5).read() == b"ok"
    for connection in kiosk + strangers:
        connection.close()


def test_engine_has_file_handles_to_spare_for_a_burst(monkeypatch):
    before = resource.getrlimit(resource.RLIMIT_NOFILE)
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: None)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (1024, before[1]))
        main.run()
        assert resource.getrlimit(resource.RLIMIT_NOFILE)[0] == min(before[1], 16384)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, before)


def test_log_keeps_failed_requests_but_no_guest_links(server, caplog):
    access_log = logging.getLogger("uvicorn.access")
    access_log.addHandler(caplog.handler)
    try:
        for path in ("/api/qr?data=https://photos.example/SECRET", "/nothing?data=SECRET"):
            with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
                client.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
                while client.recv(4096):
                    pass
    finally:
        access_log.removeHandler(caplog.handler)

    lines = [record.getMessage() for record in caplog.records if record.name == "uvicorn.access"]
    assert len(lines) == 1
    assert '"GET /nothing HTTP/1.1" 404' in lines[0]


def _open_preview(server):
    viewer = socket.create_connection(("127.0.0.1", server.port), timeout=5)
    viewer.sendall(b"GET /api/camera/preview HTTP/1.1\r\nHost: x\r\n\r\n")
    assert b"200 OK" in viewer.recv(4096)
    return viewer


@pytest.fixture
def camera(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_CAMERA", "mock")
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    service = CameraService()
    monkeypatch.setattr(main.app.state, "camera", service, raising=False)
    yield service
    service.close()


def test_camera_rests_after_the_last_viewer_leaves(camera, server):
    viewer = _open_preview(server)
    assert camera._viewers == 1
    viewer.close()

    deadline = time.monotonic() + 5
    while camera._viewers and time.monotonic() < deadline:
        time.sleep(0.01)
    assert camera._viewers == 0


# Without the lifespan the loop is gone before the preview thread says goodbye.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.filterwarnings("ignore:coroutine 'Queue.put' was never awaited")
def test_engine_stops_while_a_live_preview_is_open(camera, server):
    viewer = _open_preview(server)
    server.should_exit = True
    server.thread.join(timeout=8)

    assert not server.thread.is_alive()
    for thread in threading.enumerate():
        if "(producer)" in thread.name:
            thread.join(timeout=2)
    viewer.close()
