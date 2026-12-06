"""Builtin standard output plugin (web backend).

The command is registered in `himena_builtins._output`, which is shared with the Qt
backend.
"""

from himena_builtins._output import OutputConfig, install_output_widget

__all__ = ["OutputConfig", "install_output_widget"]
