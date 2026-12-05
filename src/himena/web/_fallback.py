from __future__ import annotations

from nicegui import ui

from himena.plugins import validate_protocol
from himena.types import WidgetDataModel


class WebFallbackWidget(ui.column):
    """A fallback widget for the data of non-registered type."""

    __himena_widget_id__ = "himena.web:WebFallbackWidget"
    __himena_display_name__ = "Fallback Viewer"

    def __init__(self):
        super().__init__(wrap=False)
        self.classes("w-full h-full gap-1 p-2")
        self.style("overflow: auto")
        with self:
            self._label = ui.label().classes("text-xs opacity-70")
            self._code = ui.code(language="text").classes("w-full")
        self._model: WidgetDataModel | None = None

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        self._label.text = (
            f"No widget is registered for the type {model.type!r} in the web backend."
        )
        self._code.content = repr(model.value)
        self._model = model

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        if self._model is None:
            raise ValueError("Model is not set")
        return self._model

    @validate_protocol
    def model_type(self) -> str:
        if self._model is None:
            raise ValueError("Model is not set")
        return self._model.type
