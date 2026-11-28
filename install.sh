#!/usr/bin/env bash
#
# Instala la extensión MarkdownSplitPreview en Sublime Text.
#
# Instalación remota (descarga el paquete de la última release de GitHub):
#
#   curl -fsSL https://raw.githubusercontent.com/jlcampana/sublime.markdown/main/install.sh | bash
#   curl -fsSL .../install.sh | bash -s -- --uninstall
#
# Desde una copia del repositorio (para desarrollar):
#
#   ./install.sh               enlaza esta carpeta en Packages (se actualiza con git pull)
#   ./install.sh --copy        copia los ficheros en lugar de enlazarlos
#   ./install.sh --release     instala el paquete de la release aunque estés en el repo
#   ./install.sh --uninstall   la desinstala
#   ./install.sh --packages-dir DIR   usa esa carpeta Packages en lugar de detectarla
#
# VERSION=v0.2.0 instala una release concreta en lugar de la última.
#
# Compatible con el bash 3.2 de macOS, Linux y Git Bash en Windows.

set -euo pipefail

PACKAGE_NAME="MarkdownSplitPreview"
REPO="${REPO:-jlcampana/sublime.markdown}"
VERSION="${VERSION:-latest}"

MODE=""
PACKAGES_DIR=""

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[aviso]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
    if [ -f "${BASH_SOURCE[0]:-}" ]; then
        sed -n '3,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    else
        echo "Opciones: --copy | --link | --release | --uninstall | --packages-dir DIR"
    fi
    exit "${1:-0}"
}

while [ $# -gt 0 ]; do
    case "$1" in
        --copy) MODE="copy" ;;
        --link) MODE="link" ;;
        --release) MODE="release" ;;
        --uninstall) MODE="uninstall" ;;
        --packages-dir)
            [ $# -ge 2 ] || die "--packages-dir necesita una carpeta"
            PACKAGES_DIR="$2"
            shift
            ;;
        -h | --help) usage 0 ;;
        *) warn "Opción desconocida: $1"; usage 1 ;;
    esac
    shift
done

# --------------------------------------------------------------------------
# Carpeta Packages de Sublime Text
# --------------------------------------------------------------------------

candidate_dirs() {
    case "$(uname -s)" in
        Darwin)
            echo "$HOME/Library/Application Support/Sublime Text/Packages"
            echo "$HOME/Library/Application Support/Sublime Text 3/Packages"
            ;;
        MINGW* | MSYS* | CYGWIN*)
            if [ -n "${APPDATA:-}" ]; then
                local appdata
                appdata="$(cygpath -u "$APPDATA" 2>/dev/null || echo "$APPDATA")"
                echo "$appdata/Sublime Text/Packages"
                echo "$appdata/Sublime Text 3/Packages"
            fi
            ;;
        *)
            echo "${XDG_CONFIG_HOME:-$HOME/.config}/sublime-text/Packages"
            echo "${XDG_CONFIG_HOME:-$HOME/.config}/sublime-text-3/Packages"
            echo "$HOME/.var/app/com.sublimetext.three/config/sublime-text/Packages"
            echo "$HOME/snap/sublime-text/current/.config/sublime-text/Packages"
            ;;
    esac
}

find_packages_dir() {
    local dir
    while IFS= read -r dir; do
        if [ -d "$dir" ]; then
            echo "$dir"
            return 0
        fi
    done <<EOF
$(candidate_dirs)
EOF
    return 1
}

if [ -z "$PACKAGES_DIR" ]; then
    PACKAGES_DIR="$(find_packages_dir)" || die "No encuentro la carpeta Packages de Sublime Text.
Abre Sublime Text al menos una vez para que la cree, o indícala con --packages-dir.
(En Sublime: Preferences > Browse Packages... te muestra cuál es.)"
fi
[ -d "$PACKAGES_DIR" ] || die "No existe la carpeta: $PACKAGES_DIR"

DATA_DIR="$(cd "$PACKAGES_DIR/.." && pwd)"
TARGET="$PACKAGES_DIR/$PACKAGE_NAME"
INSTALLED_DIR="$DATA_DIR/Installed Packages"
ZIP_TARGET="$INSTALLED_DIR/$PACKAGE_NAME.sublime-package"

# Comprueba que lo que hay en TARGET es nuestra extensión antes de tocarlo.
is_ours() {
    [ -L "$TARGET" ] || [ -f "$TARGET/markdown_split_preview.py" ]
}

remove_target() {
    if [ -L "$TARGET" ]; then
        rm "$TARGET"
    elif [ -e "$TARGET" ]; then
        is_ours || die "$TARGET existe y no parece esta extensión; no lo toco."
        rm -rf "$TARGET"
    fi
}

# --------------------------------------------------------------------------
# Desinstalar
# --------------------------------------------------------------------------

if [ "$MODE" = "uninstall" ]; then
    removed=""
    if [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
        remove_target
        info "Eliminada $TARGET"
        removed=1
    fi
    if [ -f "$ZIP_TARGET" ]; then
        rm "$ZIP_TARGET"
        info "Eliminado $ZIP_TARGET"
        removed=1
    fi
    [ -n "$removed" ] || info "No estaba instalada."
    exit 0
fi

# --------------------------------------------------------------------------
# ¿Repositorio local o release remota?
# --------------------------------------------------------------------------

SRC=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [ -f "$script_dir/markdown_split_preview.py" ] && SRC="$script_dir"
fi

if [ -z "$MODE" ]; then
    if [ -n "$SRC" ]; then MODE="link"; else MODE="release"; fi
fi
if [ "$MODE" != "release" ] && [ -z "$SRC" ]; then
    die "--$MODE solo funciona desde una copia del repositorio."
fi

download() {  # url destino
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$2" "$1"
    else
        die "Hace falta curl o wget."
    fi
}

# --------------------------------------------------------------------------
# Instalar
# --------------------------------------------------------------------------

if [ "$MODE" = "release" ]; then
    if [ "$VERSION" = "latest" ]; then
        url="https://github.com/$REPO/releases/latest/download/$PACKAGE_NAME.sublime-package"
    else
        url="https://github.com/$REPO/releases/download/$VERSION/$PACKAGE_NAME.sublime-package"
    fi
    info "Descargando $url"
    mkdir -p "$INSTALLED_DIR"
    tmp="$(mktemp "${TMPDIR:-/tmp}/$PACKAGE_NAME.XXXXXX")"
    trap 'rm -f "$tmp"' EXIT
    download "$url" "$tmp" || die "No se pudo descargar el paquete."
    # un .sublime-package es un zip: empieza por "PK"
    [ "$(head -c 2 "$tmp")" = "PK" ] || die "Lo descargado no es un paquete válido."
    mv "$tmp" "$ZIP_TARGET"
    trap - EXIT
    info "Instalada en $ZIP_TARGET"
    if [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
        warn "También existe $TARGET (instalación de desarrollo).
       Sublime usará sus ficheros por encima del paquete; bórrala si no la quieres."
    fi
else
    if [ -L "$TARGET" ] && [ "$MODE" = "link" ] &&
        [ "$(cd "$TARGET" 2>/dev/null && pwd -P)" = "$(cd "$SRC" && pwd -P)" ]; then
        info "Ya estaba instalada (enlace a $SRC)"
    else
        if [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
            remove_target
        fi
        if [ "$MODE" = "link" ]; then
            ln -s "$SRC" "$TARGET"
            info "Enlazada: $TARGET -> $SRC"
        else
            mkdir -p "$TARGET"
            (cd "$SRC" && tar cf - --exclude .git --exclude __pycache__ .) | (cd "$TARGET" && tar xf -)
            info "Copiada en $TARGET"
        fi
    fi
fi

# --------------------------------------------------------------------------
# Comprobaciones: Package Control y librerías
# --------------------------------------------------------------------------

has_package_control() {
    [ -f "$DATA_DIR/Installed Packages/Package Control.sublime-package" ] ||
        [ -d "$PACKAGES_DIR/Package Control" ]
}

has_markdown_lib() {
    local d
    for d in "$DATA_DIR"/Lib/python*/markdown; do
        [ -d "$d" ] && return 0
    done
    return 1
}

echo
if ! has_markdown_lib; then
    if has_package_control; then
        warn "Falta la librería 'markdown'. En Sublime abre la paleta de comandos y ejecuta:
         Package Control: Satisfy Libraries
       (o reinicia Sublime y espera a que Package Control la instale)."
    else
        warn "Falta Package Control, que es quien instala las librerías que necesita
       la extensión (markdown, pygments, pymdownx). En Sublime abre la paleta de
       comandos, ejecuta 'Install Package Control', y después
       'Package Control: Satisfy Libraries'."
    fi
else
    info "Librerías de Python encontradas."
fi

info "Listo. Si Sublime estaba abierto, reinícialo."
info "Uso: clic derecho en un fichero .md > 'Preview de Markdown', o el botón '▶ Preview'."
