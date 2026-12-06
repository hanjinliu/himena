from __future__ import annotations

from uuid import UUID

from cmap import Color
from qtpy import QtWidgets as QtW, QtGui
from magicgui.widgets import request_values
from himena import workflow as _wf
from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.qt._utils import get_main_window
from himena.qt._qflowchart import QFlowChartWidget, BaseNodeItem
from himena.widgets import current_instance, MainWindow
from himena.style import Theme
from himena.types import WidgetDataModel
from himena.workflow._graph import _make_mock_main_window
from himena_builtins._workflow_utils import describe_step, step_color


class WorkflowNodeItem(BaseNodeItem):
    def __init__(self, step: _wf.WorkflowStep, main: MainWindow):
        self._item = _step_to_item(step, main)
        self._step = step

    def text(self) -> str:
        return self._item.text(0)

    def color(self) -> Color:
        return Color(step_color(self._step))

    def tooltip(self) -> str:
        return self._item.toolTip(0)

    def content(self) -> str:
        texts = []
        for i in range(self._item.childCount()):
            child = self._item.child(i)
            if child.text(0):
                texts.append(child.text(0))
            for j in range(child.childCount()):
                subchild = child.child(j)
                if subchild.text(0):
                    texts.append(f"  {subchild.text(0)}")
        return "\n".join(texts)

    def id(self):
        return self._step.id


class QWorkflowViewBase(QFlowChartWidget):
    @validate_protocol
    def theme_changed_callback(self, theme: Theme) -> None:
        self.setBackgroundBrush(QtGui.QColor(Color(theme.background).hex))

    def add_workflow(self, workflow: _wf.Workflow) -> None:
        try:
            main = current_instance()
        except StopIteration:
            main = _make_mock_main_window()
        for step in workflow:
            if step.id not in self.view._node_map:
                self._add_step(step, workflow, main)

    def clear_workflow(self) -> None:
        """Clear the workflow view."""
        self.view.clear_items()

    def _add_step(self, step: _wf.WorkflowStep, workflow: _wf.Workflow, main) -> None:
        parents: list[UUID] = []
        for _id in step.iter_parents():
            if _id not in self.view._node_map:
                parent_step = workflow.step_for_id(_id)
                self._add_step(parent_step, workflow, main)
            parents.append(_id)
        item = WorkflowNodeItem(step, main)
        self.view.add_child(item, parents=parents)


class QWorkflowView(QWorkflowViewBase):
    def __init__(self):
        super().__init__()
        self.view.item_right_clicked.connect(self._on_right_clicked)
        self._modified = False
        self._editable = True
        self._workflow: _wf.Workflow = _wf.Workflow()

    def set_workflow(self, workflow: _wf.Workflow) -> None:
        """Set the workflow."""
        self.clear_workflow()
        self._workflow = workflow
        self.add_workflow(workflow)

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        wf = model.value
        if not isinstance(wf, _wf.Workflow):
            raise ValueError(f"Expected Workflow, got {type(wf)}")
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

    def _replace_with_file_reader(self, item: WorkflowNodeItem, how: str) -> None:
        wf_new = self._workflow.replace_with_input(item.id(), how=how)
        self.set_workflow(wf_new)
        self._modified = True

    def _toggle_to_be_added(self, item: WorkflowNodeItem) -> None:
        step = item._step
        step.process_output = not step.process_output
        self.set_workflow(self._workflow)
        self._modified = True

    def _find_window(self, item: WorkflowNodeItem) -> None:
        step = item._step
        main = get_main_window(self)
        for i_tab, tab in main.tabs.enumerate():
            for i_win, win in tab.enumerate():
                if win._identifier == step.id:
                    main.tabs.current_index = i_tab
                    main.tabs[i_tab].current_index = i_win
                    return None
        raise ValueError("No window in the main window matches the workflow step.")

    def _execute_upto(self, item: WorkflowNodeItem) -> None:
        wf = self._workflow
        wf.filter(item.id()).compute(process_output=True)

    def _edit_user_input(self, item: WorkflowNodeItem) -> None:
        wf = self._workflow
        step = item._step
        if not isinstance(step, _wf.UserInput):
            raise ValueError(f"Expected UserInput, got {type(step)}")
        resp = request_values(
            label={"value": step.label, "label": "Label"},
            doc={"value": step.doc, "label": "Docstring"},
            title="Edit User Input",
            parent=self,
        )
        if resp:
            step.label = resp["label"]
            step.doc = resp["doc"]
            self.set_workflow(wf)  # update
            self._modified = True

    def _on_right_clicked(self, item: WorkflowNodeItem) -> None:
        pos = QtGui.QCursor.pos()
        self._make_context_menu(item).exec(pos)

    def _make_context_menu(self, item: WorkflowNodeItem) -> QtW.QMenu:
        menu = QtW.QMenu(self)
        menu.setToolTipsVisible(True)
        step = item._step
        a0 = menu.addAction(
            "Replace with file reader",
            lambda: self._replace_with_file_reader(item, "file"),
        )
        a0.setToolTip("Replace the selected item with a file reader")
        a1 = menu.addAction(
            "Replace with model input",
            lambda: self._replace_with_file_reader(item, "model"),
        )
        a1.setToolTip("Replace the selected item with a model input")
        a2 = menu.addAction("To be added", lambda: self._toggle_to_be_added(item))
        a2.setCheckable(True)
        a2.setChecked(step.process_output)
        a2.setToolTip(
            "Mark the selected item to add the output to the main window after the \n"
            "workflow execution (even if it's an intermediate step)"
        )
        menu.addSeparator()
        a3 = menu.addAction("Execute upto here", lambda: self._execute_upto(item))
        a3.setToolTip("Execute the workflow up to the selected item")
        a4 = menu.addAction("Find window", lambda: self._find_window(item))
        a4.setToolTip("Find the window that corresponds to the selected item")
        a5 = menu.addAction("Edit ...", lambda: self._edit_user_input(item))
        a5.setToolTip("Edit the selected user input item")

        # update enabled state
        a0.setEnabled(self.is_editable())
        a1.setEnabled(self.is_editable())
        a2.setEnabled(self.is_editable())
        a5.setEnabled(self.is_editable())
        if isinstance(step, _wf.UserInput):
            a3.setEnabled(False)
        else:
            a5.setEnabled(False)
        if item.id() == self._workflow.last_id():
            a2.setEnabled(False)
        return menu


def _step_to_item(step: _wf.WorkflowStep, main: MainWindow) -> QtW.QTreeWidgetItem:
    desc = describe_step(step, main)
    item = QtW.QTreeWidgetItem([desc.text])
    for line in desc.lines:
        item.addChild(QtW.QTreeWidgetItem([line]))
    if desc.tooltip:
        item.setToolTip(0, desc.tooltip)
    return item
