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
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from aqt_evidence import platform

_LOCKS_HELD = threading.local()


def config_home() -> Path:
    return platform.config_dir()


def ui_config_path() -> Path:
    value = os.environ.get("AQT_UI_CONFIG")
    return Path(value).expanduser() if value else config_home() / "ui.toml"


def check_project_folder(path: Path) -> None:
    from .activity_grants import safe_grant

    safe_grant(path, Path.home().resolve(), connecting=True)


def check_project_target(root: Path, path: Path, label: str) -> Path:
    """Resolve a project write target, including links in any of its parent folders."""
    check_project_folder(root)
    try:
        real = path.resolve()
    except RuntimeError as error:
        raise ValueError(f"{label} cannot be resolved: {error}") from error
    if not real.is_relative_to(root) or real == root:
        raise ValueError(f"{label} links outside the project folder")
    return real


@contextmanager
def settings_lock(path: Path):
    """Lock a stable sibling of a file that settings writers replace atomically."""
    path = path.resolve()
    lock = path.with_name(path.name + ".lock")
    if not hasattr(_LOCKS_HELD, "paths"):
        _LOCKS_HELD.paths = set()
    held = _LOCKS_HELD.paths
    if lock in held:
        yield
        return
    lock.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(platform.open_nofollow(lock, os.O_CREAT | os.O_RDWR), "r+b") as handle:
        platform.lock(handle)
        held.add(lock)
        try:
            yield
        finally:
            held.remove(lock)
            platform.unlock(handle)


def read_text_if_exists(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None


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
    def same(item) -> bool:
        try:
            return Path(str(item)).expanduser().resolve() == target
        except (OSError, RuntimeError, ValueError):
            return False
    with settings_lock(path):
        text = read_text_if_exists(path)
        if text is None:
            return []
        doc = tomlkit.parse(text)
        changes = doc.get("changes", {})
        projects = changes.get("projects", [])
        if not isinstance(projects, list):
            raise ValueError("[changes].projects must be a list.")
        removed = [str(item) for item in projects if same(item)]
        checks = changes.get("change_checks", {})
        flags = [key for key in checks if same(key)]
        if removed or flags:
            for index in reversed([i for i, item in enumerate(projects) if same(item)]):
                del projects[index]
            for key in flags:
                del checks[key]
            replace_text(path.resolve(), doc.as_string())
        return removed


def load_config(path: str | os.PathLike | None = None, *, allow_missing: bool = False) -> UiConfig:
    path = path or os.environ.get("AQT_UI_CONFIG")
    candidate = Path(path).expanduser() if path else config_home() / "ui.toml"
    try:
        with candidate.open("rb") as handle:
            doc = tomllib.load(handle)
    except FileNotFoundError as error:
        if candidate.is_symlink():
            raise
        if path and not allow_missing:
            raise FileNotFoundError(f"config file {candidate} not found") from error
        return UiConfig()
    config = UiConfig(path=candidate)
    for key in ("port", "review_due_days", "qualification_warn_days"):
        if key in doc:
            setattr(config, key, int(doc[key]))
    if "open_browser" in doc:
        config.open_browser = bool(doc["open_browser"])
    config.quality_module = doc.get("quality_module") is True
    changes = doc.get("changes") or {}
    projects = changes.get("projects") or []
    if not isinstance(projects, list):
        raise ValueError("[changes].projects must be a list.")
    config.projects = [Path(str(item)).expanduser() for item in projects]
    config.change_checks = {Path(key).expanduser().resolve(): value
                            for key, value in (changes.get("change_checks") or {}).items() if isinstance(value, bool)}
    return config
