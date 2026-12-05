from __future__ import annotations

from typing import TYPE_CHECKING
from cmap import Colormap

from himena.utils.misc import lru_cache
from magicgui.application import use_app

if TYPE_CHECKING:
    from magicgui.type_map import TypeMap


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


def get_magicgui_type_map(backend: str | None = None) -> TypeMap:
    if backend is None:
        mgui_backend = use_app().backend_name
        if mgui_backend == "qt":
            backend = "qt"
        elif mgui_backend == "nicegui":
            backend = "web"
        else:
            raise ValueError(f"Unsupported backend: {mgui_backend}")
    match backend.split(".")[0]:
        case "qt":
            from himena.qt.magicgui import get_type_map
        case "web":
            from himena.web.magicgui import get_type_map
        case _:
            raise ValueError(f"Unsupported backend: {backend}")
    return get_type_map()
