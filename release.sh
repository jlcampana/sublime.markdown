#!/usr/bin/env bash
#
# Crea una release en GitHub con el paquete MarkdownSplitPreview.sublime-package.
#
#   ./release.sh v0.1.0
#
# El paquete se genera con `git archive` a partir del commit actual (los
# ficheros marcados como export-ignore en .gitattributes no se incluyen).
# Necesita la CLI de GitHub (gh) con sesión iniciada.

set -euo pipefail

PACKAGE_NAME="MarkdownSplitPreview"

die() { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }
info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

[ $# -eq 1 ] || die "Uso: $0 vX.Y.Z"
TAG="$1"
case "$TAG" in v[0-9]*) ;; *) die "La versión debe tener la forma vX.Y.Z" ;; esac

cd "$(dirname "${BASH_SOURCE[0]}")"
command -v gh >/dev/null 2>&1 || die "Hace falta la CLI de GitHub (gh)."
[ -z "$(git status --porcelain)" ] || die "Hay cambios sin commitear."
git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse '@{u}')" ] ||
    die "La rama no está sincronizada con origin; haz push primero."

mkdir -p dist
PKG="dist/$PACKAGE_NAME.sublime-package"
rm -f "$PKG"
git archive --format=zip -o "$PKG" HEAD
info "Paquete creado: $PKG"
unzip -l "$PKG" | tail -n +4 | sed '$d' | sed '$d'

gh release create "$TAG" "$PKG" --target "$(git rev-parse HEAD)" --title "$TAG" --generate-notes
info "Release $TAG publicada."
