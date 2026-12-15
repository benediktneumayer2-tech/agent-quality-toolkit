"""The CI entry points must fail when they did not perform the requested checks."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def executable(path, commands):
    path.write_text("#!/bin/sh\n" + commands)
    path.chmod(0o700)


@pytest.fixture
def stand_ins(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("uses POSIX shell stand-ins")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return bin_dir


def run(script, *args):
    return subprocess.run(["bash", str(script), *map(str, args)], capture_output=True, text=True, timeout=30)


def test_missing_demo_environment_fails(tmp_path, stand_ins):
    suite = tmp_path / "suite"
    scripts = suite / "scripts"
    scripts.mkdir(parents=True)
    script = scripts / "test_all.sh"
    script.write_bytes((REPO / "scripts/test_all.sh").read_bytes())
    for package in ("aqt-spec", "aqt-trail", "aqt-signoff", "aqt-change", "aqt-sensei", "aqt-quarantine",
                    "aqt-validate", "aqt-capa", "aqt-ui", "aqt-cli", "aqt-egress"):
        python = suite / package / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        executable(python, 'if [ "$1" = -c ]; then echo 1; else echo "1 passed"; fi\n')
    executable(stand_ins / "uv", "exit 1\n")
    result = run(script)
    assert result.returncode != 0, result.stdout
    assert "venv setup FAILED" in result.stdout


def test_requested_egress_fails_if_uv_cannot_find_a_python(tmp_path, stand_ins):
    suite = tmp_path / "suite"
    (suite / "scripts").mkdir(parents=True)
    (suite / "aqt-egress").mkdir()
    script = suite / "scripts/test_all.sh"
    script.write_bytes((REPO / "scripts/test_all.sh").read_bytes())
    executable(stand_ins / "uv", "exit 1\n")
    result = run(script, "aqt-egress")
    assert result.returncode != 0, result.stdout


def test_unreachable_dist_stops_before_building(tmp_path, stand_ins, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    shell_env = tmp_path / "shell-env"
    # Simulate a directory that exists but cannot be entered, even when pytest is run as root.
    shell_env.write_text('cd() { if [ "${@: -1}" = "$TEST_DIST" ]; then return 1; fi; builtin cd "$@"; }\n')
    monkeypatch.setenv("BASH_ENV", str(shell_env))
    monkeypatch.setenv("TEST_DIST", str(dist))
    executable(stand_ins / "uv", 'echo "unexpected uv call" >&2\nexit 1\n')
    result = run(REPO / "scripts/clean_install_check.sh", "--dist", dist)
    assert result.returncode != 0 and str(dist) in result.stderr, result
    assert "unexpected uv call" not in result.stderr


@pytest.mark.parametrize("lookup,probe", [(1, 0), (0, 1)], ids=["lookup", "version-probe"])
def test_clean_install_requires_a_usable_python(stand_ins, lookup, probe):
    executable(stand_ins / "python", f"exit {probe}\n")
    executable(stand_ins / "uv", f'''if [ "$1 $2" = "python find" ]; then
    printf '%s\\n' "$(dirname "$0")/python"
    exit {lookup}
fi
echo "unexpected uv call" >&2
exit 1
''')
    result = run(REPO / "scripts/clean_install_check.sh")
    assert result.returncode != 0 and "no usable Python interpreter" in result.stderr, result
    assert "unexpected uv call" not in result.stderr
    assert "aqt-egress left out" not in result.stdout


VALID_SMOKE = '{"smoke":"ok","core_ready_ms":2,"first_response_ms":3,"page_ms":4,"error":null}'


@pytest.mark.parametrize("output,runs,success", [
    ("", "1", False),
    ('{"smoke":', "1", False),
    ('{"smoke":"failed","error":"core missing"}', "1", False),
    ('{"smoke":"ok","page_ms":null}', "1", False),
    (VALID_SMOKE, "0", False),
    (VALID_SMOKE, "2", True),
])
def test_desktop_smoke_requires_a_successful_result(tmp_path, stand_ins, monkeypatch, output, runs, success):
    executable(stand_ins / "xvfb-run", 'shift 3\nexec "$@"\n')
    executable(stand_ins / "dbus-run-session", 'shift 2\nexec "$@"\n')
    app = tmp_path / "app"
    executable(app, 'echo "test log"\nprintf "%s\\n" "$TEST_SMOKE_OUTPUT"\n')
    monkeypatch.setenv("TEST_SMOKE_OUTPUT", output)
    monkeypatch.setenv("SMOKE_RUNS", runs)
    result = run(REPO / "aqt-desktop/scripts/smoke.sh", app)
    assert (result.returncode == 0) == success, result
    if success:
        assert result.stdout.splitlines() == [VALID_SMOKE, VALID_SMOKE]


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_desktop_smoke_keeps_core_diagnostics_out_of_result(tmp_path, stand_ins, monkeypatch, stream):
    executable(stand_ins / "xvfb-run", 'shift 3\nexec "$@" 2>&1\n')
    executable(stand_ins / "dbus-run-session", 'shift 2\nexec "$@"\n')
    app = tmp_path / "app"
    executable(app, 'if [ "$TEST_STREAM" = stderr ]; then exec >&2; else printf "[aqt core] " >&2; fi\n'
                    'printf "%s\\n" "$TEST_SMOKE_OUTPUT"\n')
    monkeypatch.setenv("TEST_STREAM", stream)
    monkeypatch.setenv("TEST_SMOKE_OUTPUT", VALID_SMOKE)
    result = run(REPO / "aqt-desktop/scripts/smoke.sh", app)
    if stream == "stdout":
        assert result.returncode == 0 and result.stdout.strip() == VALID_SMOKE, result
    else:
        assert result.returncode != 0 and "expected one desktop smoke result" in result.stderr, result


@pytest.mark.parametrize("output,uninstall_exit,error", [
    ("", "0", "expected one desktop smoke result"),
    ('{"smoke":"ok","core_ready_ms":2,"first_response_ms":3,"page_ms":null}', "0", "does not report success"),
    (VALID_SMOKE, "9", "uninstaller exit code 9"),
    (VALID_SMOKE, "0", None),
], ids=["missing-result", "invalid-result", "failed-uninstall", "success"])
def test_windows_smoke_requires_successful_result_and_uninstall(tmp_path, monkeypatch, output, uninstall_exit, error):
    pwsh = shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is required")
    monkeypatch.setenv("TEST_SMOKE_OUTPUT", output)
    monkeypatch.setenv("TEST_UNINSTALL_EXIT", uninstall_exit)
    # Exercise the smoke run and uninstall checks with stand-ins, without installing anything.
    original = (REPO / "aqt-desktop/scripts/smoke-windows.ps1").read_text(encoding="utf-8")
    checks = original.split("# 4. the app window\n", 1)[1]
    script = tmp_path / "checks.ps1"
    script.write_text("""
$ErrorActionPreference = 'Stop'
$work = Join-Path $PSScriptRoot 'work'
New-Item -ItemType Directory -Path $work | Out-Null
$dir = $work
$runtime = Join-Path $dir 'runtime'
$uninstaller = Join-Path $dir 'uninstall.exe'
$Runs = 1
function Start-Process($FilePath, $ArgumentList, [switch] $Wait, [switch] $PassThru,
                       $RedirectStandardOutput, $RedirectStandardError) {
    if ($ArgumentList -eq '--smoke') {
        Set-Content -LiteralPath $RedirectStandardOutput -Value @('test log', $env:TEST_SMOKE_OUTPUT)
        Set-Content -LiteralPath $RedirectStandardError -Value ''
        return [pscustomobject]@{ ExitCode = 0 }
    }
    if ($FilePath -ne $uninstaller -or $ArgumentList -ne '/S' -or -not $Wait) { throw 'unexpected process' }
    if ($PassThru) { return [pscustomobject]@{ ExitCode = [int] $env:TEST_UNINSTALL_EXIT } }
}
function Get-UninstallEntry {}
function Test-OnUserPath { $false }
""" + checks, encoding="utf-8")
    result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(script)],
                            capture_output=True, text=True, timeout=30)
    if error:
        assert result.returncode != 0 and error in result.stderr, result
    else:
        assert result.returncode == 0 and "uninstalled:" in result.stdout, result
