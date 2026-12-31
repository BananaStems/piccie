from __future__ import annotations

import contextlib
import json
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

from engine.atomicio import fsync_dir
from engine.config import DATA_DIR, ROOT_DIR

TEMPLATES_DIR = ROOT_DIR / "templates"
CUSTOM_TEMPLATES_DIR = DATA_DIR / "templates"
@dataclass
class Template:
    id: str
    name: str
    description: str
    colors: dict[str, str]
    fonts: dict[str, str]
    strip_layout: dict
    default: bool = False
    sort_order: int = 1000
    path: Path | None = None
    custom: bool = False
    archived: bool = False


class TemplateRegistry:
    def __init__(
        self,
        templates_dir: Path = TEMPLATES_DIR,
        custom_templates_dir: Path | None = None,
    ) -> None:
        self.templates_dir = templates_dir
        self.custom_templates_dir = custom_templates_dir or CUSTOM_TEMPLATES_DIR
        self.custom_templates_dir.mkdir(parents=True, exist_ok=True)
        # Held while a strip is drawn, so a save from a phone can't swap its images away.
        self.lock = threading.Lock()
        with contextlib.suppress(OSError):  # A read-only card must not stop the booth.
            self._finish_interrupted_saves()

    def list_templates(self, *, include_archived: bool = True) -> list[Template]:
        templates: list[Template] = []
        for root, custom in ((self.templates_dir, False), (self.custom_templates_dir, True)):
            if not root.exists():
                continue
            for path in root.iterdir():
                # A hidden folder is a save that a power cut stopped halfway.
                if path.name.startswith(".") or not (path / "template.json").exists():
                    continue
                template = self._load_path(path, custom=custom)
                if include_archived or not template.archived:
                    templates.append(template)
        return sorted(
            templates,
            key=lambda item: (item.archived, not item.default, item.sort_order, item.name.lower()),
        )

    def _finish_interrupted_saves(self) -> None:
        for previous in self.custom_templates_dir.glob(".old-*"):
            target = self.custom_templates_dir / previous.name.removeprefix(".old-")
            if target.exists():
                shutil.rmtree(previous, ignore_errors=True)
            else:  # The power went between the two renames in install().
                previous.rename(target)

    def install(self, folder: Path, template_id: str, *, replace: bool = False) -> None:
        """Move a finished folder into place, as a new template or over an old one."""
        target = self.custom_templates_dir / template_id
        previous = self.custom_templates_dir / f".old-{template_id}"
        with self.lock:
            if replace and not target.exists():  # Deleted on the booth while the phone was saving.
                raise FileNotFoundError(template_id)
            if target.exists():
                if (target / ".archived").exists():
                    (folder / ".archived").touch()
                shutil.rmtree(previous, ignore_errors=True)
                target.rename(previous)
            try:
                folder.rename(target)
            except OSError:
                if previous.exists():
                    previous.rename(target)
                raise
            fsync_dir(self.custom_templates_dir)
            shutil.rmtree(previous, ignore_errors=True)

    def _load_strip_layout(self, template_dir: Path) -> dict:
        layout: dict = {}
        core = self.templates_dir / "_core" / "strip_layout.json"
        if core.exists():
            layout.update(json.loads(core.read_text()))
        override = template_dir / "strip_layout.json"
        if override.exists():
            layout.update(json.loads(override.read_text()))
        if not layout:
            raise ValueError(f"No strip layout for template {template_dir.name}")
        return layout

    def load(self, template_id: str) -> Template:
        if template_id.startswith("."):  # ".." or a half-finished save
            raise FileNotFoundError(template_id)
        builtin = self.templates_dir / template_id
        custom = self.custom_templates_dir / template_id
        if builtin.is_dir():
            return self._load_path(builtin, custom=False)
        if custom.is_dir():
            return self._load_path(custom, custom=True)
        raise FileNotFoundError(template_id)

    def _load_path(self, base: Path, *, custom: bool) -> Template:
        data = json.loads((base / "template.json").read_text())
        strip_layout = self._load_strip_layout(base)
        return Template(
            id=base.name,
            name=data["name"],
            description=data.get("description", ""),
            colors=data.get("colors", {}),
            fonts=data.get("fonts", {}),
            strip_layout=strip_layout,
            default=bool(data.get("default", False)),
            sort_order=int(data.get("sort_order", 1000)),
            path=base,
            custom=custom,
            archived=custom and (base / ".archived").exists(),
        )

    def archive(self, template_id: str) -> Template:
        template = self.load(template_id)
        if not template.custom or template.path is None:
            raise ValueError("Built-in templates cannot be archived")
        (template.path / ".archived").touch()
        return self.load(template_id)

    def restore(self, template_id: str) -> Template:
        template = self.load(template_id)
        if not template.custom or template.path is None:
            raise ValueError("Built-in templates cannot be restored")
        (template.path / ".archived").unlink(missing_ok=True)
        return self.load(template_id)

    def remove(self, template_id: str) -> None:
        template = self.load(template_id)
        if not template.custom or template.path is None:
            raise ValueError("Built-in templates cannot be removed")
        shutil.rmtree(template.path)
