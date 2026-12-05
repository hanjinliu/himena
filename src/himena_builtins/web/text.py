from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.text import WebTextEdit, TextEditConfigs

register_widget_class(StandardType.TEXT, WebTextEdit, plugin_configs=TextEditConfigs())
