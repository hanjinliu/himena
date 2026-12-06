# This example shows how to use Mol* (molstar) as a PDB viewer in the web backend.
# Web widgets are NiceGUI elements. "MolstarViewer" is an element with a custom Vue
# component (molstar_viewer.js, next to this file), which creates a Mol* viewer in the
# browser. Mol* itself is loaded from a CDN, so an internet connection is needed.
#
# Run this script and open a local PDB file from "File > Open File(s)".
#
# This example requires the web backend (pip install "himena[web]").

from pathlib import Path

from nicegui.element import Element

from himena import new_window
from himena.plugins import (
    register_reader_plugin,
    register_widget_class,
    validate_protocol,
)
from himena.types import WidgetDataModel

PDB = "text.pdb"  # model type of the PDB files


class MolstarViewer(Element, component="molstar_viewer.js"):
    def __init__(self):
        super().__init__()
        # The props are passed to the Vue component. The text of the PDB file is
        # loaded to the viewer when "data" is changed.
        self._props["data"] = ""

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        self._props["data"] = model.value
        self.update()

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=self._props["data"], type=PDB, extension_default=".pdb"
        )


# A NiceGUI element is registered to the web backend.
register_widget_class(PDB, MolstarViewer)


@register_reader_plugin
def read_pdb(path: Path) -> WidgetDataModel:
    return WidgetDataModel(value=path.read_text(), type=PDB, title=path.name)


@read_pdb.define_matcher
def _(path: Path):
    if path.suffix in ".pdb":
        return PDB
    return None


def main():
    ui = new_window(backend="web")
    ui.show(run=True)


if __name__ == "__main__":
    main()
