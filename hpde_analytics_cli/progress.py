"""
Progress reporting for long-running operations.

Operations that take noticeable time (signing in, exporting an event, building a report)
accept an optional ``progress`` callback and call it with a :class:`Progress` at each step.
This is the structured channel a GUI uses to drive a progress bar; human-readable detail
goes to :mod:`logging` instead. Both are optional: with no callback and no log handler, an
operation runs silently.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional


@dataclass(frozen=True)
class Progress:
    """One step of a long-running operation."""

    #: Machine-readable step name, stable across releases, e.g. ``"export"`` or ``"authorize"``.
    stage: str
    #: Short human-readable description of the step.
    message: str
    #: Completion of the whole operation from 0.0 to 1.0, when it can be known.
    fraction: Optional[float] = None
    #: Extra values for the step, e.g. ``{"url": ...}`` for the sign-in authorization page.
    data: Mapping[str, Any] = field(default_factory=dict)


ProgressCallback = Callable[[Progress], None]


def emit(
    callback: Optional[ProgressCallback],
    stage: str,
    message: str,
    fraction: Optional[float] = None,
    **data: Any,
) -> None:
    """Send a :class:`Progress` to ``callback`` if there is one."""
    if callback is not None:
        callback(Progress(stage=stage, message=message, fraction=fraction, data=data))
