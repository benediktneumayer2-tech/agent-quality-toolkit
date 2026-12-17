#!/usr/bin/env bash
# Run every package's test suite (each in its own .venv), then the integration demo test and
# the tests of the release scripts (scripts/tests), and print a summary table. Missing virtual
# environments are created with uv.
# All runs see throw-away HOME and XDG directories, so nothing is
# written to the real ~/.local/state/aqt or ~/.config/aqt.
#
# aqt-egress needs Python 3.12+: with an older interpreter its suite is skipped (shown in the table).
# On Windows it runs in Git Bash (CI's test-windows job): the venvs keep Scripts/python.exe, and the throw-away
# folders also stand in for USERPROFILE, APPDATA and LOCALAPPDATA.
#
# Usage: scripts/test_all.sh [PACKAGE...]      e.g. scripts/test_all.sh aqt-trail aqt-signoff
# AQT_TEST_FULL_LOG=1 prints the whole log of a failing suite (CI), not only its last lines.
# Exit 0 when every suite passed.
set -uo pipefail

SUITE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGES=(aqt-spec aqt-trail aqt-signoff aqt-change aqt-sensei aqt-quarantine aqt-validate aqt-capa aqt-ui aqt-cli
          aqt-egress)
[ $# -gt 0 ] && PACKAGES=("$@")
REAL_HOME="$HOME"
REAL_DIRS=("$REAL_HOME/.local/state/aqt" "$REAL_HOME/.config/aqt" "$REAL_HOME/Library/Application Support/AQT")
VENV_PY=bin/python
WINDOWS=0
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
        WINDOWS=1
        VENV_PY=Scripts/python.exe
        REAL_DIRS+=("$(cygpath -u "$APPDATA")/AQT" "$(cygpath -u "$LOCALAPPDATA")/AQT") ;;
esac
EXISTED=()   # parallel to REAL_DIRS (indexed, not associative: macOS ships bash 3.2)
for dir in "${REAL_DIRS[@]}"; do [ -e "$dir" ] && EXISTED+=(1) || EXISTED+=(0); done

command -v uv >/dev/null || { echo "uv is required (https://docs.astral.sh/uv/)" >&2; exit 2; }

ensure_venv() {   # $1 = package directory name
    local pkg="$1" dir="$SUITE/$1"
    [ -x "$dir/.venv/$VENV_PY" ] && return 0
    echo "creating $pkg/.venv with uv"
    local extra=()
    case "$pkg" in
        aqt-spec) ;;
        aqt-validate) extra=(-e ../aqt-spec -e ../aqt-quarantine) ;;   # detector plug-in tests
        aqt-egress) extra=(-e "../aqt-spec[schema]" -e ../aqt-trail) ;;   # records verified by a real writer
        aqt-ui) extra=(-e ../aqt-spec -e ../aqt-trail -e ../aqt-quarantine -e ../aqt-signoff -e ../aqt-change
                       -e ../aqt-capa -e ../aqt-validate)                    # every view
                if [ "$WINDOWS" = 1 ] && python_ok aqt-egress; then
                    extra+=(-e ../aqt-egress)                              # the Windows Activity acceptance uses the recorder
                fi ;;
        aqt-cli) extra=(-e "../aqt-spec[schema]" -e ../aqt-trail -e ../aqt-signoff -e ../aqt-change -e ../aqt-sensei
                        -e ../aqt-quarantine -e ../aqt-validate -e ../aqt-capa -e ../aqt-ui) ;;   # the umbrella: all
        *) extra=(-e ../aqt-spec) ;;
    esac
    (cd "$dir" && uv venv -q .venv && uv pip install -q --python ".venv/$VENV_PY" ${extra[@]+"${extra[@]}"} -e ".[test]")
}

python_ok() {  # $1 = package directory name; aqt-egress needs Python 3.12 or newer
    [ "$1" = aqt-egress ] || return 0
    local py="$SUITE/$1/.venv/$VENV_PY"
    if [ ! -x "$py" ]; then
        py="$(uv python find ${UV_PYTHON:+"$UV_PYTHON"})" || return 2   # what uv venv would take
    fi
    "$py" -c 'import sys; sys.exit(10 if sys.version_info < (3, 12) else 0)'
}

ensure_demo_venv() {
    local py="$SUITE/examples/demo/.venv/$VENV_PY"
    [ -x "$py" ] && return 0
    echo "creating examples/demo/.venv with uv"
    (cd "$SUITE" && uv venv -q examples/demo/.venv && uv pip install -q --python "$py" -e "aqt-spec[schema]" \
        -e aqt-trail -e aqt-signoff -e aqt-change -e aqt-sensei -e aqt-quarantine -e aqt-validate -e aqt-capa pytest)
}

SANDBOX_BASE="${TMPDIR:-/tmp}"
# macOS: $TMPDIR is about 50 bytes long and AF_UNIX socket paths are limited to 104 bytes
[ "$(uname)" = Darwin ] && SANDBOX_BASE=/tmp
SANDBOX="$(mktemp -d "$SANDBOX_BASE/aqt-test-all-XXXXXX")" || exit 1
RUNTIME=""
trap 'rm -rf "$SANDBOX" "$RUNTIME"' EXIT
RUNTIME="$(mktemp -d /tmp/aqtr-XXXXXX)" || exit 1  # short path: AF_UNIX socket paths are limited
chmod 700 "$RUNTIME" || exit 1

run_isolated() {  # run a command with throw-away HOME/XDG dirs and without AQT_* overrides
    local name
    local unset_args=()
    for name in $(env | sed -n 's/^\(AQT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset_args+=(-u "$name"); done
    local windows=()
    [ "$WINDOWS" = 1 ] && windows=(USERPROFILE="$(cygpath -w "$SANDBOX/home")" APPDATA="$(cygpath -w "$SANDBOX/appdata")"
                                   LOCALAPPDATA="$(cygpath -w "$SANDBOX/localappdata")" TEMP="$(cygpath -w "$SANDBOX/tmp")"
                                   TMP="$(cygpath -w "$SANDBOX/tmp")")
    env ${unset_args[@]+"${unset_args[@]}"} HOME="$SANDBOX/home" XDG_STATE_HOME="$SANDBOX/state" XDG_CONFIG_HOME="$SANDBOX/config" \
        XDG_CACHE_HOME="$SANDBOX/cache" XDG_RUNTIME_DIR="$RUNTIME" TMPDIR="$SANDBOX/tmp" GIT_CONFIG_NOSYSTEM=1 \
        GIT_CONFIG_GLOBAL="$SANDBOX/gitconfig" PYTHONDONTWRITEBYTECODE=1 ${windows[@]+"${windows[@]}"} "$@"
}

count() {  # $1 = word, $2 = pytest summary line
    echo "$2" | grep -oE "[0-9]+ $1" | head -1 | grep -oE "^[0-9]+" || echo 0
}

ROWS=()
STATUS=0
run_suite() {  # $1 = label, $2 = directory, $3 = python, $4... = pytest args
    local label="$1" dir="$2" py="$3"; shift 3
    mkdir -p "$SANDBOX/home" "$SANDBOX/state" "$SANDBOX/config" "$SANDBOX/tmp" "$SANDBOX/appdata" "$SANDBOX/localappdata"
    local log="$SANDBOX/$label.log" start end
    start=$(date +%s)
    (cd "$dir" && run_isolated "$py" -m pytest -q -p no:cacheprovider "$@") >"$log" 2>&1
    local code=$?
    end=$(date +%s)
    local line
    line=$(grep -E "(passed|failed|error|no tests ran)" "$log" | tail -1)
    local passed failed errors skipped
    passed=$(count passed "$line"); failed=$(count failed "$line")
    errors=$(count error "$line"); skipped=$(count skipped "$line")
    local result="ok"
    if [ "$code" -ne 0 ]; then
        result="FAIL"; STATUS=1
        if [ -n "${AQT_TEST_FULL_LOG:-}" ]; then echo "---- $label (exit $code):"; cat "$log"
        else echo "---- $label (exit $code), last lines:"; tail -25 "$log"; fi
    fi
    ROWS+=("$(printf '%-16s %7s %7s %7s %7s %6ss  %s' "$label" "$passed" "$failed" "$errors" "$skipped" \
        "$((end - start))" "$result")")
    echo "$label: $result ($line)"
}

for pkg in "${PACKAGES[@]}"; do
    [ -d "$SUITE/$pkg" ] || { echo "no package $pkg" >&2; STATUS=1; continue; }
    python_ok "$pkg"
    case "$?" in
        0) ;;
        10) echo "$pkg: skipped (needs Python 3.12 or newer)"
            ROWS+=("$(printf '%-16s %s' "$pkg" "skipped: needs Python 3.12 or newer")")
            continue ;;
        *) echo "$pkg: no usable Python interpreter" >&2
           ROWS+=("$(printf '%-16s %s' "$pkg" "Python setup FAILED")")
           STATUS=1
           continue ;;
    esac
    ensure_venv "$pkg" || { ROWS+=("$(printf '%-16s %s' "$pkg" "venv setup FAILED")"); STATUS=1; continue; }
    run_suite "$pkg" "$SUITE/$pkg" "$SUITE/$pkg/.venv/$VENV_PY"
done
if [ $# -eq 0 ]; then
    if ensure_demo_venv; then
        run_suite "demo" "$SUITE" "$SUITE/examples/demo/.venv/$VENV_PY" examples/demo/test_demo.py
        run_suite "scripts" "$SUITE/scripts" "$SUITE/examples/demo/.venv/$VENV_PY" tests
    else
        ROWS+=("$(printf '%-16s %s' "demo/scripts" "venv setup FAILED")")
        STATUS=1
    fi
fi

echo
printf '%-16s %7s %7s %7s %7s %7s  %s\n' "suite" "passed" "failed" "errors" "skipped" "time" "result"
printf '%s\n' "${ROWS[@]}"

for i in "${!REAL_DIRS[@]}"; do
    dir="${REAL_DIRS[$i]}"
    if [ -e "$dir" ] && [ "${EXISTED[$i]}" = 0 ]; then
        echo "ERROR: $dir was created during the test run" >&2
        STATUS=1
    fi
done
exit $STATUS
