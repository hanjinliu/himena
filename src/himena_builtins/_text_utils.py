"""Qt-independent utilities shared by the text editors of all the backends."""

from __future__ import annotations

from encodings import aliases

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
