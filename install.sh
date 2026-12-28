#!/usr/bin/env bash
set -euo pipefail

PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/afterpac"
BIN_DIR="${HOME}/.local/bin"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  printf 'Usage: ./install.sh [--uninstall]\n\n'
  printf 'Install afterpac in %s and link it in %s.\n' "$PREFIX" "$BIN_DIR"
  printf 'Use --uninstall to remove that installation.\n\n'
  printf ':: Siddid Pandey  ·  github.com/qvost/afterpac\n'
  exit 0
fi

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
if [[ -t 1 && -z "${NO_COLOR+x}" && "${TERM:-}" != dumb ]]; then
  printf '\033[1;36m::\033[0m Run \033[1mafterpac -i\033[0m to review your last upgrade.\n'
fi
