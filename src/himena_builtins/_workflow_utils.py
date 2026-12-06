"""Description of workflow steps shown in the workflow viewers (for any backend)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from functools import singledispatch
from typing import TYPE_CHECKING

from himena import workflow as _wf
from himena.plugins import get_global_config

if TYPE_CHECKING:
    from himena.widgets import MainWindow


@dataclass
class StepDescription:
    """How a workflow step is shown.

    Attributes
    ----------
    text : str
        The title of the step (may contain newlines).
    lines : list of str
        Details of the step.
    tooltip : str
        The tooltip of the step.
    """

    text: str
    lines: list[str] = field(default_factory=list)
    tooltip: str = ""


def describe_step(step: _wf.WorkflowStep, main: MainWindow) -> StepDescription:
    """Describe the step (the date time of the step is the last line)."""
    desc = _describe(step, main)
    try:
        dt = format(step.datetime, get_global_config().datetime_format)
    except Exception:
        dt = format(step.datetime, "%Y-%m-%d %H:%M:%S")
    desc.lines.append(f"datetime = {dt}")
    return desc


def step_color(step: _wf.WorkflowStep) -> str:
    """The color of the node of the step in the flowchart."""
    if step.process_output:
        return "#A3F020"
    if isinstance(step, _wf.CommandExecution) and step.execution_time <= 0:
        # parametric window
        return "#FFA2A2"
    if isinstance(step, _wf.UserInput):
        return "#F082F0"
    return "#A2A3F0"


@singledispatch
def _describe(step: _wf.WorkflowStep, main: MainWindow) -> StepDescription:
    raise ValueError(f"Unknown workflow node type {type(step)}")


@_describe.register(_wf.LocalReaderMethod)
def _(step: _wf.LocalReaderMethod, main: MainWindow) -> StepDescription:
    desc = StepDescription(
        f"[Local File]\ntype={step.output_model_type!r}", tooltip=str(step.path)
    )
    if isinstance(step.path, list):
        for i, path in enumerate(step.path):
            desc.lines.append(f"({i}) {path.as_posix()}")
    else:
        desc.lines.append(f"{step.path.as_posix()}")
    desc.lines.append(f"plugin = {step.plugin!r}")
    return desc


@_describe.register(_wf.RemoteReaderMethod)
def _(step: _wf.RemoteReaderMethod, main: MainWindow) -> StepDescription:
    return StepDescription(
        f"[Remote File]\ntype={step.output_model_type!r}",
        [f"{step.to_str()}", f"plugin = {step.plugin!r}"],
        tooltip=str(step.path),
    )


@_describe.register(_wf.UserModification)
def _(step: _wf.UserModification, main: MainWindow) -> StepDescription:
    return StepDescription("[User Modification]")


@_describe.register(_wf.UserInput)
def _(step: _wf.UserInput, main: MainWindow) -> StepDescription:
    if step.how == "file":
        text = "File Input"
    elif step.how == "model":
        text = "Model Input"
    else:
        text = "User Input"
    return StepDescription(
        f"[{text}]",
        [f"label = {step.label!r}", f"doc = {step.doc!r}"],
        tooltip=f"{text}\nlabel = {step.label}\ndoc = {step.doc}",
    )


@_describe.register(_wf.CommandExecution)
def _(step: _wf.CommandExecution, main: MainWindow) -> StepDescription:
    if action := main.model_app.registered_actions.get(step.command_id, None):
        title = action.title
    else:
        title = step.command_id
    desc = StepDescription(f"[Command]\n{title}", tooltip=step.command_id)
    desc.lines.append(f"command_id = {step.command_id!r}")
    for param in step.parameters or []:
        if isinstance(param, _wf.UserParameter):
            line = f"(parameter) {param.name} = {param.value!r}"
        elif isinstance(param, _wf.ModelParameter):
            line = f"(parameter) {param.name} = <data model, type={param.model_type!r}>"
        elif isinstance(param, _wf.WindowParameter):
            line = f"(parameter) {param.name} = <window, type={param.model_type!r}>"
        elif isinstance(param, _wf.ListOfModelParameter):
            short_desc = "<subwindows>" if param.is_window else "<models>"
            line = f"(parameter) {param.name} = {short_desc}"
        else:
            raise ValueError(f"Unknown parameter type {type(param)}")
        desc.lines.append(line)
    for ctx in step.contexts:
        if isinstance(ctx, _wf.ModelParameter):
            line = f"(context) <data model, type={ctx.model_type!r}>"
        elif isinstance(ctx, _wf.WindowParameter):
            line = f"(context) <window, type={ctx.model_type!r}>"
        else:
            raise ValueError(f"Unknown context type {type(ctx)}")
        desc.lines.append(line)
    if (dt := step.execution_time) > 0.0:
        desc.lines.append(f"execution_time = {timedelta(seconds=dt)}")
    return desc


@_describe.register(_wf.ProgrammaticMethod)
def _(step: _wf.ProgrammaticMethod, main: MainWindow) -> StepDescription:
    return StepDescription(f"[Programmatic Method]\ntype={step.output_model_type!r}")
