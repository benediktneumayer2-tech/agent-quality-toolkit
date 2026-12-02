"""Configuration: ``$XDG_CONFIG_HOME/aqt/ui.toml`` (or ``AQT_UI_CONFIG``). Every key is optional.

```toml
port = 0                  # 0 picks a free port at each start
open_browser = true
review_due_days = 7       # "Needs you": no trail review for this many days
qualification_warn_days = 30
quality_module = false

[changes]
projects = ["~/code/my-project"]   # repository roots whose aqt-change ledgers to show

[changes.change_checks]
"~/code/my-project" = false       # listed folders without an entry keep change checks on
```

Everything else comes from the other tools' own configuration and environment variables
(``AQT_SINK``, ``AQT_EVIDENCE``, ``AQT_TRAIL_STATE``, ...), so the UI sees what the CLIs see.
"""

from __future__ import annotations

import os
import tempfile
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aqt_evidence import platform

CONFIG_LOCK = threading.RLock()


def config_home() -> Path:
    return platform.config_dir()


def ui_config_path() -> Path:
    value = os.environ.get("AQT_UI_CONFIG")
    return Path(value).expanduser() if value else config_home() / "ui.toml"


def replace_text(path: Path, text: str) -> None:
    """Replace a settings file atomically using a private file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class UiConfig:
    path: Path | None = None
    port: int = 0
    open_browser: bool = True
    review_due_days: int = 7
    qualification_warn_days: int = 30
    projects: list[Path] = field(default_factory=list)
    quality_module: bool = False
    change_checks: dict[Path, bool] = field(default_factory=dict)

    def change_checks_on(self, project: Path) -> bool:
        return self.change_checks.get(project.resolve(), True)


def set_project_checks(doc, root: Path, on: bool) -> None:
    """Set one listed folder's flag in a comment-preserving TOML document."""
    import tomlkit
    changes = doc["changes"]
    checks = changes.get("change_checks")
    if checks is None:
        checks = changes["change_checks"] = tomlkit.table()
    for key in list(checks):
        if key != str(root) and Path(key).expanduser().resolve() == root:
            del checks[key]
    checks[str(root)] = on


def remove_project(path: Path, folder) -> list[str]:
    """Disconnect a folder: remove its entries from ``[changes] projects`` of ui.toml (comments and other keys stay).
    Nothing in the folder changes. Returns the entries removed."""
    import tomlkit
    try:
        target = Path(str(folder)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return []
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    changes = doc.get("changes")
    projects = changes.get("projects") if changes is not None and hasattr(changes, "get") else None
    if projects is None or not hasattr(projects, "__iter__"):
        return []

    def same(item) -> bool:
        try:
            return Path(str(item)).expanduser().resolve() == target
        except (OSError, RuntimeError, ValueError):
            return False
    removed = [str(item) for item in projects if same(item)]
    if removed:
        for index in reversed([i for i, item in enumerate(projects) if same(item)]):
            del projects[index]
        checks = changes.get("change_checks", {})
        for key in list(checks):
            if same(key):
                del checks[key]
        replace_text(path.resolve(), doc.as_string())
    return removed


def load_config(path: str | os.PathLike | None = None) -> UiConfig:
    path = path or os.environ.get("AQT_UI_CONFIG")
    candidate = Path(path).expanduser() if path else config_home() / "ui.toml"
    if not candidate.exists():
        if path:
            raise FileNotFoundError(f"config file {candidate} not found")
        return UiConfig()
    with open(candidate, "rb") as handle:
        doc = tomllib.load(handle)
    config = UiConfig(path=candidate)
    for key in ("port", "review_due_days", "qualification_warn_days"):
        if key in doc:
            setattr(config, key, int(doc[key]))
    if "open_browser" in doc:
        config.open_browser = bool(doc["open_browser"])
    config.quality_module = doc.get("quality_module") is True
    changes = doc.get("changes") or {}
    projects = changes.get("projects") or []
    config.projects = [Path(str(item)).expanduser() for item in projects]
    config.change_checks = {Path(key).expanduser().resolve(): value
                            for key, value in (changes.get("change_checks") or {}).items() if isinstance(value, bool)}
    return config
