"""The error of a PoE2 target: the base cannot hold what the target asks, or the target is written wrong."""


class TargetError(ValueError):
    """A target the base cannot hold or that is written wrong; the message says which requirement and why."""
