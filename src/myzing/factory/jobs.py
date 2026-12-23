"""A factory project has one active run across the CLI, dashboard and MCP."""
from contextlib import ExitStack
from pathlib import Path

from myzing.match.process import run_lock
from .tools import FactoryError

_FOLDER = ".factory-job"
_BUSY = "A factory run is in progress for this project. Wait for it to finish before trying again."


class Busy(FactoryError):
    """Another worker has the project."""


def claim(project: Path, *, brief: bool = False) -> ExitStack:
    """Take the OS lock now. An MCP caller can hand it to its worker thread.

    brief=True also accepts a resurface brief folder, which holds judge prompts before a project exists."""
    project = Path(project).resolve()
    if not (project / "factory.json").is_file() and not (brief and (project / "brief.json").is_file()):
        raise FactoryError(f"{project} is not a factory project")
    lease = ExitStack()
    try:
        lease.enter_context(run_lock(project, folder=_FOLDER, busy_message=_BUSY))
    except ValueError as exc:
        raise Busy(_BUSY) from exc
    return lease


def active(project: Path) -> bool:
    """Check an existing running marker without creating a lock for old projects."""
    if not (project / _FOLDER / "run.lock").is_file():
        return False
    try:
        with claim(project):
            return False
    except Busy:
        return True
