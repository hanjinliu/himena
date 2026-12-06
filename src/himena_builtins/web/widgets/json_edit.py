"""JSON editor widget for the web backend (based on `ui.json_editor`)."""

from __future__ import annotations

import json
from typing import Any

from nicegui import ui
from nicegui.events import JsonEditorChangeEventArguments

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards.model_meta import TextMeta
from himena.types import WidgetDataModel

_DEFAULT_INDENT = 2


class WebJsonEdit(ui.element):
    """JSON editor of the web backend (tree, text and table modes).

    The content is kept as the original text until it is edited in the tree or table
    mode, so that the formatting of the file is not changed by just opening it. Text
    that is not a valid JSON can also be opened (the editor shows the error and offers
    to repair it).
    """

    __himena_widget_id__ = "builtins:WebJsonEdit"
    __himena_display_name__ = "Built-in JSON Editor"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-json-edit")
        self._indent: int | str | None = _DEFAULT_INDENT
        self._trailing_newline = False
        self._saved_content: dict[str, Any] = {"text": ""}
        self._force_modified = False
        self._model_type = StandardType.JSON
        self._extension_default = ".json"
        self._encoding: str | None = None
        with self:
            self._editor = ui.json_editor(
                {"content": {"text": ""}, "indentation": _DEFAULT_INDENT},
                on_change=self._on_content_change,
            )
        self._editor.classes("himena-json-editor")

    @property
    def content(self) -> dict[str, Any]:
        """The content of the editor ({"text": str} or {"json": object})."""
        return self._editor.properties["content"]

    def text(self) -> str:
        """The content as a JSON text."""
        content = self.content
        if (text := content.get("text")) is not None:
            return text
        out = json.dumps(content.get("json"), indent=self._indent, ensure_ascii=False)
        if self._trailing_newline:
            out += "\n"
        return out

    def set_content(self, content: dict[str, Any]) -> None:
        """Set the content of the editor ({"text": str} or {"json": object})."""
        self._editor.properties["content"] = content
        self._editor.update()

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        value = model.value
        if not isinstance(value, str):
            value = json.dumps(value, indent=_DEFAULT_INDENT, ensure_ascii=False)
        self._indent = _guess_indent(value)
        self._trailing_newline = value.endswith("\n")
        if isinstance(meta := model.metadata, TextMeta):
            self._encoding = meta.encoding
        self._model_type = model.type
        if (ext := model.extension_default) is not None:
            self._extension_default = ext
        indentation = self._indent if self._indent is not None else _DEFAULT_INDENT
        self._editor.properties["indentation"] = indentation
        content = {"text": value}
        self._saved_content = content
        self._force_modified = False
        self.set_content(content)

    @validate_protocol
    def to_model(self) -> WidgetDataModel[str]:
        spaces = self._indent if isinstance(self._indent, int) else _DEFAULT_INDENT
        return WidgetDataModel(
            value=self.text(),
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=TextMeta(language="JSON", spaces=spaces, encoding=self._encoding),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 360

    @validate_protocol
    def is_modified(self) -> bool:
        return self._force_modified or self.content != self._saved_content

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._force_modified = value
        if not value:
            self._saved_content = self.content

    @validate_protocol
    def is_editable(self) -> bool:
        return not self._editor.properties.get("readOnly", False)

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._editor.properties["readOnly"] = not value
        self._editor.update()

    def _on_content_change(self, e: JsonEditorChangeEventArguments) -> None:
        # NOTE: All the properties are sent to the editor when the element is updated,
        # so the content must be kept up to date with the browser.
        self._editor.properties["content"] = e.content


def _guess_indent(text: str) -> int | str | None:
    """Guess the indentation of a JSON text (None if not indented)."""
    lines = text.strip().splitlines()
    if len(lines) < 2:
        return None if text.strip() else _DEFAULT_INDENT
    for line in lines[1:]:
        if line.startswith("\t"):
            return "\t"
        if num := len(line) - len(line.lstrip(" ")):
            return num
    return None
