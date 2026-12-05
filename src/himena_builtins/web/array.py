from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.array import WebArrayView

register_widget_class(StandardType.ARRAY, WebArrayView, priority=50)
