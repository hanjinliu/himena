"""Conversion of SVG documents to the SVG elements embedded in an HTML page.

An SVG element in a page is not isolated from the page, unlike an SVG image file:

- an ID is looked up in the whole page, so that the IDs of two SVG images (or of the
  same image shown twice) would conflict, and
- a style sheet in the SVG applies to the whole page, so that the styles of an image
  (e.g. ".st0" of all the images exported by Illustrator) would apply to the others.

`inline_svg` prefixes the IDs and limits the style sheets to the element that the SVG
is in. It also removes what an SVG image file cannot do (scripts and event handlers),
although the browser sanitizes the HTML anyway.
"""

from __future__ import annotations

from html import escape
import re
from typing import Callable
from xml.etree import ElementTree

from himena_builtins._text_utils import svg_length_to_px, svg_view_box

_SVG_NS = "http://www.w3.org/2000/svg"
_XHTML_NS = "http://www.w3.org/1999/xhtml"
# Namespaces of the elements to be kept (others, such as the metadata of Inkscape, are
# removed) and the prefixes of the attributes that an HTML parser understands.
_ELEMENT_NAMESPACES = ("", _SVG_NS, _XHTML_NS)
_ATTRIBUTE_PREFIXES = {
    "": "",
    "http://www.w3.org/1999/xlink": "xlink:",
    "http://www.w3.org/XML/1998/namespace": "xml:",
}
_URL_REFERENCE = re.compile(r"url\(\s*(['\"]?)#([^'\")\s]+)\1\s*\)")
_ID_SELECTOR = re.compile(r"#([\w-]+)")
# at-rules that cannot be nested in a style rule
_TOP_LEVEL_AT_RULES = ("@font-face", "@keyframes", "@-webkit-keyframes", "@property")
_REMOVED_AT_RULES = ("@import", "@charset", "@namespace")


def inline_svg(content: str, id_prefix: str, scope: str) -> str:
    """Convert an SVG document to an SVG element to be embedded in an HTML page.

    Parameters
    ----------
    content : str
        The SVG document.
    id_prefix : str
        The prefix added to all the IDs (and the references to them).
    scope : str
        The CSS selector of the element that the SVG is embedded in. The style sheets
        of the SVG apply only to the elements in it.

    Raises
    ------
    ValueError
        If the content is not an SVG document.
    """
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as e:
        raise ValueError(f"Invalid SVG: {e}") from None
    ns, name = _split_name(root.tag)
    if name != "svg" or ns not in ("", _SVG_NS):
        raise ValueError(f"Not an SVG document (the root element is {name!r}).")
    ids = {id_: f"{id_prefix}{id_}" for el in root.iter() if (id_ := el.get("id"))}
    _add_view_box(root)
    out: list[str] = []
    _Serializer(ids, scope).write(root, out)
    return "".join(out)


def scope_css(css: str, scope: str) -> str:
    """Make the style sheet apply only to the elements in `scope`.

    The rules are nested in the rule of `scope`, except for the at-rules that cannot be
    nested. The at-rules that load or declare something for the whole page (such as
    "@import") are removed.
    """
    nested: list[str] = []
    top_level: list[str] = []
    for chunk in _split_top_level(css):
        head = chunk.lstrip().lower()
        if head.startswith(_REMOVED_AT_RULES):
            continue
        if head.startswith(_TOP_LEVEL_AT_RULES):
            top_level.append(chunk)
        elif head:
            nested.append(chunk)
    out = "".join(top_level)
    if nested:
        out += f"{scope} {{{''.join(nested)}\n}}"
    return out


class _Serializer:
    def __init__(self, ids: dict[str, str], scope: str):
        self._ids = ids
        self._scope = scope

    def write(self, el: ElementTree.Element, out: list[str]) -> None:
        ns, name = _split_name(el.tag)
        if ns in _ELEMENT_NAMESPACES and name.lower() != "script":
            attrs = []
            for key, value in el.attrib.items():
                if (attr := self._attribute(key, value)) is not None:
                    attrs.append(' %s="%s"' % attr)
            out.append(f"<{name}{''.join(attrs)}>")
            text = el.text or ""
            if name == "style":
                if ns == _XHTML_NS:
                    text = ""  # raw text in HTML, which cannot be escaped
                else:
                    text = scope_css(self._replace_id_selectors(text), self._scope)
            out.append(escape(text, quote=False))
            for child in el:
                self.write(child, out)
            # always closed, as the elements of HTML cannot be self-closing
            out.append(f"</{name}>")
        if el.tail:
            out.append(escape(el.tail, quote=False))

    def _attribute(self, key: str, value: str) -> tuple[str, str] | None:
        ns, name = _split_name(key)
        if (prefix := _ATTRIBUTE_PREFIXES.get(ns)) is None:
            return None
        if name.lower().startswith("on"):
            return None  # event handlers
        if name == "id":
            value = self._ids.get(value, value)
        elif name == "href":
            stripped = value.strip()
            if re.match(r"(?i)[\s\x00-\x1f]*javascript:", stripped):
                return None
            if stripped.startswith("#") and stripped[1:] in self._ids:
                value = "#" + self._ids[stripped[1:]]
        if "url(" in value:
            value = _URL_REFERENCE.sub(self._replace_url_reference, value)
        return prefix + name, escape(value)

    def _replace_url_reference(self, m: re.Match[str]) -> str:
        return f"url(#{self._ids.get(m.group(2), m.group(2))})"

    def _replace_id_selectors(self, css: str) -> str:
        # NOTE: this also replaces the references in "url(#id)"
        return _sub_known(_ID_SELECTOR, css, lambda id_: self._ids.get(id_))


def _sub_known(
    pattern: re.Pattern[str], text: str, mapping: Callable[[str], str | None]
) -> str:
    def _repl(m: re.Match[str]) -> str:
        if (new := mapping(m.group(1))) is None:
            return m.group(0)
        return m.group(0).replace(m.group(1), new, 1)

    return pattern.sub(_repl, text)


def _split_name(name: str) -> tuple[str, str]:
    """Split "{namespace}name" of ElementTree into (namespace, name)."""
    if name.startswith("{"):
        ns, _, local = name[1:].partition("}")
        return ns, local
    return "", name


def _add_view_box(root: ElementTree.Element) -> None:
    """Add the view box to the root, so that the image is scaled to the element."""
    if svg_view_box(root.get("viewBox")) is not None:
        return
    width = svg_length_to_px(root.get("width"))
    height = svg_length_to_px(root.get("height"))
    if width and height and width > 0 and height > 0:
        root.set("viewBox", f"0 0 {width:g} {height:g}")


def _split_top_level(css: str) -> list[str]:
    """Split a style sheet into the top-level rules (comments are removed)."""
    chunks: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    i, n = 0, len(css)
    while i < n:
        c = css[i]
        if quote is not None:
            buf.append(c)
            if c == "\\" and i + 1 < n:
                buf.append(css[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif css.startswith("/*", i):
            end = css.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        else:
            buf.append(c)
            if c in "\"'":
                quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth = max(depth - 1, 0)
                if depth == 0:
                    chunks.append("".join(buf))
                    buf.clear()
            elif c == ";" and depth == 0:
                chunks.append("".join(buf))
                buf.clear()
        i += 1
    if "".join(buf).strip():
        chunks.append("".join(buf))
    return chunks
