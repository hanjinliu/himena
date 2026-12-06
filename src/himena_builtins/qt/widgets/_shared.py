from __future__ import annotations
from qtpy import QtWidgets as QtW
import numpy as np

from himena_builtins._image_utils import quick_min_max  # noqa: F401


def labeled(
    text: str,
    widget: QtW.QWidget,
    *more_widgets: QtW.QWidget,
    label_width: int | None = None,
) -> QtW.QWidget:
    new = QtW.QWidget()
    layout = QtW.QHBoxLayout(new)
    layout.setContentsMargins(0, 0, 0, 0)
    label = QtW.QLabel(text)
    layout.addWidget(label)
    layout.addWidget(widget)
    for w in more_widgets:
        layout.addWidget(w)
    if label_width:
        label.setFixedWidth(label_width)
    return new


def spacer_widget() -> QtW.QWidget:
    empty = QtW.QWidget()
    empty.setSizePolicy(
        QtW.QSizePolicy.Policy.Expanding, QtW.QSizePolicy.Policy.Preferred
    )
    return empty


def index_contains(c: int | slice | np.ndarray, idx: int) -> bool:
    if isinstance(c, slice):
        return c.start <= idx < c.stop
    elif isinstance(c, np.ndarray):
        return idx in c
    else:
        return c == idx
