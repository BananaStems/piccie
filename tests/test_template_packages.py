import json
import base64
import io
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from engine.composer import render_strip_image, render_strip_preview_jpeg
from engine import template_packages
from engine.template_packages import install_template, read_design
from engine.templates import TEMPLATES_DIR, TemplateRegistry


def payload(y=1380):
    return {
        "name": "Summer footer",
        "background": "#fffaf2",
        "assets": [],
        "layers": [
            {
                "id": "heading",
                "type": "text",
                "source": "line1",
                "x": 40,
                "y": y,
                "w": 520,
                "h": 90,
                "font": "serif",
                "font_size": 64,
                "fill": "#29231e",
                "align": "center",
            },
            {
                "id": "accent",
                "type": "shape",
                "x": 200,
                "y": 1540,
                "w": 200,
                "h": 20,
                "fill": "#df6c3f",
                "radius": 10,
            },
        ],
    }


def test_custom_template_installs_renders_and_archives(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    template_id = install_template(registry, payload())
    template = registry.load(template_id)
    assert template.custom is True
    assert template.archived is False
    assert template.path.parent == tmp_path / "custom"
    assert json.loads((template.path / "strip_layout.json").read_text())["footer"]["layers"][0]["box"][1] == 1380
    preview = render_strip_preview_jpeg(template, "SAM & ALEX", "WEDDING", "2026-08-01")
    assert preview.startswith(b"\xff\xd8")
    registry.archive(template_id)
    assert registry.load(template_id).archived is True
    assert template_id not in {item.id for item in registry.list_templates(include_archived=False)}


def test_template_rejects_text_above_footer(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    with pytest.raises(ValueError, match="layer position"):
        install_template(registry, payload(y=1219))


def test_image_can_only_enter_bottom_quarter_overlay_zone(tmp_path):
    image = io.BytesIO()
    Image.new("RGBA", (20, 10), "#df6c3f").save(image, "PNG")
    data = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    body = {
        "name": "Overlay",
        "background": "#ffffff",
        "assets": [{"id": "../../flower", "data": data}],
        "layers": [{
            "id": "flower",
            "type": "image",
            "asset": "../../flower",
            "x": 200,
            "y": 1220,
            "w": 200,
            "h": 100,
        }],
    }
    template = registry.load(install_template(registry, body))
    assert (template.path / "assets" / "flower.png").is_file()
    body["layers"][0]["y"] = 1219
    with pytest.raises(ValueError, match="layer position"):
        install_template(registry, body)


def png(color, size=(200, 200)):
    data = io.BytesIO()
    Image.new("RGBA", size, color).save(data, "PNG")
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def render(tmp_path, layers, assets=(), background="#2f4a6b"):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    body = {"name": "Edge", "background": background, "assets": list(assets), "layers": layers}
    return render_strip_image(registry.load(install_template(registry, body)), "SAM", "", "2026-08-01")


def test_bands_between_photos_match_the_strip_colour(tmp_path):
    strip = render(tmp_path, [{"type": "shape", "x": 0, "y": 1700, "w": 50, "h": 50}])
    # Above the photos, both gaps between them, and the footer.
    for y in (30, 475, 905, 1400):
        assert strip.getpixel((300, y)) == (0x2F, 0x4A, 0x6B)


def test_images_and_shapes_can_run_off_the_strip(tmp_path):
    image = {"type": "image", "asset": "a", "w": 200, "h": 200}
    strip = render(
        tmp_path,
        [
            {**image, "x": -150, "y": 1400},
            {**image, "x": 550, "y": 1400},
            {"type": "shape", "x": 200, "y": 1750, "w": 200, "h": 200, "fill": "#00ff00"},
        ],
        assets=[{"id": "a", "data": png("#ff0000")}],
    )
    assert strip.size == (600, 1800)
    assert strip.getpixel((25, 1500)) == strip.getpixel((575, 1500)) == (255, 0, 0)
    assert strip.getpixel((75, 1500)) == strip.getpixel((525, 1500)) == (0x2F, 0x4A, 0x6B)
    assert strip.getpixel((300, 1799)) == (0, 255, 0)


@pytest.mark.parametrize(
    "layer",
    [
        {"type": "shape", "x": -190, "y": 1400, "w": 200, "h": 200},  # nothing left to grab
        {"type": "shape", "x": 590, "y": 1400, "w": 200, "h": 200},
        {"type": "shape", "x": 0, "y": 1790, "w": 200, "h": 200},
        {"type": "text", "source": "line1", "x": -10, "y": 1400, "w": 200, "h": 80},  # text is never cut
    ],
)
def test_layers_must_stay_reachable(tmp_path, layer):
    with pytest.raises(ValueError, match="layer position"):
        render(tmp_path, [layer])


def test_see_through_images_show_the_strip_behind_them(tmp_path):
    layer = {"type": "image", "asset": "a", "x": 100, "y": 1400, "w": 200, "h": 200}
    clear = render(tmp_path, [layer], assets=[{"id": "a", "data": png((255, 0, 0, 0))}])
    assert clear.getpixel((200, 1500)) == (0x2F, 0x4A, 0x6B)
    half = render(tmp_path, [layer], assets=[{"id": "a", "data": png((255, 0, 0, 128))}])
    red, _, blue = half.getpixel((200, 1500))
    assert 130 < red < 170 and 40 < blue < 65


def test_large_images_are_refused(tmp_path):
    layer = {"type": "image", "asset": "a", "x": 100, "y": 1400, "w": 200, "h": 200}
    render(tmp_path, [layer], assets=[{"id": "a", "data": png("#ff0000", (1200, 8))}])
    with pytest.raises(ValueError, match="1200 pixels"):
        render(tmp_path, [layer], assets=[{"id": "a", "data": png("#ff0000", (1201, 8))}])


def test_images_are_on_disk_before_the_template_appears(tmp_path, monkeypatch):
    synced = set()
    fsync = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.add(os.fstat(fd).st_ino), fsync(fd)))
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    layer = {"type": "image", "asset": "a", "x": 100, "y": 1400, "w": 200, "h": 200}
    body = {"name": "Logo", "assets": [{"id": "a", "data": png("#ff0000")}], "layers": [layer]}

    template = registry.load(install_template(registry, body))

    written = [path for path in template.path.rglob("*") if path.is_file()]
    assert len(written) == 3
    assert {path.stat().st_ino for path in [*written, template.path.parent]} <= synced


def test_a_save_cut_off_by_a_power_loss_is_not_listed(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    half = tmp_path / "custom" / ".install-abc"
    half.mkdir()
    (half / "template.json").write_text('{"id": "half", "name": "Half"}')
    assert "Half" not in [template.name for template in registry.list_templates()]


def test_font_download_cut_short_is_refused(tmp_path, monkeypatch):
    font = (TEMPLATES_DIR / "love/assets/GreatVibes-Regular.ttf").read_bytes()

    class CutShort(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(font)))
            self.end_headers()
            self.wfile.write(font[: len(font) // 2])

        def log_message(self, *_args):
            pass

    body = payload()
    body["layers"][0]["font"] = "great-vibes"
    with HTTPServer(("127.0.0.1", 0), CutShort) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setattr(
            "engine.template_packages._RAW_FONT_ROOT", f"http://127.0.0.1:{server.server_port}/"
        )
        registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
        with pytest.raises(ValueError, match="interrupted"):
            install_template(registry, body)
        server.shutdown()
    assert list(registry.custom_templates_dir.iterdir()) == []


def test_a_saved_template_opens_again_and_saves_over_itself(tmp_path, monkeypatch):
    font = (TEMPLATES_DIR / "love/assets/GreatVibes-Regular.ttf").read_bytes()

    def download(font_id, destination):
        (destination / "fonts").mkdir(exist_ok=True)
        (destination / f"fonts/{font_id}.ttf").write_bytes(font)
        return f"fonts/{font_id}.ttf"

    monkeypatch.setattr(template_packages, "_download_font", download)
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    body = payload()
    body["layers"][0].update(font="great-vibes", uppercase=True, align="left")
    body["layers"].insert(0, {"id": "logo", "type": "image", "asset": "logo", "x": -20.456, "y": 1400, "w": 200, "h": 200})
    body["assets"] = [{"id": "logo", "data": png("#ff0000")}]
    template_id = install_template(registry, body)
    registry.archive(template_id)
    draw = lambda: render_strip_image(registry.load(template_id), "SAM", "", "2026-08-01").tobytes()  # noqa: E731
    before = draw()

    # Editing needs no internet for a font the template already has.
    monkeypatch.setattr(template_packages, "_download_font", lambda *_args: pytest.fail("downloaded again"))
    design = read_design(registry.load(template_id))
    assert design["assets"] == body["assets"]
    assert install_template(registry, design, registry.load(template_id)) == template_id
    assert draw() == before

    design.update(name="Winter footer", background="#2f4a6b", layers=design["layers"][1:], assets=[])
    install_template(registry, design, registry.load(template_id))
    saved = registry.load(template_id)
    assert (saved.name, saved.archived) == ("Winter footer", True)
    assert not (saved.path / "assets").exists()
    assert draw() != before
    assert [path.name for path in registry.custom_templates_dir.iterdir()] == [template_id]


def test_an_item_at_the_edge_saves_again(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    body = payload()
    # What the phone sends for a resized box snapped to the right edge: x + w is 600 until both are rounded.
    body["layers"][0].update(x=505.1613, w=94.8387)
    template_id = install_template(registry, body)
    install_template(registry, read_design(registry.load(template_id)), registry.load(template_id))
    body["layers"][0]["x"] = 505.3
    with pytest.raises(ValueError, match="position"):
        install_template(registry, body)


def test_a_big_image_from_engine_1_0_opens_small_enough_to_save(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    body = payload()
    body["layers"].append({"id": "logo", "type": "image", "asset": "logo", "x": 0, "y": 1400, "w": 200, "h": 90, "name": "Party banner"})
    body["assets"] = [{"id": "logo", "data": png("#ff0000")}]
    template_id = install_template(registry, body)
    Image.new("RGBA", (2000, 900), "#00ff0080").save(registry.load(template_id).path / "assets/logo.png")
    design = read_design(registry.load(template_id))
    assert design["layers"][-1]["name"] == "Party banner"
    install_template(registry, design, registry.load(template_id))
    with Image.open(registry.load(template_id).path / "assets/logo.png") as logo:
        assert (logo.size, logo.mode) == ((1200, 540), "RGBA")


def test_half_an_emoji_in_a_name_cannot_break_the_list(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    template_id = install_template(registry, {**payload(), "name": "Party \ud83c copy"})
    assert registry.load(template_id).name.encode() == b"Party  copy"


def test_a_save_waits_until_a_strip_is_drawn(tmp_path):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    folder = registry.custom_templates_dir / ".install-x"
    folder.mkdir()
    save = threading.Thread(target=registry.install, args=(folder, "party-1"))
    with registry.lock:
        save.start()
        save.join(0.2)
        assert save.is_alive()
    save.join(5)
    assert (registry.custom_templates_dir / "party-1").is_dir()


def test_a_failed_edit_keeps_the_old_template(tmp_path, monkeypatch):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    template_id = install_template(registry, payload())
    with pytest.raises(ValueError):
        install_template(registry, payload(y=0), registry.load(template_id))
    rename = type(tmp_path).rename

    def full(self, target):
        if self.name.startswith(".install-"):
            raise OSError("No space left on device")
        return rename(self, target)

    monkeypatch.setattr(type(tmp_path), "rename", full)
    with pytest.raises(OSError):
        install_template(registry, {**payload(), "name": "New"}, registry.load(template_id))
    assert registry.load(template_id).name == "Summer footer"
    assert [path.name for path in registry.custom_templates_dir.iterdir()] == [template_id]


def test_a_power_cut_during_an_edit_never_loses_the_template(tmp_path):
    custom = tmp_path / "custom"
    template_id = install_template(TemplateRegistry(custom_templates_dir=custom), payload())
    (custom / template_id).rename(custom / f".old-{template_id}")  # between the two renames
    registry = TemplateRegistry(custom_templates_dir=custom)
    assert registry.load(template_id).name == "Summer footer"

    leftover = custom / f".old-{template_id}"  # after them, before the clean-up
    leftover.mkdir()
    TemplateRegistry(custom_templates_dir=custom)
    assert [path.name for path in custom.iterdir()] == [template_id]


@pytest.mark.parametrize("template_id", ["..", ".old-x", ".install-x"])
def test_hidden_folders_are_not_templates(tmp_path, template_id):
    registry = TemplateRegistry(custom_templates_dir=tmp_path / "custom")
    folder = registry.custom_templates_dir / template_id
    folder.mkdir(exist_ok=True)
    (folder / "template.json").write_text('{"name": "Hidden"}')
    with pytest.raises(FileNotFoundError):
        registry.load(template_id)
