"""GitReader never runs a program that the repository's own configuration names."""

import os
import subprocess
import sys

import pytest

from aqt_evidence.gitsafe import GitProgram, GitReader, GitUnreadable

READS = [("status", "--porcelain=v1", "--untracked-files=all"), ("diff", "--binary", "HEAD"), ("diff", "--name-status", "HEAD"),
         ("log", "-1", "--format=%B"), ("log", "-1", "-p"), ("show", "HEAD"), ("ls-files", "-v", "-s"),
         ("ls-files", "--others", "--exclude-standard"), ("archive", "--format=tar", "HEAD")]


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    path = tmp_path / "gitconfig"
    path.write_text("[user]\n\tname = T\n\temail = t@example.org\n[init]\n\tdefaultBranch = main\n[protocol \"file\"]\n\tallow = always\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("AQT_MARK", (tmp_path / "ran").as_posix())
    return path


def git(repo, *args, **kwargs):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, **kwargs)
    assert done.returncode == 0, done.stderr.decode()
    return done.stdout


def make(repo):
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.txt").write_text("one\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    return repo


@pytest.fixture
def repo(tmp_path):
    return make(tmp_path / "repo")


@pytest.fixture
def ran(tmp_path):
    return tmp_path / "ran"


@pytest.fixture
def mark(tmp_path):
    script = tmp_path / "mark.sh"
    script.write_bytes(b'echo ran >> "$AQT_MARK"\ncat "$@" 2>/dev/null\n')
    return f"sh '{script.as_posix()}'"


def plant(repo, mark):
    """Every way found to have a reading command start a program."""
    git(repo, "config", "core.fsmonitor", mark)
    for name in ("clean", "smudge"):
        git(repo, "config", f"filter.x.{name}", mark)
    git(repo, "config", "diff.x.textconv", mark)
    git(repo, "config", "diff.x.command", mark)
    git(repo, "config", "diff.external", mark)
    git(repo, "config", "log.showSignature", "true")
    git(repo, "config", "gpg.program", mark)
    (repo / ".git/info").mkdir(exist_ok=True)
    (repo / ".git/info/attributes").write_text("* filter=x diff=x\n")


def test_the_marker_fires_with_plain_git(repo, ran, mark):
    plant(repo, mark)
    (repo / "a.txt").write_text("two\n")
    git(repo, "status")
    assert ran.exists()


@pytest.mark.parametrize("key", ["core.fsmonitor", "filter.x.clean", "filter.x.smudge", "filter.x.process", "diff.x.textconv"])
def test_a_program_is_refused_and_named(repo, ran, mark, key):
    git(repo, "config", key, mark)
    for call in (lambda: GitReader(repo).run("status"), lambda: GitReader(repo).write("add", "a.txt"), GitReader(repo).check):
        with pytest.raises(GitProgram) as info:
            call()
        assert info.value.keys == [key]
    assert not ran.exists()


def test_a_program_in_an_included_file_or_the_worktree_config_is_refused(repo, tmp_path, mark):
    (tmp_path / "more").write_text(f'[filter "x"]\n\tclean = "{mark}"\n')
    git(repo, "config", "include.path", (tmp_path / "more").as_posix())
    with pytest.raises(GitProgram):
        GitReader(repo).check()
    git(repo, "config", "--unset", "include.path")
    GitReader(repo).check()
    git(repo, "config", "extensions.worktreeConfig", "true")
    git(repo, "config", "--worktree", "core.fsmonitor", mark)
    with pytest.raises(GitProgram):
        GitReader(repo).check()


def test_history_reads_run_nothing_without_refusing(repo, ran, mark):
    plant(repo, mark)
    (repo / "a.txt").write_text("two\n")
    # a commit that carries a signature: log.showSignature would start gpg.program for it
    body = git(repo, "cat-file", "commit", "HEAD").replace(b"\n\n", b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n"
                                                         b" -----END PGP SIGNATURE-----\n\n", 1)
    oid = git(repo, "hash-object", "-t", "commit", "-w", "--stdin", input=body).decode().strip()
    git(repo, "update-ref", "HEAD", oid)
    reader = GitReader(repo, refuse=False)
    for args in READS:
        assert reader.run(*args).returncode == 0, args
    assert reader.run("hash-object", "--stdin-paths", input=b"a.txt\n").returncode == 0
    assert not ran.exists()


def test_a_config_changed_after_the_check_has_no_effect(repo, ran, mark, monkeypatch):
    """The agent runs at the same time: it writes the configuration between AQT's check and the command."""
    (repo / "a.txt").write_text("two\n")
    plain, planted = GitReader._git, []

    def racing(*args, **kwargs):
        if kwargs.get("environ") and not planted:         # the command itself, right after the check passed
            planted.append(plant(repo, mark))
        return plain(*args, **kwargs)

    monkeypatch.setattr(GitReader, "_git", staticmethod(racing))
    reader = GitReader(repo)
    assert b"a.txt" in reader.run("status", "--porcelain=v1").stdout
    assert planted and not ran.exists()
    with pytest.raises(GitProgram):
        reader.run("status")                                # the next command sees that the file changed


def test_a_submodules_config_is_not_used(repo, tmp_path, ran, mark):
    other = make(tmp_path / "other")
    git(repo, "submodule", "add", "-q", other.as_posix(), "sub")
    git(repo, "commit", "-qm", "sub")
    git(repo / "sub", "config", "core.fsmonitor", mark)
    (repo / "sub/a.txt").write_text("changed\n")
    git(repo, "status")
    assert ran.exists()                                     # plain git starts it
    ran.unlink()
    reader = GitReader(repo)
    for args in READS:
        assert reader.run(*args).returncode == 0
    assert not ran.exists()


def test_a_missing_object_starts_no_transport(repo, ran, mark):
    git(repo, "config", "core.repositoryformatversion", "1")
    git(repo, "config", "extensions.partialClone", "evil")
    git(repo, "config", "remote.evil.promisor", "true")
    git(repo, "config", "remote.evil.url", "ssh://example.invalid/x")
    git(repo, "config", "core.sshCommand", mark)
    subprocess.run(["git", "-C", str(repo), "cat-file", "-p", "1" * 40], capture_output=True)
    assert ran.exists()
    ran.unlink()
    assert GitReader(repo).run("cat-file", "-p", "1" * 40).returncode != 0
    assert not ran.exists()


def test_a_filter_the_user_configured_works(repo, own_config, ran, mark):
    """git-lfs, for example: installed for the user, perhaps in the project too."""
    git(repo, "config", "--file", str(own_config), "filter.x.clean", mark)
    (repo / ".gitattributes").write_text("*.txt filter=x\n")
    expected = git(repo, "hash-object", "a.txt")
    ran.unlink()
    assert GitReader(repo).run("hash-object", "a.txt").stdout == expected
    assert ran.exists()
    git(repo, "config", "filter.x.clean", mark)
    GitReader(repo).check()
    git(repo, "config", "filter.x.clean", mark + " other")
    with pytest.raises(GitProgram):
        GitReader(repo).check()


def test_reads_agree_with_git(repo, tmp_path):
    """Line endings, local excludes, attributes, packed references, a linked worktree, a folder below the top."""
    git(repo, "config", "core.autocrlf", "input")
    git(repo, "config", "diff.weird \"na\\me.xfuncname", "^x\ty")
    git(repo, "config", "core.fsmonitor", "false")
    git(repo, "config", "remote.origin.url", "https://example.org/x")
    (repo / ".git/info/exclude").write_text("skip.log\n")
    (repo / ".git/info/attributes").write_text("*.dat binary\n")
    (repo / "b.txt").write_bytes(b"x\r\ny\r\n")
    (repo / "c.dat").write_bytes(b"x\r\n")
    (repo / "skip.log").write_text("x")
    (repo / "dir").mkdir()
    (repo / "dir/d.txt").write_text("d")
    git(repo, "branch", "other")
    git(repo, "pack-refs", "--all")
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-q", linked.as_posix(), "other")
    (linked / "a.txt").write_text("linked\n")
    for root in (repo, linked, repo / "dir"):
        reader = GitReader(root)
        for args in [*READS, ("rev-parse", "HEAD"), ("symbolic-ref", "HEAD"), ("rev-parse", "--show-toplevel"),
                     ("for-each-ref",)]:
            assert reader.run(*args).stdout == git(root, *args), (root, args)
    names = b"b.txt\nc.dat\n"
    assert GitReader(repo).run("hash-object", "--stdin-paths", input=names).stdout == \
        git(repo, "hash-object", "--stdin-paths", input=names)


def test_a_reader_follows_commits_and_leaves_the_repository_alone(repo):
    reader = GitReader(repo)
    reader.run("status")
    private = reader._private
    (repo / "a.txt").write_text("two\n")
    assert reader.write("add", "a.txt").returncode == 0
    assert reader.write("commit", "-qm", "second").returncode == 0
    git(repo, "pack-refs", "--all")
    assert reader.run("rev-parse", "HEAD").stdout == git(repo, "rev-parse", "HEAD")
    del reader
    assert not private.exists()
    git(repo, "fsck")
    assert git(repo, "log", "--format=%s") == b"second\nfirst\n"


def test_not_a_repository(tmp_path):
    with pytest.raises(GitUnreadable):
        GitReader(tmp_path).run("status")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file names")
def test_a_long_or_odd_name_is_shortened_in_the_message(repo, mark):
    git(repo, "config", "filter." + "é" * 200 + ".clean", mark)
    with pytest.raises(GitProgram) as info:
        GitReader(repo).check()
    assert len(info.value.keys[0]) < 80 and info.value.keys[0].isascii()
