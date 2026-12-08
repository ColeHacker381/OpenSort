
#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# -----------------------------------------------
# Resolve XDG directories
# -----------------------------------------------

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"

case "$DATA_HOME" in
    /*) ;;
    *) DATA_HOME="$HOME/.local/share" ;;
esac

case "$CONFIG_HOME" in
    /*) ;;
    *) CONFIG_HOME="$HOME/.config" ;;
esac

INSTALL_DIR="$DATA_HOME/opensort"
VENV="$INSTALL_DIR/venv"

CONFIG_DIR="$CONFIG_HOME/opensort"
CONFIG="$CONFIG_DIR/local.json"

BIN_DIR="$HOME/.local/bin"
LAUNCHER="$BIN_DIR/opensort"

echo "========================================"
echo " OpenSort Installer"
echo "========================================"

echo "Source:        $ROOT"
echo "Installation:  $INSTALL_DIR"
echo "Configuration: $CONFIG"
echo "Executable:    $LAUNCHER"
echo

# -----------------------------------------------
# Preflight
# -----------------------------------------------

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "OpenSort currently supports Linux only."
    exit 1
fi

python3 -c '
import sys

if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11 or newer is required")
'

if [[ -e "$VENV" || -L "$VENV" ]]; then
    echo "An installation already exists at:"
    echo "$VENV"
    echo "Refusing to overwrite it."
    exit 1
fi

if [[ -e "$LAUNCHER" || -L "$LAUNCHER" ]]; then
    echo "An executable already exists:"
    echo "$LAUNCHER"
    echo "Refusing to overwrite it."
    exit 1
fi

if [[ ! -f "$ROOT/opensort/resources/default.json" ]]; then
    echo "Bundled default configuration is missing."
    exit 1
fi

mkdir -p "$INSTALL_DIR" "$CONFIG_DIR" "$BIN_DIR"

BUILD_DIR="$(mktemp -d)"

trap 'rm -rf -- "$BUILD_DIR"' EXIT

# -----------------------------------------------
# Build the independent installation
# -----------------------------------------------

echo "[1/5] Creating virtual environment"

python3 -m venv "$VENV"

PYTHON="$VENV/bin/python"

echo "[2/5] Building OpenSort wheel"

"$PYTHON" -m pip wheel \
    --no-deps \
    --wheel-dir "$BUILD_DIR" \
    "$ROOT"

wheels=("$BUILD_DIR"/opensort-*.whl)

if [[ "${#wheels[@]}" -ne 1 || ! -f "${wheels[0]}" ]]; then
    echo "Expected exactly one OpenSort wheel."
    exit 1
fi

echo "[3/5] Installing OpenSort and Textual"

"$PYTHON" -m pip install "${wheels[0]}[ui]"

# -----------------------------------------------
# Initialize or migrate personal configuration
# -----------------------------------------------

echo "[4/5] Preparing configuration"

(
    cd "$BUILD_DIR"

    "$PYTHON" -I - "$ROOT" "$CONFIG" <<'PY'
import os
import sys

from pathlib import Path

from opensort.config import load_config
from opensort.classifier import Classifier
from opensort.paths import bundled_config_path

root = Path(sys.argv[1])
destination = Path(sys.argv[2])

if destination.exists() or destination.is_symlink():

    if destination.is_symlink():
        raise SystemExit("Refusing configuration symlink")

    Classifier(load_config(destination))

    print("Existing configuration preserved.")

else:

    legacy = root / "config/local.json"

    source = (
        legacy
        if legacy.is_file()
        else bundled_config_path()
    )

    Classifier(load_config(source))

    payload = source.read_bytes()

    fd = os.open(
        destination,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        0o600,
    )

    with os.fdopen(fd, "wb") as file:
        file.write(payload)
        file.flush()
        os.fsync(file.fileno())

    print(f"Configuration copied from: {source}")
PY

    "$PYTHON" -I -m opensort --version

    "$PYTHON" -I -m opensort --help >/dev/null
)

# -----------------------------------------------
# Install the user command
# -----------------------------------------------

echo "[5/5] Installing executable"

ln -sT "$VENV/bin/opensort" "$LAUNCHER"

echo
echo "========================================"
echo " Installation complete"
echo "========================================"

echo "Launch with:"
echo "  $LAUNCHER tui"

echo
echo "Systemd automation was not modified."
echo "Existing journals and snapshots were preserved."

if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo
    echo "Add this to your shell configuration:"
    echo 'export PATH="$HOME/.local/bin:$PATH"'
fi
