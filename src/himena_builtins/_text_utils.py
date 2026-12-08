"""Qt-independent utilities shared by the text editors of all the backends."""

from __future__ import annotations

from encodings import aliases
import re

from himena.utils.collections import OrderedSet
from himena.utils.misc import lru_cache

_POPULAR_LANGUAGES = [
    "Plain Text", "Python", "C++", "C", "Java", "JavaScript", "HTML", "CSS", "SQL",
    "Rust", "Go", "TypeScript", "Shell", "Ruby", "PHP", "Swift", "Kotlin", "Dart", "R",
    "Scala", "Perl", "Lua", "Haskell", "Julia", "MATLAB", "Markdown", "YAML", "JSON",
    "XML", "TOML", "PowerShell", "Batch", "C#", "Objective-C",
]  # fmt: skip
_POPULAR_ENCODINGS = [
    "utf-8", "utf-16", "ascii", "latin-1", "shift-jis", "gbk", "euc-kr",
]  # fmt: skip


@lru_cache(maxsize=1)
def get_languages() -> OrderedSet[str]:
    """Get all languages supported by pygments."""
    from pygments.lexers import get_all_lexers

    langs: OrderedSet[str] = OrderedSet()
    for lang in _POPULAR_LANGUAGES:
        langs.add(lang)
    for lang, _aliases, _extensions, _ in get_all_lexers(plugins=True):
        langs.add(lang)
    return langs


@lru_cache(maxsize=1)
def get_encodings() -> OrderedSet[str]:
    """Get popular encodings."""
    encs: OrderedSet[str] = OrderedSet()
    for enc in _POPULAR_ENCODINGS:
        encs.add(enc)
    for enc in aliases.aliases.values():
        encs.add(enc.replace("_", "-"))
    return encs


def find_language_from_path(path: str) -> str | None:
    """Detect language from file path."""
    from pygments.lexers import get_lexer_for_filename
    from pygments.util import ClassNotFound

    # pygment lexer for svg is not available
    if path.endswith(".svg"):
        return "XML"

    try:
        lexer = get_lexer_for_filename(path)
        return lexer.name
    except ClassNotFound:
        return None


# pixels per unit of the absolute lengths of CSS (96 DPI)
_PX_PER_UNIT = {
    "": 1.0,
    "px": 1.0,
    "pt": 96 / 72,
    "pc": 16.0,
    "mm": 96 / 25.4,
    "cm": 96 / 2.54,
    "in": 96.0,
    "q": 96 / 101.6,
}
_LENGTH_PATTERN = re.compile(
    r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)\s*"
)


def svg_length_to_px(length: str | None) -> float | None:
    """Convert an SVG length such as "100", "10cm" or "72pt" to pixels.

    None is returned for relative lengths (such as "100%" or "2em") and invalid ones.
    """
    if length is None or (m := _LENGTH_PATTERN.fullmatch(length)) is None:
        return None
    if (factor := _PX_PER_UNIT.get(m.group(2).lower())) is None:
        return None
    return float(m.group(1)) * factor


def svg_view_box(view_box: str | None) -> tuple[float, float, float, float] | None:
    """Parse the "viewBox" attribute of SVG into (x, y, width, height)."""
    if view_box is None:
        return None
    parts = view_box.replace(",", " ").split()
    if len(parts) != 4:
        return None
    try:
        x, y, width, height = (float(p) for p in parts)
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return x, y, width, height


def svg_size_hint(
    content: str,
    min_size: int = 280,
    max_size: int = 720,
) -> tuple[int, int]:
    """Size of a viewer to show the SVG image, keeping its aspect ratio if possible."""
    from xml.etree import ElementTree

    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        return min_size, min_size
    width = svg_length_to_px(root.get("width"))
    height = svg_length_to_px(root.get("height"))
    if not (width and height and width > 0 and height > 0):
        if (view_box := svg_view_box(root.get("viewBox"))) is None:
            return min_size, min_size
        width, height = view_box[2:]
    if width < min_size or height < min_size:
        factor = max(min_size / width, min_size / height)
        width, height = width * factor, height * factor
    if width > max_size or height > max_size:
        factor = min(max_size / width, max_size / height)
        width, height = width * factor, height * factor
    return round(width), round(height)
