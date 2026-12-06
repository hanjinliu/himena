from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.excel import WebExcelEdit

register_widget_class(StandardType.EXCEL, WebExcelEdit, priority=50)
