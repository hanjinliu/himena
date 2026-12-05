"""Rich text (HTML) and Markdown widgets for the web backend."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Callable

from nicegui import ui
from nicegui.events import ValueChangeEventArguments

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards.model_meta import TextMeta
from himena.types import WidgetDataModel

if TYPE_CHECKING:
    from himena.style import Theme

# Clicking a link must not navigate the page of the application away. Web links are
# opened in a new tab and the other links (relative paths etc.) are ignored.
_LINK_CLICK_JS = """(e) => {
  const a = e.target.closest('a');
  if (!a) return;
  e.preventDefault();
  const href = a.getAttribute('href') || '';
  if (/^(https?:|mailto:)/i.test(href)) window.open(href, '_blank', 'noopener');
}"""

# markdown2 extensions of the preview
_MARKDOWN_EXTRAS = [
    "fenced-code-blocks",
    "tables",
    "strike",
    "task_list",
    "cuddled-lists",
]


class WebRichTextEdit(ui.element):
    """Editor of HTML rich text.

    The HTML is shown in a WYSIWYG editor. Scripts and other unsafe markups are removed
    before shown. Use the control widget to change the style of the selected text.
    """

    __himena_widget_id__ = "builtins:WebRichTextEdit"
    __himena_display_name__ = "Built-in HTML Text Editor"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-rich-text-edit")
        with self:
            # The value is sanitized by DOMPurify before shown (sanitize=True)
            self._editor = ui.editor().props("flat square")
        self._editor._props["toolbar"] = []
        self._editor.on("click", js_handler=_LINK_CLICK_JS)
        self._saved_value = ""
        self._control = WebRichTextEditControl(self)

    @validate_protocol
    def update_model(self, model: WidgetDataModel[str]):
        if not isinstance(value := model.value, str):
            value = str(value)
        self._editor.set_value(value)
        self._saved_value = value

    @validate_protocol
    def to_model(self) -> WidgetDataModel[str]:
        return WidgetDataModel(
            value=self._editor.value,
            type=self.model_type(),
            extension_default=".html",
            metadata=TextMeta(language="HTML"),
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.HTML

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 300

    @validate_protocol
    def is_modified(self) -> bool:
        return self._editor.value != self._saved_value

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        if not value:
            self._saved_value = self._editor.value

    @validate_protocol
    def is_editable(self) -> bool:
        return self._editor.enabled

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._editor.set_enabled(value)
        self._control.set_enabled(value)

    @validate_protocol
    def control_widget(self) -> WebRichTextEditControl:
        return self._control

    def run_command(self, command: str, param: str | None = None) -> None:
        """Run a command of the editor (such as "bold") on the selected text.

        See `document.execCommand` for the available commands.
        """
        if param is None:
            self._editor.run_method("runCmd", command)
        else:
            self._editor.run_method("runCmd", command, param)

    def _color_swatch_js(self, command: str) -> tuple[str, str]:
        """JavaScript handlers ("mousedown" and "change") of a color swatch.

        The selection of the editor is lost while the color dialog is open, so it is
        saved before the dialog opens and the command is run on it after a color is
        chosen. This is done in the browser.
        """
        editor = f"getElement({self._editor.id}).$refs.qRef"
        on_mousedown = f"""() => {{
  const el = {editor}.getContentEl();
  const sel = document.getSelection();
  const inside = sel.rangeCount > 0 && el.contains(sel.anchorNode);
  el.himenaSavedRange = inside ? sel.getRangeAt(0).cloneRange() : null;
}}"""
        on_change = f"""(e) => {{
  const q = {editor};
  const el = q.getContentEl();
  const range = el.himenaSavedRange;
  if (!range) return;
  el.focus({{preventScroll: true}});
  const sel = document.getSelection();
  sel.removeAllRanges();
  sel.addRange(range.cloneRange());
  q.caret.save();
  q.runCmd({json.dumps(command)}, e.target.value);
}}"""
        return on_mousedown, on_change


class WebRichTextEditControl(ui.element):
    def __init__(self, text_edit: WebRichTextEdit):
        super().__init__("div")
        self.classes("himena-control")
        self._text_edit = text_edit
        self._enabled = True
        self._buttons: list[ui.button] = []
        self._swatches: list[ui.element] = []
        with self:
            self._color_swatch("FG:", "Change Foreground Color", "foreColor", "#000000")
            self._color_swatch(
                "BG:", "Change Background Color", "hiliteColor", "#ffff00"
            )
            for text, tooltip, command in [
                ("<b>B</b>", "Toggle Bold", "bold"),
                ("<i>I</i>", "Toggle Italic", "italic"),
                ("<u>U</u>", "Toggle Underline", "underline"),
                ("<s>S</s>", "Toggle Strike", "strikeThrough"),
            ]:
                self._style_button(text, tooltip, command)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        for button in self._buttons:
            button.set_enabled(enabled)
        for swatch in self._swatches:
            if enabled:
                swatch.props(remove="disabled")
            else:
                swatch.props("disabled")

    def _style_button(self, html: str, tooltip: str, command: str) -> ui.button:
        button = ui.button(
            on_click=lambda: self._text_edit.run_command(command), color=None
        )
        with button:
            ui.html(html, sanitize=False)
        button.props("flat dense no-caps size=sm").classes("himena-control-button")
        button.tooltip(tooltip)
        # keep the focus (and the selection) in the editor
        button.on("mousedown", js_handler="(e) => e.preventDefault()")
        self._buttons.append(button)
        return button

    def _color_swatch(
        self, label: str, tooltip: str, command: str, color: str
    ) -> ui.element:
        on_mousedown, on_change = self._text_edit._color_swatch_js(command)
        with ui.element("label").classes("himena-color-swatch-group") as group:
            ui.label(label)
            swatch = ui.element("input").props(f'type=color value="{color}"')
        group.tooltip(tooltip)
        swatch.classes("himena-color-swatch")
        swatch.on("mousedown", js_handler=on_mousedown)
        swatch.on("change", js_handler=on_change)
        self._swatches.append(swatch)
        return swatch


class WebMarkdownEdit(ui.element):
    """Editor of Markdown text with a preview.

    Switch between the raw text and the rendered view with the control widget.
    """

    __himena_widget_id__ = "builtins:WebMarkdownEdit"
    __himena_display_name__ = "Built-in Markdown Editor"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-markdown-edit")
        self._code_theme = "basicLight"
        with self:
            self._editor = ui.codemirror(
                "", language="Markdown", theme=self._code_theme
            ).classes("himena-markdown-raw")
            # The rendered HTML is sanitized by DOMPurify (sanitize=True)
            self._preview = ui.markdown(extras=_MARKDOWN_EXTRAS).classes(
                "himena-markdown-preview"
            )
        self._preview.on("click", js_handler=_LINK_CLICK_JS)
        self._editor.set_visibility(False)
        self._model_type = StandardType.MARKDOWN
        self._extension_default = ".md"
        self._saved_value = ""
        self._control = WebMarkdownEditControl(self._set_view_mode)

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        if not isinstance(value := model.value, str):
            value = str(value)
        self._editor.set_value(value)
        self._saved_value = value
        self._model_type = model.type
        if (ext := model.extension_default) is not None:
            self._extension_default = ext
        self._preview.set_content(value)

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=self._editor.value,
            type=self.model_type(),
            extension_default=self._extension_default,
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 400

    @validate_protocol
    def control_widget(self) -> WebMarkdownEditControl:
        return self._control

    @validate_protocol
    def is_modified(self) -> bool:
        return self._editor.value != self._saved_value

    @validate_protocol
    def set_modified(self, value: bool) -> None:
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

    def _set_view_mode(self, mode: str) -> None:
        is_raw = mode == "Raw"
        if not is_raw:
            self._preview.set_content(self._editor.value)
        self._editor.set_visibility(is_raw)
        self._preview.set_visibility(not is_raw)


class WebMarkdownEditControl(ui.element):
    def __init__(self, callback: Callable[[str], None]):
        super().__init__("div")
        self.classes("himena-control")
        self._callback = callback
        with self:
            self._view_mode = ui.toggle(
                ["Raw", "Markdown"], value="Markdown", on_change=self._on_change
            )
        self._view_mode.props("dense no-caps unelevated size=sm").classes(
            "himena-control-toggle"
        )

    @property
    def view_mode(self) -> str:
        return self._view_mode.value

    def set_view_mode(self, mode: str) -> None:
        self._view_mode.set_value(mode)

    def _on_change(self, e: ValueChangeEventArguments) -> None:
        if e.value:
            self._callback(e.value)
