from himena import StandardType
from himena._app_model import AppContext as _ctx
from pathlib import Path
from himena._descriptors import NoNeedToSave
from himena.consts import MenuId
from himena.plugins import (
    register_function,
    register_widget_class,
    register_reader_plugin,
)
from himena.types import WidgetDataModel

from himena_builtins.web.widgets.dataframe import WebDictView
from himena_builtins.web.widgets.function import WebFunctionEdit
from himena_builtins.web.widgets.model_stack import WebModelStack
from himena_builtins.web.widgets.reader_not_found import WebReaderNotFound
from himena_builtins.web.widgets.url import WebUrlView
from himena_builtins.web.widgets.workflow import WebWorkflowView

register_widget_class(StandardType.FUNCTION, WebFunctionEdit, priority=50)
register_widget_class(StandardType.MODELS, WebModelStack, priority=50)
register_widget_class(StandardType.READER_NOT_FOUND, WebReaderNotFound, priority=0)
register_widget_class(StandardType.DICT, WebDictView, priority=10)
register_widget_class(StandardType.WORKFLOW, WebWorkflowView, priority=50)
register_widget_class(StandardType.URL, WebUrlView)


@register_reader_plugin(priority=200)
def url_reader(file_path: Path) -> WidgetDataModel:
    value = file_path.read_text()
    for line in value.splitlines():
        if line.startswith("URL="):
            url = line[len("URL=") :].strip()
            return WidgetDataModel(
                value=url,
                type=StandardType.URL,
                save_behavior_override=NoNeedToSave(),
            ).use_tab()
    raise ValueError("No URL found in the file.")


@url_reader.define_matcher
def _(file_path: Path) -> str | None:
    if file_path.suffix == ".url":
        return StandardType.URL
    return None


@register_function(
    title="New URL View ...",
    menus=MenuId.FILE_NEW,
    group="0000_io_read_web",
    enablement=_ctx.backend == "web",
    command_id="builtins:open-url",
)
def open_url() -> WidgetDataModel:
    """Open a web page in a new tab (enter the URL in the address bar)."""
    return WidgetDataModel(
        value="",
        type=StandardType.URL,
        save_behavior_override=NoNeedToSave(),
    ).use_tab()
