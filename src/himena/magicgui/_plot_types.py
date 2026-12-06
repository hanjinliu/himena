"""Types of the values of the widgets for plot properties (only for type checking)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any, NotRequired, TypedDict

    class FacePropertyDict(TypedDict):
        color: NotRequired[str | dict[str, Any]]
        hatch: NotRequired[str]

    class EdgePropertyDict(TypedDict):
        color: NotRequired[str | dict[str, Any]]
        width: NotRequired[float]
        style: NotRequired[str]

    class AxisPropertyDict(TypedDict):
        lim: NotRequired[tuple[float, float]]
        scale: NotRequired[str]
        label: NotRequired[str]
        ticks: NotRequired[Any]
        grid: NotRequired[bool]
