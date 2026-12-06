"""Workflow viewer of the web backend (a Mermaid flowchart)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable
from uuid import UUID

from nicegui import ui
from nicegui.events import MermaidNodeClickEventArguments

from himena import workflow as _wf
from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.types import WidgetDataModel
from himena.web import _modal
from himena.web._dialogs import exec_widget_dialog
from himena.workflow._graph import _make_mock_main_window
from himena_builtins._workflow_utils import describe_step, step_color

if TYPE_CHECKING:
    from himena.style import Theme
    from himena.widgets import MainWindow

_SELECTED_STROKE = "stroke:#FF3030,stroke-width:3px"


class WebWorkflowView(ui.element):
    """Built-in Workflow Viewer.

    ## Basic Usage

    The workflow (how the data was created) is shown as a flowchart. Click a node to
    see the details of the step, and use the buttons below the chart to

    - replace the step with a file reader or a model input (to make the workflow
      reusable for other data),
    - mark the step so that its output is added to the main window when the workflow is
      executed ("To be added"),
    - execute the workflow up to the step,
    - find the window that corresponds to the step, or
    - edit the label and the docstring of a user input.
    """

    __himena_widget_id__ = "builtins:WebWorkflowView"
    __himena_display_name__ = "Built-in Workflow Viewer"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.classes("himena-workflow")
        self._ui = himena_ui
        self._workflow = _wf.Workflow()
        self._modified = False
        self._editable = True
        self._dark = False
        self._selected: UUID | None = None
        self._node_ids: dict[str, UUID] = {}
        with self:
            with ui.element("div").classes("himena-workflow-chart"):
                self._chart = ui.mermaid(
                    _EMPTY_CHART, on_node_click=self._on_node_click
                )
            with ui.element("div").classes("himena-workflow-detail") as detail:
                self._detail = detail
                self._detail_title = ui.label().classes("himena-workflow-detail-title")
                self._detail_lines = ui.label().classes("himena-workflow-detail-lines")
                with ui.element("div").classes("himena-workflow-actions"):
                    self._btn_file = _action_button(
                        "Replace with file reader",
                        "Replace the selected step with a file reader",
                        lambda: self.replace_with_input("file"),
                    )
                    self._btn_model = _action_button(
                        "Replace with model input",
                        "Replace the selected step with a model input",
                        lambda: self.replace_with_input("model"),
                    )
                    self._chk_added = ui.checkbox(
                        "To be added", on_change=self._on_to_be_added_changed
                    ).props("dense size=xs")
                    self._chk_added.tooltip(
                        "Add the output of the selected step to the main window after "
                        "the workflow execution (even if it's an intermediate step)"
                    )
                    self._btn_execute = _action_button(
                        "Execute upto here",
                        "Execute the workflow up to the selected step",
                        self.execute_upto,
                    )
                    self._btn_find = _action_button(
                        "Find window",
                        "Find the window that corresponds to the selected step",
                        self.find_window,
                    )
                    self._btn_edit = _action_button(
                        "Edit ...",
                        "Edit the label and the docstring of the selected user input",
                        self.edit_user_input,
                    )
        self._update_detail()

    # ------------------------------------------------------------------ workflow

    @property
    def workflow(self) -> _wf.Workflow:
        return self._workflow

    @property
    def selected_step(self) -> _wf.WorkflowStep | None:
        """The step of the selected node (None if nothing is selected)."""
        if self._selected is None:
            return None
        try:
            return self._workflow.step_for_id(self._selected)
        except Exception:
            return None

    def set_workflow(self, workflow: _wf.Workflow) -> None:
        """Set the workflow (the selection is kept if the step is still there)."""
        self._workflow = workflow
        if self._selected is not None and not any(
            step.id == self._selected for step in workflow
        ):
            self._selected = None
        self._refresh()

    def select_step(self, step_id: UUID | None) -> None:
        """Select the node of the step."""
        self._selected = step_id
        self._refresh()

    def mermaid_source(self) -> str:
        """The Mermaid source of the flowchart."""
        return self._chart.content

    # ------------------------------------------------------------------ actions

    def replace_with_input(self, how: str) -> None:
        """Replace the selected step with a file reader ("file") or model input."""
        if (step := self._editable_step()) is None:
            return
        old_ids = {each.id for each in self._workflow}
        workflow = self._workflow.replace_with_input(step.id, how=how)
        # select the new input step
        new_ids = [each.id for each in workflow if each.id not in old_ids]
        self._selected = new_ids[0] if new_ids else None
        self._modified = True
        self.set_workflow(workflow)

    def set_to_be_added(self, value: bool) -> None:
        """Mark the selected step so that its output is added to the main window."""
        if (step := self._editable_step()) is None:
            return
        if step.id == self._workflow.last_id() or step.process_output == value:
            return
        step.process_output = value
        self._modified = True
        self._refresh()

    async def execute_upto(self) -> None:
        """Execute the workflow up to the selected step."""
        step = self.selected_step
        if step is None or isinstance(step, _wf.UserInput):
            return
        wf = self._workflow
        await self._run_as_command(
            lambda: wf.filter(step.id).compute(process_output=True)
        )

    def find_window(self) -> None:
        """Make the window that corresponds to the selected step current."""
        if (step := self.selected_step) is None or self._ui is None:
            return
        for i_tab, tab in self._ui.tabs.enumerate():
            for i_win, win in tab.enumerate():
                if win._identifier == step.id:
                    self._ui.tabs.current_index = i_tab
                    self._ui.tabs[i_tab].current_index = i_win
                    return
        ui.notify(
            "No window in the main window matches the workflow step.", type="warning"
        )

    async def edit_user_input(self) -> None:
        """Edit the label and the docstring of the selected user input."""
        step = self._editable_step()
        if not isinstance(step, _wf.UserInput):
            return
        with self:
            with ui.element("div").classes("himena-workflow-edit") as form:
                label = ui.input("Label", value=step.label).props("dense outlined")
                doc = ui.textarea("Docstring", value=step.doc).props("dense outlined")
        try:
            ok = await exec_widget_dialog(form, "Edit User Input")
            if ok:
                self.set_user_input(step.id, label.value or "", doc.value or "")
        finally:
            form.delete()

    def set_user_input(self, step_id: UUID, label: str, doc: str) -> None:
        step = self._workflow.step_for_id(step_id)
        if not isinstance(step, _wf.UserInput):
            raise ValueError(f"Expected UserInput, got {type(step)}")
        step.label = label
        step.doc = doc
        self._modified = True
        self._refresh()

    # ------------------------------------------------------------------ protocols

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        wf = model.value
        if not isinstance(wf, _wf.Workflow):
            raise ValueError(f"Expected Workflow, got {type(wf)}")
        self._selected = None
        self.set_workflow(wf)

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=self._workflow,
            type=self.model_type(),
            extension_default=".workflow.json",
        )

    @validate_protocol
    def model_type(self) -> str:
        if any(isinstance(step, _wf.UserInput) for step in self._workflow.steps):
            return StandardType.WORKFLOW_PARAMETRIC
        return StandardType.WORKFLOW

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 420

    @validate_protocol
    def is_modified(self) -> bool:
        return self._modified

    @validate_protocol
    def set_modified(self, modified: bool) -> None:
        self._modified = modified

    @validate_protocol
    def is_editable(self) -> bool:
        return self._editable

    @validate_protocol
    def set_editable(self, editable: bool) -> None:
        self._editable = editable
        self._update_detail()

    @validate_protocol
    def theme_changed_callback(self, theme: Theme) -> None:
        dark = not theme.is_light_background()
        if dark != self._dark:
            self._dark = dark
            self._refresh()

    # ------------------------------------------------------------------ private

    def _main_window(self) -> MainWindow:
        if self._ui is not None:
            return self._ui
        return _make_mock_main_window()

    def _editable_step(self) -> _wf.WorkflowStep | None:
        if not self._editable:
            return None
        return self.selected_step

    def _refresh(self) -> None:
        source, self._node_ids = workflow_to_mermaid(
            self._workflow, self._main_window(), self._selected, dark=self._dark
        )
        self._chart.set_content(source)
        self._update_detail()

    def _update_detail(self) -> None:
        step = self.selected_step
        if step is None:
            self._detail_title.set_text("Click a node to see the details.")
            self._detail_lines.set_text("")
            for btn in self._buttons():
                btn.set_enabled(False)
            self._chk_added.set_value(False)
            self._chk_added.set_enabled(False)
            return
        desc = describe_step(step, self._main_window())
        self._detail_title.set_text(desc.text.replace("\n", " "))
        self._detail_lines.set_text("\n".join(desc.lines))
        is_input = isinstance(step, _wf.UserInput)
        editable = self._editable
        self._btn_file.set_enabled(editable)
        self._btn_model.set_enabled(editable)
        self._btn_execute.set_enabled(not is_input)
        self._btn_find.set_enabled(self._ui is not None)
        self._btn_edit.set_enabled(editable and is_input)
        self._chk_added.set_value(step.process_output)
        self._chk_added.set_enabled(editable and step.id != self._workflow.last_id())

    def _buttons(self) -> list[ui.button]:
        return [
            self._btn_file,
            self._btn_model,
            self._btn_execute,
            self._btn_find,
            self._btn_edit,
        ]

    def _on_node_click(self, e: MermaidNodeClickEventArguments) -> None:
        if (step_id := self._node_ids.get(e.node_id)) is not None:
            self.select_step(step_id)

    def _on_to_be_added_changed(self, e) -> None:
        step = self.selected_step
        if step is not None and bool(e.value) != step.process_output:
            self.set_to_be_added(bool(e.value))
            self._chk_added.set_value(step.process_output)

    async def _run_as_command(self, func: Callable[[], Any]) -> None:
        """Run the function as a command is (in a worker, with dialogs allowed)."""
        backend = getattr(self._ui, "_backend_main_window", None)
        if backend is None or not hasattr(backend, "_call_reporting_errors"):
            func()
            return
        await _modal.run_with_dialogs(lambda: backend._call_reporting_errors(func))


_EMPTY_CHART = "flowchart TD"


def workflow_to_mermaid(
    workflow: _wf.Workflow,
    main: MainWindow,
    selected: UUID | None = None,
    dark: bool = False,
) -> tuple[str, dict[str, UUID]]:
    """Convert the workflow to the Mermaid flowchart source.

    Return the source and the map from the node IDs to the step IDs.
    """
    lines: list[str] = []
    if dark:
        lines.append('%%{init: {"theme": "dark"}}%%')
    lines.append("flowchart TD")
    node_ids: dict[str, UUID] = {}
    names: dict[UUID, str] = {}
    styles: list[str] = []
    for i, step in enumerate(workflow):
        name = f"s{i}"
        names[step.id] = name
        node_ids[name] = step.id
        desc = describe_step(step, main)
        lines.append(f'    {name}["{mermaid_label(desc.text)}"]')
        style = f"fill:{step_color(step)},stroke:#333333,color:#000000"
        if step.id == selected:
            style = f"{style},{_SELECTED_STROKE}"
        styles.append(f"    style {name} {style}")
    for step in workflow:
        for parent in step.iter_parents():
            if parent in names:
                lines.append(f"    {names[parent]} --> {names[step.id]}")
    return "\n".join(lines + styles), node_ids


def mermaid_label(text: str) -> str:
    """Escape the text for a quoted label of Mermaid (newlines are line breaks)."""
    text = text.replace("#", "#35;")
    for char, code in [('"', "#quot;"), ("<", "#lt;"), (">", "#gt;"), ("`", "#96;")]:
        text = text.replace(char, code)
    return "<br/>".join(text.splitlines())


def _action_button(text: str, tooltip: str, on_click: Callable[[], Any]) -> ui.button:
    btn = ui.button(text, on_click=on_click).props("flat dense no-caps size=sm")
    btn.tooltip(tooltip)
    return btn
