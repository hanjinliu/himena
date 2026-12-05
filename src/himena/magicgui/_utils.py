from __future__ import annotations

from cmap import Colormap

from himena.utils.misc import lru_cache


def float_to_str(value: int | float) -> str:
    """Format a number for a line edit."""
    if isinstance(value, int) or hasattr(value, "__index__"):
        value_str = str(value)
        if len(value_str) > 5:
            value_str = format(value, ".8g")
        return value_str
    out = format(value, ".8g")
    if "." not in out and "e" not in out:
        return f"{out}.0"
    return out


@lru_cache
def get_colormaps(category: str = "qualitative") -> list[str]:
    """Names of the colormaps of the category in the catalog of cmap."""
    cat = Colormap.catalog()
    return sorted(cat.unique_keys(categories=[category]))
