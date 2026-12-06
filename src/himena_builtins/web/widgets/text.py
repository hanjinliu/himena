"""Text editor widget for the web backend."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from encodings import normalize_encoding
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nicegui import ui
from nicegui.events import (
    CodeMirrorSelectionChangeEventArguments,
    ValueChangeEventArguments,
)

from himena.consts import StandardType
from himena.plugins import config_field, validate_protocol
from himena.standards.model_meta import TextMeta
from himena.types import WidgetDataModel
from himena_builtins._text_utils import (
    _POPULAR_LANGUAGES,
    find_language_from_path,
    get_encodings,
)

if TYPE_CHECKING:
    from himena.style import Theme

POINT_SIZES: list[int] = [5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72]  # fmt: skip
TAB_SIZES: list[int] = [1, 2, 3, 4, 5, 6, 7, 8]
PLAIN_TEXT = "Plain Text"
_WRAP_MODES = ["No Wrap", "Word Wrap"]

# pygments language name (lower case) -> CodeMirror language name
_LANGUAGE_ALIASES = {
    "bash": "Shell",
    "sh": "Shell",
    "zsh": "Shell",
    "shell session": "Shell",
    "python 2.x": "Python",
    "python console session": "Python",
    "ipython": "Python",
    "c++": "C++",
    "objective-c": "Objective-C",
    "javascript+jinja": "JavaScript",
    "html+jinja": "HTML",
    "restructuredtext": "reStructuredText",
    "batchfile": None,
}


@dataclass
class TextEditConfigs:
    default_font_size: int = config_field(
        default=10,
        label="Default font size (pt).",
        choices=POINT_SIZES,
    )
    default_tab_size: int = config_field(
        default=4,
        label="Default tab size.",
        choices=TAB_SIZES,
    )


@lru_cache(maxsize=1)
def _codemirror_languages() -> tuple[str, ...]:
    # `supported_languages` is a property that does not depend on the instance
    return tuple(ui.codemirror.supported_languages.fget(None))


def to_codemirror_language(language: str | None) -> str | None:
    """Convert a language name (pygments style) to the CodeMirror language name."""
    if language is None:
        return None
    lower = language.lower()
    if lower == PLAIN_TEXT.lower():
        return None
    for name in _codemirror_languages():
        if name.lower() == lower:
            return name
    return _LANGUAGE_ALIASES.get(lower)


def _language_options() -> list[str]:
    supported = {name.lower(): name for name in _codemirror_languages()}
    out = [PLAIN_TEXT]
    for name in _POPULAR_LANGUAGES:
        if (cm_name := supported.get(name.lower())) and cm_name not in out:
            out.append(cm_name)
    for name in sorted(supported.values(), key=str.lower):
        if name not in out:
            out.append(name)
    return out


class WebTextEdit(ui.element):
    """Default text editor widget of the web backend (based on CodeMirror)."""

    __himena_widget_id__ = "builtins:WebTextEdit"
    __himena_display_name__ = "Built-in Text Editor"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-text-edit")
        self.style(
            "display: flex; flex-direction: column; width: 100%; height: 100%; "
            "min-height: 0; overflow: hidden"
        )
        self._language: str = PLAIN_TEXT
        self._spaces = 4
        self._font_size = 10
        self._code_theme = "basicLight"
        self._saved_value = ""
        self._force_modified = False
        self._selection = (0, 0)
        self._model_type = StandardType.TEXT
        self._extension_default = ".txt"
        self._editor = self._create_editor("")
        self._control = WebTextControl(self)

    def _create_editor(self, value: str) -> ui.codemirror:
        with self:
            editor = ui.codemirror(
                value,
                on_change=self._on_value_change,
                on_selection_change=self._on_selection_change,
                language=to_codemirror_language(self._language),
                theme=self._code_theme,
                indent=" " * self._spaces,
            )
        editor.classes("w-full").style(
            f"flex: 1 1 auto; min-height: 0; font-size: {self._font_size}pt"
        )
        return editor

    def _rebuild_editor(self) -> None:
        """Recreate the editor (some options cannot be changed after mounted)."""
        value = self._editor.value
        enabled = self._editor.enabled
        line_wrapping = self._editor.line_wrapping
        self._editor.delete()
        self._editor = self._create_editor(value)
        self._editor.set_line_wrapping(line_wrapping)
        self._editor.set_enabled(enabled)

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        if not isinstance(value := model.value, str):
            value = str(value)
        lang = None
        spaces = self._spaces
        encoding = None
        if isinstance(meta := model.metadata, TextMeta):
            lang = meta.language
            spaces = meta.spaces
            encoding = meta.encoding
            if meta.selection:
                self._selection = tuple(meta.selection)
        if lang is None and isinstance(src := model.source, Path):
            lang = find_language_from_path(src.name)
        self._editor.value = value
        self._saved_value = value
        self._force_modified = False
        if lang:
            self._set_language(lang)
        self._set_spaces(spaces)
        if encoding:
            self._control.set_encoding(normalize_encoding(encoding).replace("_", "-"))
        self._model_type = model.type
        if (ext := model.extension_default) is not None:
            self._extension_default = ext
        self._control.set_line_number(self._line_number())

    @validate_protocol
    def to_model(self) -> WidgetDataModel[str]:
        return WidgetDataModel(
            value=self._editor.value,
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=TextMeta(
                language=self._language,
                spaces=self._spaces,
                selection=self._selection,
                encoding=self._control.encoding,
                font_family="monospace",
                font_size=self._font_size,
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def update_configs(self, configs: TextEditConfigs):
        self._set_font_size(configs.default_font_size)
        self._set_spaces(configs.default_tab_size)

    @validate_protocol
    def control_widget(self) -> WebTextControl:
        return self._control

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 300

    @validate_protocol
    def is_modified(self) -> bool:
        return self._force_modified or self._editor.value != self._saved_value

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._force_modified = value
        if not value:
            self._saved_value = self._editor.value

    @validate_protocol
    def is_editable(self) -> bool:
        return self._editor.enabled

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._editor.set_enabled(value)

    @validate_protocol
    def theme_changed_callback(self, theme: Theme):
        if theme.is_light_background():
            self._code_theme = "basicLight"
        else:
            self._code_theme = "basicDark"
        self._editor.set_theme(self._code_theme)

    def _set_language(self, language: str) -> None:
        self._language = language
        self._editor.set_language(to_codemirror_language(language))
        if language.lower() == "python":
            self._model_type = StandardType.PYTHON
            self._extension_default = ".py"
        elif self._model_type == StandardType.PYTHON:
            self._model_type = StandardType.TEXT
            self._extension_default = ".txt"
        self._control.set_language(language)

    def _set_spaces(self, spaces: int) -> None:
        spaces = int(spaces)
        self._control.set_spaces(spaces)
        if spaces != self._spaces:
            self._spaces = spaces
            self._rebuild_editor()

    def _set_font_size(self, size: int) -> None:
        self._font_size = size
        self._editor.style(f"font-size: {size}pt")

    def _line_number(self) -> int:
        return self._editor.value[: self._selection[1]].count("\n") + 1

    def _on_value_change(self, e: ValueChangeEventArguments) -> None:
        self._control.set_line_number(self._line_number())

    def _on_selection_change(self, e: CodeMirrorSelectionChangeEventArguments) -> None:
        main = e.main
        self._selection = (main.anchor, main.head)
        self._control.set_line_number(self._line_number())


class WebTextControl(ui.element):
    """Control widget of the text editor (shown in the toolbar)."""

    def __init__(self, text_edit: WebTextEdit):
        super().__init__("div")
        self.classes("himena-control")
        self._text_edit = text_edit
        with self:
            self._line_num = ui.label("Ln: 1").style("min-width: 56px")
            self._encoding = _small_select(
                list(get_encodings()), "utf-8", "Encoding of the document."
            )
            self._wordwrap = _small_select(
                _WRAP_MODES, _WRAP_MODES[0], "Word wrap mode.", self._on_wrap_changed
            )
            self._spaces = _small_select(
                {i: f"Spaces: {i}" for i in TAB_SIZES},
                4,
                "Tab spaces.",
                self._on_spaces_changed,
            )
            self._language = _small_select(
                _language_options(),
                PLAIN_TEXT,
                "Language of the document.",
                self._on_language_changed,
            )

    @property
    def encoding(self) -> str:
        return self._encoding.value

    def set_encoding(self, encoding: str) -> None:
        if encoding not in self._encoding.options:
            self._encoding.set_options([*self._encoding.options, encoding])
        self._encoding.set_value(encoding)

    def set_language(self, language: str) -> None:
        if language not in self._language.options:
            self._language.set_options([*self._language.options, language])
        with self._language.handler_suppressed():
            self._language.set_value(language)

    def set_spaces(self, spaces: int) -> None:
        with self._spaces.handler_suppressed():
            self._spaces.set_value(spaces)

    def set_line_number(self, line: int) -> None:
        self._line_num.text = f"Ln: {line}"

    def _on_wrap_changed(self, e: ValueChangeEventArguments) -> None:
        self._text_edit._editor.set_line_wrapping(e.value == "Word Wrap")

    def _on_spaces_changed(self, e: ValueChangeEventArguments) -> None:
        if e.value is not None:
            self._text_edit._set_spaces(int(e.value))

    def _on_language_changed(self, e: ValueChangeEventArguments) -> None:
        if e.value:
            self._text_edit._set_language(e.value)


class _HandlerSuppressible(ui.select):
    """A select whose change handler can be suppressed temporarily."""

    _suppress = False

    def handler_suppressed(self):
        select = self

        class _Ctx:
            def __enter__(self):
                select._suppress = True

            def __exit__(self, *_):
                select._suppress = False

        return _Ctx()


def _small_select(
    options: list[Any] | dict[Any, str],
    value: Any,
    tooltip: str,
    on_change=None,
) -> _HandlerSuppressible:
    def _on_change(e: ValueChangeEventArguments):
        if on_change is not None and not select._suppress:
            on_change(e)

    select = _HandlerSuppressible(options, value=value, on_change=_on_change)
    select.props("dense borderless options-dense hide-dropdown-icon")
    select.classes("himena-control-select")
    select.tooltip(tooltip)
    return select
