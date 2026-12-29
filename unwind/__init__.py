"""UNWIND, a local counterfactual repair engine."""

__version__ = "0.1.0"


class Stop(ValueError):
    """A condition that needs attention before any further changes."""


def require(condition, message):
    if not condition:
        raise Stop(message)
