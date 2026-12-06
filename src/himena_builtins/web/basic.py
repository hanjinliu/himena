from himena import StandardType
from himena.plugins import register_widget_class

from himena_builtins.web.widgets.dataframe import WebDictView
from himena_builtins.web.widgets.function import WebFunctionEdit
from himena_builtins.web.widgets.workflow import WebWorkflowView

register_widget_class(StandardType.FUNCTION, WebFunctionEdit, priority=50)
register_widget_class(StandardType.DICT, WebDictView, priority=10)
register_widget_class(StandardType.WORKFLOW, WebWorkflowView, priority=50)
