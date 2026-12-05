"""Plan, narrate and draw a sourced concept lesson."""

from importlib import resources
from pathlib import Path

from myzing.factory.tools import FactoryError


class LessonError(FactoryError):
    """An actionable lesson failure."""


class TightError(LessonError):
    """Rendered geometry stopped a build; retain measurements for CLI and MCP callers."""

    def __init__(self, report):
        self.report = report
        super().__init__(f"Tight check found {len(report['problems'])} problems. Review the measured frames.")


def data_path(*parts: str) -> Path:
    return Path(str((resources.files("myzing") / "_data" / "lesson").joinpath(*parts)))
