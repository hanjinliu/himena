from himena import StandardType
from himena.plugins import register_widget_class
from himena_builtins.web.widgets.image import WebImageView, WebImageLabelView

register_widget_class(StandardType.IMAGE, WebImageView, priority=50)
register_widget_class(StandardType.IMAGE_LABELS, WebImageLabelView, priority=50)
