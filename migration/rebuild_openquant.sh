#!/usr/bin/env bash

set -euo pipefail

SOURCE="$HOME/coding/OpenQuant"
DEST="$HOME/Projects/Personal/OpenQuant"

OLD_PY="$SOURCE/.venv/bin/python"

# --------------------------------------------------
# Preflight
# --------------------------------------------------

if [[ ! -L "$SOURCE" ]]; then
    echo "[STOP] Expected compatibility symlink missing."
    echo "Complete the previous OpenQuant migration first."
    exit 1
fi

if [[ "$(realpath "$SOURCE")" != "$(realpath "$DEST")" ]]; then
    echo "[STOP] Compatibility symlink points elsewhere."
    exit 1
fi

test -d "$DEST/.git"
test -x "$OLD_PY"

unset PYTHONPATH PYTHONHOME VIRTUAL_ENV

BACKUP=$(mktemp -d \
    "$HOME/Projects/Personal/.openquant-migration.XXXXXX")

cd "$DEST"

# --------------------------------------------------
# Capture the existing environment
# --------------------------------------------------

echo "========== EXISTING ENVIRONMENT =========="

BASE_PY=$("$OLD_PY" -c \
    'import sys; print(sys._base_executable)')

test -x "$BASE_PY"

"$OLD_PY" --version

echo "Base interpreter: $BASE_PY"

if "$OLD_PY" -m pip --version >/dev/null 2>&1; then

    "$OLD_PY" -m pip freeze \
        > "$BACKUP/requirements_original.txt"

elif command -v uv >/dev/null 2>&1; then

    uv pip freeze --python "$OLD_PY" \
        > "$BACKUP/requirements_original.txt"

else
    echo "[STOP] Neither pip nor uv is available."
    exit 1
fi

# Replace references to the old project location.
"$OLD_PY" - \
    "$BACKUP" "$SOURCE" "$DEST" <<'PY'
import sys
from pathlib import Path

backup = Path(sys.argv[1])
source = sys.argv[2]
destination = sys.argv[3]

requirements = (
    backup / "requirements_original.txt"
).read_text()

requirements = requirements.replace(
    source,
    destination,
)

(
    backup / "requirements_relocated.txt"
).write_text(requirements)
PY

# --------------------------------------------------
# Establish a functional baseline
# --------------------------------------------------

echo "========== BASELINE TESTS =========="

"$OLD_PY" -m pytest -q \
    | tee "$BACKUP/pytest_before.txt"

git rev-parse HEAD > "$BACKUP/commit_before.txt"

git status --porcelain=v1 --untracked-files=all \
    > "$BACKUP/git_before.txt"

# --------------------------------------------------
# Automatic rollback
# --------------------------------------------------

rollback() {
    local rc=$?

    if [[ "$rc" -eq 0 ]]; then
        return
    fi

    trap - EXIT
    set +e

    echo
    echo "[ERROR] Migration failed."
    echo "Attempting environment rollback..."

    if [[ -d "$BACKUP/original_venv" ]]; then

        if [[ -e "$DEST/.venv" || -L "$DEST/.venv" ]]; then
            mv -nT -- \
                "$DEST/.venv" \
                "$BACKUP/failed_venv"
        fi

        if [[ ! -e "$DEST/.venv" && ! -L "$DEST/.venv" ]]; then
            mv -nT -- \
                "$BACKUP/original_venv" \
                "$DEST/.venv"
        fi
    fi

    if [[ -L "$BACKUP/compatibility_link" ]]; then

        if [[ ! -e "$SOURCE" && ! -L "$SOURCE" ]]; then
            mv -nT -- \
                "$BACKUP/compatibility_link" \
                "$SOURCE"
        fi
    fi

    if [[ -x "$OLD_PY" && -L "$SOURCE" \
          && ! -e "$BACKUP/original_venv" ]]; then
        echo "Original environment restored."
    else
        echo "Rollback requires manual inspection."
    fi

    echo "Backup directory: $BACKUP"

    exit "$rc"
}

trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# --------------------------------------------------
# Preserve old environment and compatibility link
# --------------------------------------------------

echo "========== PRESERVING OLD ENVIRONMENT =========="

mv -nT -- \
    "$DEST/.venv" \
    "$BACKUP/original_venv"

test ! -e "$DEST/.venv"
test -d "$BACKUP/original_venv"

mv -nT -- \
    "$SOURCE" \
    "$BACKUP/compatibility_link"

test ! -L "$SOURCE"
test ! -e "$SOURCE"

# --------------------------------------------------
# Build replacement environment
# --------------------------------------------------

echo "========== REBUILDING ENVIRONMENT =========="

if command -v uv >/dev/null 2>&1; then

    uv venv --python "$BASE_PY" "$DEST/.venv"

    uv pip install \
        --python "$DEST/.venv/bin/python" \
        -r "$BACKUP/requirements_relocated.txt"

    uv pip check \
        --python "$DEST/.venv/bin/python"

else

    "$BASE_PY" -m venv "$DEST/.venv"

    "$DEST/.venv/bin/python" -m pip install \
        -r "$BACKUP/requirements_relocated.txt"

    "$DEST/.venv/bin/python" -m pip check

fi

NEW_PY="$DEST/.venv/bin/python"

# --------------------------------------------------
# Verify Python and project functionality
# --------------------------------------------------

echo "========== VERIFYING NEW ENVIRONMENT =========="

"$NEW_PY" --version

"$NEW_PY" -c '
from pathlib import Path
import openquant
import sys

module = Path(openquant.__file__).resolve()

print("Python:", sys.executable)
print("OpenQuant:", module)

assert module.is_relative_to(Path.cwd())
'

echo "========== POST-MIGRATION TESTS =========="

"$NEW_PY" -m pytest -q \
    | tee "$BACKUP/pytest_after.txt"

# --------------------------------------------------
# Verify Git state
# --------------------------------------------------

git rev-parse HEAD > "$BACKUP/commit_after.txt"

git status --porcelain=v1 --untracked-files=all \
    > "$BACKUP/git_after.txt"

diff -u \
    "$BACKUP/commit_before.txt" \
    "$BACKUP/commit_after.txt"

diff -u \
    "$BACKUP/git_before.txt" \
    "$BACKUP/git_after.txt"

test ! -e "$SOURCE"
test ! -L "$SOURCE"

# --------------------------------------------------
# Finalize
# --------------------------------------------------

trap - EXIT INT TERM

echo
echo "========== MIGRATION SUCCESSFUL =========="
echo "Project: $DEST"
echo "Python:  $NEW_PY"
echo "Backup:  $BACKUP"
echo
echo "Old compatibility symlink removed."
echo "Original virtual environment preserved."

