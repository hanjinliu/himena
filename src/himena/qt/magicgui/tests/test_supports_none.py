from pathlib import Path

import pytest
from cmap import Color, Colormap
from magicgui import widgets as mgw
from himena import StandardType, create_model
from himena.magicgui import SelectionEdit
from himena.qt.magicgui import (
    ColorEdit,
    ColormapEdit,
    FileEdit,
    FloatEdit,
    FloatListEdit,
    IntEdit,
    IntListEdit,
    ModelDrop,
    ModelListDrop,
    NumericDTypeEdit,
    SubWindowDrop,
    SubWindowListDrop,
    ToggleSwitch,
    get_type_map,
)
from himena.types import WidgetDataModel
from himena.widgets import MainWindow, SubWindow


@pytest.mark.parametrize(
    "cls, value",
    [
        (IntEdit, 3),
        (FloatEdit, 1.5),
        (FileEdit, Path(__file__)),
        (SelectionEdit, ((1, 2), (3, 4))),
        (ModelDrop, create_model("abc", type=StandardType.TEXT)),
    ],
)
def test_reset_to_none(qtbot, cls, value):
    assert cls.supports_none
    widget = cls(value=None, nullable=True)
    qtbot.addWidget(widget.native)
    assert widget.value is None
    widget.value = value
    assert widget.value == value
    widget.value = None
    assert widget.value is None


def test_reset_drop_to_none(himena_ui: MainWindow):
    assert SubWindowDrop.supports_none
    win = himena_ui.add_object("abc", type=StandardType.TEXT)
    win_drop = SubWindowDrop(value=None, nullable=True)
    model_drop = ModelDrop(value=None, nullable=True)
    himena_ui.add_widget(win_drop.native)
    himena_ui.add_widget(model_drop.native)
    assert win_drop.value is None
    win_drop.value = win
    assert win_drop.value is win
    win_drop.value = None
    assert win_drop.value is None

    model_drop.native.set_subwindow(win)
    assert model_drop.value.value == "abc"
    model_drop.native._close_btn.click()
    assert model_drop.value is None


@pytest.mark.parametrize(
    "annotation, cls",
    [
        (int | None, IntEdit),
        (float | None, FloatEdit),
        (Path | None, FileEdit),
        (WidgetDataModel | None, ModelDrop),
        (SubWindow | None, SubWindowDrop),
    ],
)
def test_optional_annotation_is_not_wrapped(qtbot, annotation, cls):
    widget = get_type_map().create_widget(value=None, annotation=annotation)
    qtbot.addWidget(widget.native)
    assert type(widget) is cls
    assert widget.value is None


@pytest.mark.parametrize(
    "cls",
    [
        ColorEdit,
        ColormapEdit,
        FileEdit,
        FloatEdit,
        FloatListEdit,
        IntEdit,
        IntListEdit,
        ModelDrop,
        ModelListDrop,
        NumericDTypeEdit,
        SubWindowDrop,
        SubWindowListDrop,
        ToggleSwitch,
    ],
)
def test_explicit_widget_type(qtbot, cls):
    # `OptionalEdit` of magicgui>=0.11 creates the inner widget in this way
    widget = get_type_map().create_widget(annotation=object, widget_type=cls)
    qtbot.addWidget(widget.native)
    assert type(widget) is cls


@pytest.mark.skipif(
    not hasattr(mgw, "OptionalEdit"), reason="magicgui<0.11 has no OptionalEdit"
)
@pytest.mark.parametrize(
    "annotation, options, cls, value",
    [
        (bool, {}, ToggleSwitch, True),
        (Color, {}, ColorEdit, Color("red")),
        (Colormap, {"defaults": ["gray", "viridis"]}, ColormapEdit, Colormap("viridis")),
        (list[int], {}, IntListEdit, [1, 2]),
        (list[float], {}, FloatListEdit, [1.0, 2.5]),
        (str, {"widget_type": NumericDTypeEdit}, NumericDTypeEdit, "int8"),
        (list[WidgetDataModel], {}, ModelListDrop, None),
        (list[SubWindow], {}, SubWindowListDrop, None),
    ],
)
def test_optional_edit(qtbot, annotation, options, cls, value):
    widget = get_type_map().create_widget(
        value=None, annotation=annotation | None, options=options
    )
    qtbot.addWidget(widget.native)
    assert type(widget) is mgw.OptionalEdit
    assert type(widget.inner) is cls
    assert widget.value is None
    if value is not None:
        widget.value = value
        assert widget.value == value
        widget.value = None
        assert widget.value is None
    else:
        widget.none_checkbox.value = False
        assert widget.value == []
