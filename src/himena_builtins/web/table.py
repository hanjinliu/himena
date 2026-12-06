from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.table import WebSpreadsheet, SpreadsheetConfigs

register_widget_class(
    StandardType.TABLE, WebSpreadsheet, plugin_configs=SpreadsheetConfigs()
)
