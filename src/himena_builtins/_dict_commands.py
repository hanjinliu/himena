"""Commands of the widgets of tabbed objects (e.g. Excel books), for any backend."""

from himena.consts import StandardType
from himena.plugins import register_hidden_function
from himena.types import Parametric, WidgetDataModel

# NOTE: the command IDs are recorded in workflows. Do not change them.
CMD_MERGE_TAB = "builtins:QDictOfWidgetEdit:merge-tab"
CMD_SELECT_TAB = "builtins:QDictOfWidgetEdit:select-tab"


@register_hidden_function(command_id=CMD_SELECT_TAB)
def select_tab(model: WidgetDataModel) -> Parametric:
    def run(index: int, model_type: str) -> WidgetDataModel:
        d = dict(model.value)
        key = list(d.keys())[index]
        value = d[key]
        return WidgetDataModel(
            value=value,
            type=model_type,
            title=key,
        )

    return run


@register_hidden_function(command_id=CMD_MERGE_TAB)
def merge_tab(model: WidgetDataModel) -> Parametric:
    def run(incoming: WidgetDataModel) -> WidgetDataModel:
        out = dict(model.value)
        if incoming.is_subtype_of(StandardType.DICT):
            for key, value in dict(incoming.value).items():
                _update_dict_no_duplicate(out, key, value)
        else:
            _update_dict_no_duplicate(out, incoming.title, incoming.value)
        return model.with_value(out)

    return run


def _update_dict_no_duplicate(dict_: dict, key: str, value):
    if key not in dict_:
        dict_[key] = value
        return dict_

    if "-" in key and key.rsplit("-")[-1].isdigit():
        prefix, num_str = key.rsplit("-", 1)
        num = int(num_str) + 1
    else:
        prefix = key
        num = 0
    while f"{prefix}-{num}" in dict_:
        num += 1
    dict_[f"{prefix}-{num}"] = value
    return dict_
