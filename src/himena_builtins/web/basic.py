from himena import StandardType
from himena.plugins import register_widget_class

from himena_builtins.web.widgets.dataframe import WebDictView
from himena_builtins.web.widgets.function import WebFunctionEdit

register_widget_class(StandardType.FUNCTION, WebFunctionEdit, priority=50)
register_widget_class(StandardType.DICT, WebDictView, priority=10)
