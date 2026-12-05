from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.dataframe import WebDataFrameView, DataFrameConfigs

register_widget_class(
    StandardType.DATAFRAME,
    WebDataFrameView,
    plugin_configs=DataFrameConfigs(),
    priority=50,
)
