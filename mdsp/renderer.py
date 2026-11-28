"""Markdown -> minihtml renderer with a GitHub-like look.

Sublime's minihtml only supports a subset of HTML/CSS (no tables, no
blockquote, no reliable <pre>), so the HTML produced by python-markdown is
rewritten into constructs minihtml can display.
"""

import html
import json
import os
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import unquote

import markdown

try:
    from pygments.lexers import get_lexer_by_name
    from pygments.styles import get_style_by_name
    from pygments.util import ClassNotFound
    _STYLE = get_style_by_name("default")
except ImportError:  # pragma: no cover - pygments is optional
    get_lexer_by_name = None
    _STYLE = None

NAVIGATE_COMMAND = "markdown_split_preview_navigate"

CSS = """
html {
    --background: #ffffff;
    background-color: #ffffff;
    margin: 0;
    padding: 0;
}
body {
    background-color: #ffffff;
    margin: 0;
    font-family: system;
    font-size: 1rem;
    line-height: 1.5;
    color: #1f2328;
    padding: 1rem 1.5rem;
}
h1, h2, h3, h4, h5, h6 { color: #1f2328; font-weight: bold; margin: 1.2rem 0 0.8rem 0; }
h1 { font-size: 2rem; }
h2 { font-size: 1.5rem; }
h3 { font-size: 1.25rem; }
h4 { font-size: 1rem; }
h5 { font-size: 0.875rem; }
h6 { font-size: 0.85rem; color: #59636e; }
.rule { background-color: #d1d9e0; height: 1px; margin: 0 0 1rem 0; }
p { margin: 0 0 1rem 0; }
a { color: #0969da; text-decoration: none; }
ul, ol { margin: 0 0 1rem 0; padding-left: 2rem; }
li { margin: 0.25rem 0; }
li p { margin: 0; }
li.task { list-style-type: none; }
.check { font-family: monospace; color: #59636e; }
code {
    font-family: monospace;
    font-size: 0.9rem;
    background-color: #eff1f3;
    border-radius: 4px;
    padding: 0.1rem 0.3rem;
}
.code {
    font-family: monospace;
    font-size: 0.9rem;
    background-color: #f6f8fa;
    border-radius: 6px;
    padding: 1rem;
    margin: 0 0 1rem 0;
    line-height: 1.45;
}
.tbl { margin: 0; padding: 0; }
.spacer { font-size: 0.9rem; }
{table_css}.cell { padding: 0; background-color: #eff1f3; }
.blockquote {
    color: #59636e;
    border-left: 4px solid #d1d9e0;
    padding: 0 1rem;
    margin: 0 0 1rem 0;
}
.hr { background-color: #d1d9e0; height: 4px; margin: 1.5rem 0; }
.del { color: #59636e; text-decoration: line-through; }
.missing { color: #d1242f; }
img { margin: 0 0 0.5rem 0; }
"""

CELL_PAD = 0.7  # rem above and below the text of a table cell


def _table_css():
    # Tested in an HtmlSheet: only the full `border` shorthand is drawn
    # reliably (per-side borders and margins are not). The vertical padding
    # of an inline-block is drawn below the line but not added to the row
    # height, so each row reserves that space itself with padding-bottom;
    # the 1px overlap makes the borders of adjacent rows coincide.
    css = (
        "display: inline-block; font-family: monospace; font-size: 0.9rem; "
        "padding-top: {p}rem; padding-bottom: {p}rem; "
        "padding-left: 0.9rem; padding-right: 0.9rem; "
        "border: 1px solid #d1d9e0; background-color: #ffffff; "
    ).format(p=CELL_PAD)
    return (
        ".tr {{ white-space: nowrap; padding-bottom: {pad}rem; }}\n"
        ".td {{ {css} }}\n.th {{ {css} font-weight: bold; }}\n"
    ).format(pad=2 * CELL_PAD, css=css)


CSS = CSS.replace("{table_css}", _table_css())

_INLINE_TAGS = {
    "a", "b", "strong", "i", "em", "u", "span", "big", "small", "tt", "code",
    "var", "br", "img", "sup", "sub", "kbd", "mark", "abbr",
}
_KNOWN_BLOCK_TAGS = {
    "p", "div", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
}
_VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "wbr"}
_EXTERNAL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def github_slug(text, separator="-"):
    """Anchor ids the way GitHub builds them."""
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", separator)


def navigate_href(href, base_dir):
    args = {"href": href, "base": base_dir or ""}
    return "subl:{} {}".format(NAVIGATE_COMMAND, json.dumps(args))


def mono(text):
    """Escape text so minihtml keeps spaces and line breaks."""
    text = html.escape(text.expandtabs(4), quote=False)
    return text.replace(" ", "&nbsp;").replace("\n", "<br>")


def _token_css(ttype):
    if _STYLE is None:
        return ""
    st = _STYLE.style_for_token(ttype)
    parts = []
    if st.get("color"):
        parts.append("color: #{}".format(st["color"]))
    if st.get("bold"):
        parts.append("font-weight: bold")
    if st.get("italic"):
        parts.append("font-style: italic")
    return "; ".join(parts)


def highlight(code, lang):
    code = code.rstrip("\n")
    lexer = None
    if lang and get_lexer_by_name is not None:
        try:
            lexer = get_lexer_by_name(lang, stripnl=False, ensurenl=False)
        except ClassNotFound:
            lexer = None
    if lexer is None:
        return mono(code)
    out = []
    for ttype, value in lexer.get_tokens(code):
        if not value:
            continue
        css = _token_css(ttype)
        if css:
            out.append('<span style="{}">{}</span>'.format(css, mono(value)))
        else:
            out.append(mono(value))
    return "".join(out).rstrip()


# --------------------------------------------------------------------------
# Pre-processing: GitHub accepts 2-space nested lists, python-markdown wants 4
# --------------------------------------------------------------------------

_LIST_ITEM_RE = re.compile(r"^([ \t]*)([-*+]|\d{1,9}[.)])([ \t]+|$)")
_FENCE_RE = re.compile(r"^[ \t]*(```|~~~)")


def normalize_list_indent(text):
    lines = text.split("\n")
    out = []
    stack = []  # original indents of the open list levels
    delta = 0  # how much the current item's indentation was shifted
    in_fence = None
    for line in lines:
        expanded = line.expandtabs(4)
        stripped = expanded.lstrip(" ")
        indent = len(expanded) - len(stripped)

        fence = _FENCE_RE.match(expanded)
        if in_fence is not None:
            if fence and fence.group(1) == in_fence:
                in_fence = None
            out.append(_shift(expanded, delta) if stack else line)
            continue
        if fence:
            in_fence = fence.group(1)
            out.append(_shift(expanded, delta) if stack else line)
            continue

        if not stripped:
            out.append(line)
            continue

        m = _LIST_ITEM_RE.match(expanded)
        if m:
            while stack and stack[-1] > indent:
                stack.pop()
            if not stack or stack[-1] < indent:
                stack.append(indent)
            new_indent = 4 * (len(stack) - 1)
            delta = new_indent - indent
            out.append(" " * new_indent + stripped)
            continue

        if indent == 0:
            stack = []
            delta = 0
            out.append(line)
        else:
            out.append(_shift(expanded, delta) if stack else line)
    return "\n".join(out)


def _shift(line, delta):
    if delta > 0:
        return " " * delta + line
    if delta < 0:
        n = min(-delta, len(line) - len(line.lstrip(" ")))
        return line[n:]
    return line


_TASK_RE = re.compile(r"<li>(\s*<p>)?\s*\[([ xX])\]\s+")


def _task_items(html_text):
    def repl(m):
        box = "☑" if m.group(2) in "xX" else "☐"
        return '<li class="task">{}<span class="check">{}</span> '.format(
            m.group(1) or "", box)
    return _TASK_RE.sub(repl, html_text)


# --------------------------------------------------------------------------
# HTML rewriter
# --------------------------------------------------------------------------

class _Table:
    """Collects a <table> and renders it with inline-block cells.

    minihtml has no <table> nor `width`, so every column is padded to the
    same number of characters and cells use a monospace font to line up.
    Each cell keeps its inline markup (links, bold, code...).
    """

    _INLINE = {"b": "b", "strong": "b", "i": "i", "em": "i", "code": "code"}

    def __init__(self):
        self.rows = []  # list of (is_header, [cells]); a cell is a token list
        self.aligns = []
        self.cell = None
        self.cell_align = None

    def start_row(self):
        self.rows.append((False, []))

    def start_cell(self, header, align):
        if not self.rows:
            self.start_row()
        if header and not self.rows[-1][1]:
            self.rows[-1] = (True, self.rows[-1][1])
        self.cell = []
        self.cell_align = align

    def text(self, data):
        if self.cell is not None:
            self.cell.append(("text", data))

    def markup(self, html_text):
        if self.cell is not None:
            self.cell.append(("tag", html_text))

    def end_cell(self):
        if self.cell is None:
            return
        tokens = []
        for kind, value in self.cell:
            if kind == "text":
                value = re.sub(r"\s+", " ", value)
            tokens.append([kind, value])
        texts = [t for t in tokens if t[0] == "text"]
        if texts:
            texts[0][1] = texts[0][1].lstrip()
            texts[-1][1] = texts[-1][1].rstrip()
        cells = self.rows[-1][1]
        cells.append(tokens)
        idx = len(cells) - 1
        while len(self.aligns) <= idx:
            self.aligns.append(None)
        if self.cell_align and not self.aligns[idx]:
            self.aligns[idx] = self.cell_align
        self.cell = None

    @staticmethod
    def _length(tokens):
        return sum(len(v) for k, v in tokens if k == "text")

    @staticmethod
    def _html(tokens):
        out = []
        for kind, value in tokens:
            if kind == "text":
                out.append(html.escape(value, quote=False).replace(" ", "&nbsp;"))
            else:
                out.append(value)
        return "".join(out)

    def render(self):
        rows = [r for r in self.rows if r[1]]
        if not rows:
            return ""
        ncols = max(len(c) for _, c in rows)
        widths = [0] * ncols
        for _, cells in rows:
            for i, c in enumerate(cells):
                widths[i] = max(widths[i], self._length(c))
        widths = [max(w, 1) for w in widths]  # empty columns keep a height

        # minihtml ignores the margins/padding around the table, so the space
        # before and after it is an empty line of text
        spacer = '<div class="spacer">&nbsp;</div>'
        out = [spacer, '<div class="tbl">']
        for r, (header, cells) in enumerate(rows):
            kind = "th" if header else "td"
            out.append('<div class="tr">')
            for i in range(ncols):
                tokens = cells[i] if i < len(cells) else []
                pad = widths[i] - self._length(tokens)
                align = self.aligns[i] if i < len(self.aligns) else None
                if align == "right":
                    left, right = pad, 0
                elif align == "center":
                    left, right = pad // 2, pad - pad // 2
                else:
                    left, right = 0, pad
                content = "&nbsp;" * left + self._html(tokens) + "&nbsp;" * right
                out.append('<div class="{}">{}</div>'.format(kind, content))
            out.append("</div>")
        out.append("</div>")
        out.append(spacer)
        return "".join(out)


def _cell_align(attrs):
    align = attrs.get("align")
    if align:
        return align
    m = re.search(r"text-align:\s*(\w+)", attrs.get("style", "") or "")
    return m.group(1) if m else None


class _Rewriter(HTMLParser):
    def __init__(self, base_dir):
        super().__init__(convert_charrefs=True)
        self.base_dir = base_dir
        self.out = []
        self.table = None
        self.table_depth = 0
        self.pre = None  # {"lang": str|None, "text": [..]}
        self.blockquote_depth = 0

    # -- output helpers ----------------------------------------------------
    def emit(self, s):
        self.out.append(s)

    def link(self, href):
        if not href or href.startswith("subl:"):
            return href
        return navigate_href(href, self.base_dir)

    def image(self, attrs):
        src = attrs.get("src", "") or ""
        alt = attrs.get("alt", "") or "imagen"
        size = ""
        for key in ("width", "height"):
            val = (attrs.get(key) or "").strip()
            if val.isdigit():
                size += ' {}="{}"'.format(key, val)
        if src.startswith("data:"):
            return '<img src="{}"{}>'.format(html.escape(src), size)
        if _EXTERNAL_RE.match(src) and not src.startswith("file:"):
            return '<a href="{}">[imagen: {}]</a>'.format(
                html.escape(self.link(src)), html.escape(alt))
        path = unquote(src[7:] if src.startswith("file://") else src)
        path = path.split("#")[0].split("?")[0]
        if self.base_dir and not os.path.isabs(path):
            path = os.path.normpath(os.path.join(self.base_dir, path))
        if not os.path.isfile(path):
            return '<span class="missing">[imagen no encontrada: {}]</span>'.format(
                html.escape(src))
        return '<img src="file://{}"{}>'.format(html.escape(path), size)

    # -- parser callbacks --------------------------------------------------
    def handle_starttag(self, tag, attrs_list):
        attrs = dict(attrs_list)

        if self.table is not None:
            if tag == "table":
                self.table_depth += 1
            elif tag == "tr":
                self.table.start_row()
            elif tag in ("td", "th"):
                self.table.start_cell(tag == "th", _cell_align(attrs))
            elif tag == "br":
                self.table.text(" ")
            elif tag == "img":
                self.table.text(attrs.get("alt") or "imagen")
            elif tag == "a" and attrs.get("href"):
                self.table.markup('<a href="{}">'.format(
                    html.escape(self.link(attrs["href"]))))
            elif tag in _Table._INLINE:
                t = _Table._INLINE[tag]
                self.table.markup('<code class="cell">' if t == "code" else "<{}>".format(t))
            return

        if self.pre is not None:
            if tag == "code":
                for cls in (attrs.get("class") or "").split():
                    if cls.startswith("language-"):
                        self.pre["lang"] = cls[9:]
            elif tag == "br":
                self.pre["text"].append("\n")
            return

        if tag == "table":
            self.table = _Table()
            self.table_depth = 1
        elif tag == "pre":
            self.pre = {"lang": None, "text": []}
            for cls in (attrs.get("class") or "").split():
                if cls.startswith("language-"):
                    self.pre["lang"] = cls[9:]
        elif tag == "a":
            href = attrs.get("href")
            if href:
                self.emit('<a href="{}">'.format(html.escape(self.link(href))))
            else:
                self.emit("<a>")
        elif tag == "img":
            self.emit(self.image(attrs))
        elif tag == "blockquote":
            self.emit('<div class="blockquote">')
        elif tag == "hr":
            self.emit('<div class="hr"></div>')
        elif tag in ("del", "s", "strike"):
            self.emit('<span class="del">')
        elif tag == "input":
            if (attrs.get("type") or "").lower() == "checkbox":
                box = "☑" if "checked" in attrs else "☐"
                self.emit('<span class="check">{}</span> '.format(box))
        elif tag == "br":
            self.emit("<br>")
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.emit("<{}>".format(tag))
        elif tag == "li":
            cls = attrs.get("class")
            self.emit('<li class="{}">'.format(html.escape(cls)) if cls else "<li>")
        elif tag in ("kbd",):
            self.emit("<code>")
        elif tag in ("mark", "sup", "sub", "abbr", "ins"):
            self.emit("<span>")
        elif tag in _INLINE_TAGS or tag in _KNOWN_BLOCK_TAGS:
            cls = attrs.get("class")
            if cls and tag in ("span", "div", "p"):
                self.emit('<{} class="{}">'.format(tag, html.escape(cls)))
            else:
                self.emit("<{}>".format(tag))
        elif tag in ("script", "style", "head", "title"):
            self.emit("<!--skip-->")
        elif tag in ("summary", "dt"):
            self.emit("<div><b>")
        else:
            # details, section, figure, center, dd, dl, ...
            self.emit("<div>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in _VOID_TAGS:
            return

        if self.table is not None:
            if tag in ("td", "th"):
                self.table.end_cell()
            elif tag == "a":
                self.table.markup("</a>")
            elif tag in _Table._INLINE:
                self.table.markup("</{}>".format(_Table._INLINE[tag]))
            elif tag == "table":
                self.table_depth -= 1
                if self.table_depth == 0:
                    self.emit(self.table.render())
                    self.table = None
            return

        if self.pre is not None:
            if tag == "pre":
                text = "".join(self.pre["text"])
                self.emit('<div class="code">{}</div>'.format(
                    highlight(text, self.pre["lang"])))
                self.pre = None
            return

        if tag in ("blockquote",):
            self.emit("</div>")
        elif tag in ("del", "s", "strike", "mark", "sup", "sub", "abbr", "ins"):
            self.emit("</span>")
        elif tag == "kbd":
            self.emit("</code>")
        elif tag in _INLINE_TAGS or tag in _KNOWN_BLOCK_TAGS:
            self.emit("</{}>".format(tag))
            if tag in ("h1", "h2"):
                self.emit('<div class="rule"></div>')
        elif tag in ("script", "style", "head", "title"):
            self.emit("<!--/skip-->")
        elif tag in ("summary", "dt"):
            self.emit("</b></div>")
        else:
            self.emit("</div>")

    def handle_data(self, data):
        if self.table is not None:
            self.table.text(data)
            return
        if self.pre is not None:
            self.pre["text"].append(data)
            return
        self.emit(html.escape(data, quote=False))

    def handle_comment(self, data):
        pass

    def result(self):
        text = "".join(self.out)
        return re.sub(r"<!--skip-->.*?<!--/skip-->", "", text, flags=re.S)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def _make_markdown():
    extensions = ["tables", "sane_lists", "footnotes", "toc"]
    configs = {"toc": {"slugify": github_slug}}
    try:
        import pymdownx  # noqa: F401
        extensions += [
            "pymdownx.highlight",
            "pymdownx.superfences",
            "pymdownx.magiclink",
            "pymdownx.tilde",
            "pymdownx.betterem",
        ]
        configs["pymdownx.highlight"] = {"use_pygments": False}
        configs["pymdownx.tilde"] = {"subscript": False}
        configs["pymdownx.magiclink"] = {"hide_protocol": False}
    except ImportError:
        extensions.append("fenced_code")
    return markdown.Markdown(extensions=extensions, extension_configs=configs)


def render(text, base_dir=None, title=""):
    md = _make_markdown()
    body = md.convert(normalize_list_indent(text))
    body = _task_items(body)
    rewriter = _Rewriter(base_dir)
    rewriter.feed(body)
    rewriter.close()
    return (
        "<html><head><style>{css}</style></head>"
        "<body>{body}</body></html>"
    ).format(css=CSS, body=rewriter.result())


def _fold(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def find_heading_line(text, anchor):
    """Return the 0-based line of the heading whose GitHub slug is `anchor`."""
    anchor = _fold(unquote(anchor).lower())
    seen = {}
    in_fence = None
    lines = text.split("\n")
    for i, line in enumerate(lines):
        fence = _FENCE_RE.match(line)
        if in_fence:
            if fence and fence.group(1) == in_fence:
                in_fence = None
            continue
        if fence:
            in_fence = fence.group(1)
            continue
        title = None
        m = re.match(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            title = m.group(1)
        elif (i + 1 < len(lines) and line.strip()
              and re.match(r"^ {0,3}(=+|-+)\s*$", lines[i + 1])):
            title = line.strip()
        if title is None:
            continue
        slug = github_slug(re.sub(r"[*_`]|\[([^\]]*)\]\([^)]*\)", r"\1", title))
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        if n:
            slug = "{}-{}".format(slug, n)
        if _fold(slug) == anchor:
            return i
    return None
