"""HTML, Markdown and SVG widgets for the web backend."""

from __future__ import annotations

import itertools
import re
from typing import TYPE_CHECKING, Callable, Sequence

from nicegui import ui
from nicegui.events import ValueChangeEventArguments

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards.model_meta import TextMeta
from himena.types import WidgetDataModel
from himena_builtins._text_utils import svg_size_hint
from himena_builtins.web.widgets._svg import inline_svg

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

# Links in an SVG image ("href" or "xlink:href" of SVG 1.1) are handled in the same way.
_SVG_LINK_CLICK_JS = """(e) => {
  const a = e.target.closest('a');
  if (!a) return;
  e.preventDefault();
  const href = a.getAttribute('href') || a.getAttribute('xlink:href') || '';
  if (/^(https?:|mailto:)/i.test(href)) window.open(href, '_blank', 'noopener');
}"""
_SVG_VIEW_COUNTER = itertools.count()

# The HTML can do almost everything a page in a browser tab can do. Without
# "allow-same-origin", the document is of an opaque origin, so its scripts cannot reach
# the page, the cookies or the storage of the application. Without
# "allow-top-navigation", it cannot navigate the application away.
_HTML_SANDBOX = " ".join(
    [
        "allow-downloads",
        "allow-forms",
        "allow-modals",
        "allow-popups",
        "allow-popups-to-escape-sandbox",
        "allow-scripts",
    ]
)
_BASE_TAG = re.compile(r"<base\b", re.IGNORECASE)
_HEAD_TAG = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_DOCTYPE = re.compile(r"\s*<!doctype\b[^>]*>", re.IGNORECASE)


def html_srcdoc(html: str) -> str:
    """The HTML to be shown in a frame as its "srcdoc".

    The base URL of a "srcdoc" document is that of the application page, so a link to
    a fragment, such as "#top", would load the application page in the frame. The base
    URL is set to "about:srcdoc" unless the HTML has its own, so that such links scroll
    the document, and relative URLs (which cannot be resolved anyway) are not requested
    from the application server.
    """
    if _BASE_TAG.search(html):
        return html
    base = '<base href="about:srcdoc">'
    # NOTE: an element before "<!DOCTYPE html>" would switch it to the quirks mode
    if (m := _HEAD_TAG.search(html)) or (m := _DOCTYPE.match(html)):
        return html[: m.end()] + base + html[m.end() :]
    return base + html


# markdown2 extensions of the preview
_MARKDOWN_EXTRAS = [
    "fenced-code-blocks",
    "tables",
    "strike",
    "task_list",
    "cuddled-lists",
]


class WebHtmlView(ui.element):
    """Viewer of an HTML document.

    The HTML is rendered in a frame as a browser tab renders it, including its styles
    and scripts (e.g. an interactive plot saved as HTML). The document is isolated from
    the application in a sandbox. Relative URLs, such as an image next to the HTML file,
    cannot be resolved.
    """

    __himena_widget_id__ = "builtins:WebHtmlView"
    __himena_display_name__ = "Built-in HTML Viewer"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-html-view")
        self._value = ""
        with self:
            self._frame = ui.element("iframe").classes("himena-html-frame")
        self._frame._props["sandbox"] = _HTML_SANDBOX
        self._frame._props["srcdoc"] = ""

    @validate_protocol
    def update_model(self, model: WidgetDataModel[str]):
        if not isinstance(value := model.value, str):
            value = str(value)
        self._value = value
        self._frame._props["srcdoc"] = html_srcdoc(value)
        self._frame.update()

    @validate_protocol
    def to_model(self) -> WidgetDataModel[str]:
        return WidgetDataModel(
            value=self._value,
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


class WebSvgView(ui.element):
    """Viewer and editor of an SVG image.

    The image is fit to the window, over a checkered background that shows the
    transparent parts. Switch to "Raw" in the control widget to edit the SVG text. If
    the text is not a valid SVG document, the last valid image is shown with a warning
    (hover over it to see the reason).

    The image is embedded in the page as an SVG element, so that it is drawn by the
    browser at any size and its texts can be selected. Scripts in the SVG are not run.
    """

    __himena_widget_id__ = "builtins:WebSvgView"
    __himena_display_name__ = "Built-in SVG Viewer"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-svg-view")
        # the IDs and styles of the SVG must not conflict with other SVG images
        num = next(_SVG_VIEW_COUNTER)
        self._scope_class = f"himena-svg-{num}"
        self._id_prefix = f"himena-svg-{num}-"
        self._code_theme = "basicLight"
        with self:
            self._editor = ui.codemirror(
                "", language="XML", theme=self._code_theme
            ).classes("himena-svg-raw")
            with ui.element("div").classes("himena-svg-preview") as self._preview:
                # The HTML is sanitized by DOMPurify (sanitize=True)
                self._canvas = ui.html("", sanitize=True).classes(
                    f"himena-svg-canvas {self._scope_class}"
                )
                self._invalid_label = ui.label("Invalid SVG").classes(
                    "himena-svg-invalid"
                )
        self._canvas.on("click", js_handler=_SVG_LINK_CLICK_JS)
        self._editor.set_visibility(False)
        self._invalid_label.set_visibility(False)
        self._model_type = StandardType.SVG
        self._extension_default = ".svg"
        self._saved_value = ""
        self._rendered = ""  # the last valid SVG document that is shown
        self._control = WebPreviewControl(self._set_view_mode)

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        if not isinstance(value := model.value, str):
            value = str(value)
        self._editor.set_value(value)
        self._saved_value = value
        self._model_type = model.type
        if (ext := model.extension_default) is not None:
            self._extension_default = ext
        self._render(value)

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
        return svg_size_hint(self._rendered)

    @validate_protocol
    def control_widget(self) -> WebPreviewControl:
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

    def is_valid(self) -> bool:
        """True if the current text is a valid SVG document."""
        return not self._invalid_label.visible

    def _render(self, content: str) -> None:
        try:
            html = inline_svg(content, self._id_prefix, f".{self._scope_class}")
        except ValueError as e:
            # keep the last valid image
            self._invalid_label._props["title"] = str(e)
            self._invalid_label.update()
            self._invalid_label.set_visibility(True)
            return
        self._rendered = content
        self._canvas.set_content(html)
        self._invalid_label.set_visibility(False)

    def _set_view_mode(self, mode: str) -> None:
        is_raw = mode == "Raw"
        if not is_raw:
            self._render(self._editor.value)
        self._editor.set_visibility(is_raw)
        self._preview.set_visibility(not is_raw)


class WebPreviewControl(ui.element):
    """Control widget to switch between the raw text and its preview."""

    def __init__(
        self,
        callback: Callable[[str], None],
        choices: Sequence[str] = ("Raw", "Preview"),
    ):
        super().__init__("div")
        self.classes("himena-control")
        self._callback = callback
        with self:
            self._view_mode = ui.toggle(
                list(choices), value=choices[-1], on_change=self._on_change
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


class WebMarkdownEditControl(WebPreviewControl):
    def __init__(self, callback: Callable[[str], None]):
        super().__init__(callback, choices=("Raw", "Markdown"))
