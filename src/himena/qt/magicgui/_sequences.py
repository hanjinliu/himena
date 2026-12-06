from __future__ import annotations

from typing import TYPE_CHECKING

from himena.magicgui._sequences import BaseTupleEdit

if TYPE_CHECKING:
    from magicgui.type_map import TypeMap


class TupleEdit(BaseTupleEdit):
    """A tuple edit whose child widgets are created by the Qt type map of himena."""

    @classmethod
    def _get_type_map(cls) -> TypeMap:
        from himena.qt.magicgui._register import get_type_map

        return get_type_map()
