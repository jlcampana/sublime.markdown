import os
import sys
import webbrowser
from urllib.parse import unquote, urlsplit

import sublime
import sublime_plugin

# Sublime reloads this file when it changes, but not its submodules: drop
# them so a reload also picks up changes in mdsp/.
for _name in [m for m in sys.modules if m.startswith(__package__ + ".mdsp")]:
    del sys.modules[_name]

try:
    from .mdsp import renderer
    _IMPORT_ERROR = None
except ImportError as e:  # e.g. the "markdown" library is missing
    renderer = None
    _IMPORT_ERROR = e

MD_EXTENSIONS = (".md", ".markdown", ".mdown", ".mkd", ".mkdn")
STATUS_KEY = "markdown_split_preview"
BUTTON_KEY = "markdown_split_preview_button"
SETTINGS_FILE = "MarkdownSplitPreview.sublime-settings"
BUTTON_HTML = """
<body id="markdown-split-preview-button">
<style>a {{ text-decoration: none; font-weight: bold; }}</style>
<a href="toggle">{}</a>
</body>
"""
TWO_COLUMNS = {
    "cols": [0.0, 0.5, 1.0],
    "rows": [0.0, 1.0],
    "cells": [[0, 0, 1, 1], [1, 0, 2, 1]],
}

# window id -> {"sheet": HtmlSheet, "source": view id, "layout": old layout}
_previews = {}
_pending = {}


def is_markdown(view):
    if view is None or view.element() is not None:
        return False
    name = view.file_name() or ""
    if name.lower().endswith(MD_EXTENSIONS):
        return True
    return view.match_selector(0, "text.html.markdown")


def get_preview(window):
    if window is None:
        return None
    state = _previews.get(window.id())
    if state is None:
        return None
    if state["sheet"].window() is None:  # the user closed the preview tab
        _forget(window)
        return None
    return state


def _forget(window):
    state = _previews.pop(window.id(), None)
    for view in window.views():
        view.erase_status(STATUS_KEY)
    if state and window.num_groups() == 2 and not window.sheets_in_group(1):
        window.set_layout(state["layout"])
    refresh_buttons(window)


def refresh_button(view):
    """Clickable "Preview" label at the right edge of the first line."""
    show = sublime.load_settings(SETTINGS_FILE).get("show_button", True)
    if not show or not is_markdown(view) or view.size() == 0:
        view.erase_regions(BUTTON_KEY)
        return
    window = view.window()
    is_open = window is not None and window.id() in _previews
    label = "✕ Cerrar preview" if is_open else "▶ Preview"
    view.add_regions(
        BUTTON_KEY,
        [view.line(0)],
        scope="region.bluish",
        flags=sublime.DRAW_NO_FILL | sublime.DRAW_NO_OUTLINE | sublime.NO_UNDO,
        annotations=[BUTTON_HTML.format(label)],
        annotation_color="#0969da",
        on_navigate=lambda href: view.run_command("markdown_split_preview_toggle"),
    )


def refresh_buttons(window):
    if window is None:
        return
    for view in window.views():
        refresh_button(view)


def _error_html(message):
    return "<body style='padding: 1rem'><p>{}</p></body>".format(message)


def update_preview(window, view):
    state = get_preview(window)
    if state is None or view is None or not is_markdown(view):
        return
    if view.is_loading():
        return  # on_load will call us again

    if state["source"] != view.id():
        old = sublime.View(state["source"])
        old.erase_status(STATUS_KEY)
    state["source"] = view.id()
    view.set_status(STATUS_KEY, "Preview ●")

    name = os.path.basename(view.file_name() or "") or view.name() or "untitled"
    base = os.path.dirname(view.file_name()) if view.file_name() else None
    text = view.substr(sublime.Region(0, view.size()))

    if renderer is None:
        content = _error_html(
            "No se pudo cargar el renderizador de Markdown: {}".format(_IMPORT_ERROR))
    else:
        try:
            content = renderer.render(text, base, name)
        except Exception as e:  # never leave the preview broken
            content = _error_html("Error al renderizar: {}".format(e))

    sheet = state["sheet"]
    sheet.set_name("Preview: " + name)
    sheet.set_contents(content)


def open_preview(window, view):
    layout = window.layout()
    if window.num_groups() < 2:
        window.set_layout(TWO_COLUMNS)
    if view.sheet().group() != 0:
        window.set_view_index(view, 0, len(window.sheets_in_group(0)))
    sheet = window.new_html_sheet("Preview", "", group=1)
    _previews[window.id()] = {"sheet": sheet, "source": view.id(), "layout": layout}
    update_preview(window, view)
    window.focus_view(view)
    refresh_buttons(window)


def close_preview(window):
    state = _previews.get(window.id())
    if state and state["sheet"].window() is not None:
        state["sheet"].close()
    _forget(window)


class MarkdownSplitPreviewToggleCommand(sublime_plugin.TextCommand):
    """Opens/closes the preview. Shown in the editor's context menu."""

    def run(self, edit):
        window = self.view.window()
        if window is None:
            return
        if get_preview(window):
            close_preview(window)
        else:
            open_preview(window, self.view)

    def is_visible(self):
        return is_markdown(self.view)

    def description(self):
        if get_preview(self.view.window()):
            return "Cerrar preview de Markdown"
        return "Preview de Markdown"


class MarkdownSplitPreviewNavigateCommand(sublime_plugin.WindowCommand):
    """Run by the links of the preview (subl: hrefs)."""

    def run(self, href, base=""):
        parts = urlsplit(href)
        if parts.scheme and len(parts.scheme) > 1 and parts.scheme != "file":
            webbrowser.open(href)
            return

        state = get_preview(self.window)
        path = unquote(parts.path)
        anchor = unquote(parts.fragment)

        if not path:  # "#anchor" -> same document
            if state:
                self._go_to_anchor(sublime.View(state["source"]), anchor)
            return

        if not os.path.isabs(path):
            if not base:
                sublime.status_message("Guarda el fichero para seguir enlaces relativos")
                return
            path = os.path.join(base, path)
        path = os.path.normpath(path)

        if os.path.isdir(path):
            for candidate in ("README.md", "readme.md", "index.md"):
                if os.path.isfile(os.path.join(path, candidate)):
                    path = os.path.join(path, candidate)
                    break
            else:
                sublime.status_message("No hay README en " + path)
                return
        if not os.path.exists(path):
            sublime.error_message("El enlace apunta a un fichero que no existe:\n\n" + path)
            return

        view = self.window.open_file(path, group=0)
        self.window.focus_view(view)
        if anchor:
            self._go_to_anchor(view, anchor)

    def _go_to_anchor(self, view, anchor, tries=50):
        if not anchor or not view.is_valid():
            return
        if view.is_loading():
            if tries:
                sublime.set_timeout(lambda: self._go_to_anchor(view, anchor, tries - 1), 100)
            return
        text = view.substr(sublime.Region(0, view.size()))
        line = renderer.find_heading_line(text, anchor) if renderer else None
        if line is None:
            sublime.status_message("No se encontró el ancla #" + anchor)
            return
        pt = view.text_point(line, 0)
        view.sel().clear()
        view.sel().add(sublime.Region(pt))
        view.show_at_center(pt)
        self.window.focus_view(view)


class MarkdownSplitPreviewListener(sublime_plugin.EventListener):
    def on_activated_async(self, view):
        refresh_button(view)
        window = view.window()
        state = get_preview(window)
        if state and is_markdown(view) and view.id() != state["source"]:
            update_preview(window, view)

    def on_load_async(self, view):
        refresh_button(view)
        window = view.window()
        if window is not None and window.active_view() == view:
            state = get_preview(window)
            if state and is_markdown(view):
                update_preview(window, view)

    def on_modified_async(self, view):
        if not view.get_regions(BUTTON_KEY):  # e.g. typed into an empty file
            refresh_button(view)
        window = view.window()
        state = get_preview(window)
        if not state or state["source"] != view.id():
            return
        key = view.id()
        _pending[key] = _pending.get(key, 0) + 1
        count = _pending[key]

        def fire():
            if _pending.get(key) == count:
                _pending.pop(key, None)
                update_preview(window, view)

        sublime.set_timeout_async(fire, 300)

    def on_post_window_command(self, window, command, args):
        # keep the split tidy if the preview tab was closed by hand
        get_preview(window)

    def on_pre_close_window(self, window):
        _previews.pop(window.id(), None)


def plugin_loaded():
    for window in sublime.windows():
        refresh_buttons(window)


def plugin_unloaded():
    for window in sublime.windows():
        if window.id() in _previews:
            close_preview(window)
        for view in window.views():
            view.erase_regions(BUTTON_KEY)
