"""Domain-level error types."""


class WorkbenchError(Exception):
    """Base exception for expected workbench failures."""


class InputError(WorkbenchError):
    """The input package could not be parsed into a design snapshot."""


class ProjectError(WorkbenchError):
    """Project state does not allow the requested operation."""


class ToolError(WorkbenchError):
    """An external tool (SolidCraft) failed or is unavailable."""


class ModelResolveError(WorkbenchError):
    """A parametric model could not be generated or validated."""
