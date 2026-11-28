# sublime.markdown

Previsualización de Markdown estilo GitHub para Sublime Text 4, en un panel a la derecha del editor.

- Clic derecho en un fichero `.md` → **Preview de Markdown**, o el botón **▶ Preview** de la primera línea.
- La preview sigue al fichero Markdown activo y se actualiza mientras escribes.
- Los enlaces de la preview abren el fichero enlazado en el panel izquierdo (y saltan al `#ancla` si la hay).

## Instalación

```bash
curl -fsSL https://raw.githubusercontent.com/jlcampana/sublime.markdown/main/install.sh | bash
```

Descarga el paquete de la última release y lo deja en `Installed Packages`. Funciona en macOS, Linux y Git Bash en Windows.
Necesita [Package Control](https://packagecontrol.io/installation) para instalar las librerías (`markdown`, `pygments`, `pymdownx`); el script avisa si falta.

Desinstalar:

```bash
curl -fsSL https://raw.githubusercontent.com/jlcampana/sublime.markdown/main/install.sh | bash -s -- --uninstall
```

### Para desarrollar

```bash
git clone git@github.com:jlcampana/sublime.markdown.git
cd sublime.markdown
./install.sh          # enlaza la carpeta en Packages: los cambios se ven al momento
```

`./install.sh --help` muestra el resto de opciones.

## Publicar una versión

```bash
./release.sh v0.2.0   # genera dist/MarkdownSplitPreview.sublime-package y crea la release con gh
```
