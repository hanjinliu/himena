"""Builtin standard output plugin.

The command is registered in `himena_builtins._output`, which is shared with the web
backend.
"""

from himena_builtins._output import OutputConfig, install_output_widget

__all__ = ["OutputConfig", "install_output_widget"]
