"""Reading a project's Git repository without running a program that the project names.

Git starts programs named in a repository's own configuration, also for commands that only read: an
fsmonitor hook, ``filter.<name>.clean`` / ``.process`` for every file it hashes, ``diff.<name>.textconv``, a
signature checker for ``git log``, a transport when an object of a partial clone is missing. An agent that can
write the project can write ``.git/config`` too, and AQT reads projects outside the agent's box.

``GitReader`` therefore never lets a reading command see that configuration:

- Git gets a private folder as the repository's common directory (``GIT_COMMON_DIR``). It holds links to the
  objects, references and ``info`` of the repository and a ``config`` of its own, with the settings in ``KEPT``
  only: how files are compared and ids are computed, nothing that names a program, a remote or another file
  with settings. Changing ``.git/config`` while a command runs has no effect on it. The configuration of the
  user and the system stays in force.
- Submodules are compared by their commit; Git does not start a ``git status`` in them, which would read their
  configuration. Missing objects of a partial clone are not fetched.
- A project whose configuration names a filter, fsmonitor or textconv program is refused (``GitProgram``),
  unless the user's or system configuration has the same value: without a filter the content ids would differ
  from the ones the project expects, and the person should know about the program. ``refuse=False`` reads
  anyway (still without running it), for commands that look at history only.

Commands that write (``git add``, ``git commit``) need the real configuration: ``write()`` checks for a
program first, then runs them as the user would.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import weakref
from pathlib import Path

from . import platform

KEPT = re.compile(
    r"core\.(repositoryformatversion|filemode|symlinks|ignorecase|precomposeunicode|protecthfs|protectntfs|longpaths"
    r"|autocrlf|eol|safecrlf|checkroundtripencoding|bigfilethreshold|excludesfile|attributesfile|quotepath|abbrev"
    r"|checkstat|trustctime|ignorestat|sparsecheckout|sparsecheckoutcone)"
    r"|extensions\.(objectformat|compatobjectformat|refstorage|noop|noop-v1|preciousobjects|relativeworktrees)"
    r"|index\.sparse|i18n\.(commitencoding|logoutputencoding)|log\.(date|mailmap)|status\.renames"
    r"|diff\.(algorithm|context|interhunkcontext|indentheuristic|mnemonicprefix|noprefix|orderfile|renames|renamelimit"
    r"|srcprefix|dstprefix|suppressblankempty)"
    r"|diff\..+\.(binary|xfuncname|funcname|wordregex|algorithm)", re.DOTALL)
PROGRAMS = re.compile(r"core\.fsmonitor|filter\..+\.(clean|smudge|process)|diff\..+\.textconv", re.DOTALL)
BOOLEAN = re.compile(r"|true|false|yes|no|on|off|[0-9]+", re.IGNORECASE)     # core.fsmonitor: Git's own daemon or off
LINKED_DIRS = ("refs", "reftable", "info", "logs")
LINKED_FILES = ("packed-refs", "shallow")
NEVER = ("-c", "core.fsmonitor=false")
ENVIRONMENT = {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}


class GitProgram(RuntimeError):
    """The project's own Git configuration names a program that Git would run. ``keys``: the settings."""

    def __init__(self, root: Path, keys: list[str]):
        self.root, self.keys = Path(root), keys
        named = ", ".join(keys[:5]) + (" ..." if len(keys) > 5 else "")
        super().__init__(f"the Git configuration of this project names a program to run ({named}); AQT does "
                         "not read the project while it is there. If you trust the program, set it in your own "
                         "configuration (git config --global); otherwise remove it from the project's .git/config")


class GitUnreadable(RuntimeError):
    """Git cannot read the repository or its configuration."""


class GitReader:
    """Git commands in the repository at ``root`` that never run a program the repository names."""

    def __init__(self, root: Path | str, *, refuse: bool = True):
        self.root, self.refuse = Path(root), refuse
        self._stamp: tuple | None = None
        self._environ: dict[str, str] = {}
        self._common = self._private = self._remove = None
        self._config_files: tuple[Path, ...] = ()
        self._programs: list[str] = []

    # -- commands ------------------------------------------------------------------------------------
    def run(self, *args: str, input: bytes | None = None,
            settings: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
        """``git args`` for a command that only reads. ``settings``: ``-c`` arguments."""
        self._prepare()
        if self.refuse and self._programs:
            raise GitProgram(self.root, self._programs)
        if platform.IS_WINDOWS:
            self._copy_files()
        if args[0] in ("status", "diff"):                 # else Git runs `git status` inside each submodule
            args = (args[0], "--ignore-submodules=dirty", *args[1:])
        return self._git(*settings, *NEVER, "-C", str(self.root), *args, input=input, environ=self._environ)

    def write(self, *args: str, input: bytes | None = None) -> subprocess.CompletedProcess:
        """``git args`` with the repository's own configuration (hooks, identity), for a command that changes it."""
        self.check()
        return self._git("-C", str(self.root), *args, input=input)

    def locate(self, *args: str) -> subprocess.CompletedProcess:
        """``git rev-parse args`` for the folders of the repository, as its own configuration names them. It
        reads no object and runs nothing."""
        return self._git("-C", str(self.root), "rev-parse", *args)

    def check(self) -> None:
        """Raise ``GitProgram`` when the repository's own configuration names a program."""
        self._prepare()
        if self._programs:
            raise GitProgram(self.root, self._programs)

    @staticmethod
    def _git(*args: str, input: bytes | None = None, environ: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], input=input, capture_output=True,
                              env={**os.environ, **ENVIRONMENT, **(environ or {})})

    # -- the private common directory ----------------------------------------------------------------
    def _prepare(self) -> None:
        if self._stamp is not None and self._stamp == self._stat():
            return
        found = self.locate("--path-format=absolute", "--absolute-git-dir", "--git-common-dir", "--git-path", "objects",
                            "--is-bare-repository")
        lines = os.fsdecode(found.stdout).splitlines()
        if found.returncode != 0 or len(lines) != 4:
            raise GitUnreadable(found.stderr.decode("utf-8", "replace").strip() or f"not a Git repository: {self.root}")
        git_dir, common, objects, bare = lines
        self._common, self._config_files = Path(common), (Path(common) / "config", Path(git_dir) / "config.worktree")
        stamp = self._stat()
        kept, programs = self._settings()
        environ = {"GIT_DIR": git_dir, "GIT_OBJECT_DIRECTORY": objects}
        if bare != "true":
            top = self.locate("--show-toplevel")
            if top.returncode != 0:
                raise GitUnreadable(top.stderr.decode("utf-8", "replace").strip())
            environ["GIT_WORK_TREE"] = os.fsdecode(top.stdout).rstrip("\r\n")
        if self._remove is not None:
            self._remove()
        self._private = Path(tempfile.mkdtemp(prefix="aqt-git-"))
        self._remove = weakref.finalize(self, _discard, self._private)
        (self._private / "config").write_bytes(b"".join(kept))
        for name in LINKED_DIRS:
            if (self._common / name).is_dir():
                _link_dir(self._common / name, self._private / name)
        if not platform.IS_WINDOWS:
            for name in LINKED_FILES:                     # a file that does not exist yet may appear later
                os.symlink(self._common / name, self._private / name)
        self._environ = {**environ, "GIT_COMMON_DIR": str(self._private)}
        self._programs, self._stamp = programs, stamp

    def _stat(self) -> tuple:
        """What tells that the configuration was edited. Only for freshness: what Git gets is the copy."""
        found = []
        for path in self._config_files:
            try:
                info = path.stat()
                found.append((info.st_mtime_ns, info.st_size, info.st_ino))
            except OSError:
                found.append(None)
        return tuple(found)

    def _settings(self) -> tuple[list[bytes], list[str]]:
        """(the lines of the private configuration, the settings of the repository that name a program)."""
        listed = self._git("-C", str(self.root), "config", "--list", "--show-scope", "--includes", "-z")
        if listed.returncode != 0:
            raise GitUnreadable(listed.stderr.decode("utf-8", "replace").strip())
        fields = listed.stdout.split(b"\0")
        own, outside = [], {}
        for scope, entry in zip(fields[::2], fields[1::2]):
            name, given, value = entry.partition(b"\n")
            key = os.fsdecode(name)
            if scope in (b"local", b"worktree"):
                own.append((key, value if given else None))
            elif scope in (b"system", b"global"):
                outside[key] = value
        kept, programs = [], []
        for key, value in own:
            if KEPT.fullmatch(key):
                kept.append(_line(key, value))
            elif PROGRAMS.fullmatch(key) and value and outside.get(key) != value:
                if key != "core.fsmonitor" or not BOOLEAN.fullmatch(os.fsdecode(value)):
                    programs.append(key)
        return kept, [_shown(key) for key in sorted(set(programs))]

    def _copy_files(self) -> None:
        """Windows: a link to a file needs a privilege there, so the current files are copied for each command."""
        for name in LINKED_FILES:
            try:
                shutil.copyfile(self._common / name, self._private / name)
            except FileNotFoundError:
                (self._private / name).unlink(missing_ok=True)


def _shown(key: str) -> str:
    """A setting's name for a message. The middle part is the project's own text, perhaps an agent's."""
    text = "".join(c if c.isascii() and c.isprintable() else "?" for c in key)
    return text if len(text) <= 80 else text[:50] + "..." + text[-20:]


def _line(key: str, value: bytes | None) -> bytes:
    """One setting in the syntax of a Git configuration file."""
    section, _, rest = key.partition(".")
    sub, _, name = rest.rpartition(".")
    head = section.encode()
    if sub:
        head += b' "' + os.fsencode(sub).replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'
    line = b"[" + head + b"]\n\t" + name.encode()
    if value is not None:
        quoted = value.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n").replace(b"\t", b"\\t")
        line += b' = "' + quoted + b'"'
    return line + b"\n"


def _link_dir(target: Path, link: Path) -> None:
    if platform.IS_WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def _discard(folder: Path) -> None:
    """Remove a private folder: first the links themselves, so that nothing they point to is touched."""
    for name in LINKED_DIRS:
        link = folder / name
        try:
            os.rmdir(link) if platform.IS_WINDOWS else os.unlink(link)
        except FileNotFoundError:
            continue
        except OSError:
            return                                        # leave the folder rather than follow a link
    shutil.rmtree(folder, ignore_errors=True)
