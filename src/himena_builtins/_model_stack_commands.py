"""Commands and utilities of the model stack widgets, for any backend."""

import logging
from pathlib import Path
from typing import Any, Mapping, Sequence, TYPE_CHECKING

from himena import io_utils
from himena._utils import unwrap_lazy_model
from himena.consts import StandardType
from himena.plugins import register_hidden_function
from himena.types import Parametric, WidgetDataModel

if TYPE_CHECKING:
    from himena.widgets import MainWindow

_LOGGER = logging.getLogger(__name__)

# NOTE: the command IDs are recorded in workflows. Do not change them.
CMD_CHOOSE_ONE = "builtins:QModelStack:choose-one"
CMD_SELECT_MODELS = "builtins:QModelStack:select-models"


@register_hidden_function(command_id=CMD_CHOOSE_ONE)
def _choose_one(model: WidgetDataModel) -> Parametric:
    """Choose one model from the list."""

    def run(index: int) -> WidgetDataModel:
        return model.value[index]

    return run


@register_hidden_function(command_id=CMD_SELECT_MODELS)
def _select_models(model: WidgetDataModel) -> Parametric:
    """Select models from the list."""

    # NOTE: list[int] (not Sequence[int]) so that the GUI can be built
    def run(index: list[int]) -> WidgetDataModel:
        return WidgetDataModel(
            value=[model.value[i] for i in index],
            type=StandardType.MODELS,
            title=model.title,
        )

    return run


def named_models(value: Any) -> list[tuple[str, WidgetDataModel]]:
    """List of (name, model) of the value of a model of type `StandardType.MODELS`.

    The value is a list of models, a list of (name, model) or a dict of models.
    """
    out: list[tuple[str, WidgetDataModel]] = []
    if isinstance(value, Mapping):
        for key, each in value.items():
            if not isinstance(each, WidgetDataModel):
                raise TypeError(
                    f"Expected WidgetDataModel as the values, got {type(each)}"
                )
            out.append((str(key), each))
    elif isinstance(value, Sequence) and not isinstance(value, str):
        for each in value:
            if isinstance(each, WidgetDataModel):
                out.append((each.title or "Untitled", each))
            elif (
                isinstance(each, Sequence)
                and len(each) == 2
                and isinstance(each[1], WidgetDataModel)
            ):
                out.append((str(each[0]), each[1]))
            else:
                raise TypeError(
                    f"Expected a WidgetDataModel or (name, WidgetDataModel), got "
                    f"{type(each)}"
                )
    else:
        raise TypeError(f"Expected Sequence or Mapping, got {type(value)}")
    return out


def exec_lazy_loading(model: WidgetDataModel) -> WidgetDataModel:
    """Run the pending lazy loading."""
    _LOGGER.info("Lazy loading of: %r", model)
    path = model.source
    model = unwrap_lazy_model(model)
    # determine the title
    if isinstance(path, Path):
        model.title = path.name
    else:
        model.title = "File Group"
    return model


def save_current_model(ui: "MainWindow", widget, model: WidgetDataModel) -> bool:
    if save_path := ui.exec_file_dialog(
        "w",
        extension_default=model.extension_default,
        allowed_extensions=model.extensions,
        caption="Save model to ...",
    ):
        io_utils.write(model, save_path)
        if hasattr(widget, "set_modified"):
            widget.set_modified(False)
        return True
    return False
