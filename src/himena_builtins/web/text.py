from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.text import WebTextEdit, TextEditConfigs
from himena_builtins.web.widgets.text_previews import WebMarkdownEdit, WebRichTextEdit
from himena_builtins.web.widgets.json_edit import WebJsonEdit

register_widget_class(StandardType.TEXT, WebTextEdit, plugin_configs=TextEditConfigs())
register_widget_class(StandardType.HTML, WebRichTextEdit)
register_widget_class(StandardType.MARKDOWN, WebMarkdownEdit)
register_widget_class(StandardType.JSON, WebJsonEdit)
