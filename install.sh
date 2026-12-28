#!/usr/bin/env bash
set -euo pipefail

PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/afterpac"
BIN_DIR="${HOME}/.local/bin"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$BIN_DIR/afterpac"
  rm -rf "$PREFIX"
  echo "Removed afterpac from $PREFIX and $BIN_DIR/afterpac"
  exit 0
fi

SRC_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$PREFIX" "$BIN_DIR"
rm -rf "$PREFIX/afterpac_cli"
cp -R "$SRC_DIR/afterpac_cli" "$PREFIX/afterpac_cli"
cp "$SRC_DIR/afterpac" "$PREFIX/afterpac"
chmod +x "$PREFIX/afterpac"
ln -sf "$PREFIX/afterpac" "$BIN_DIR/afterpac"

echo "Installed afterpac to $BIN_DIR/afterpac"
