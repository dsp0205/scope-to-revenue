"""Domain errors raised by the persistence and service layers."""

from __future__ import annotations


class ScopeToRevenueError(Exception):
    """Base class for expected, user-facing domain errors."""


class NotFoundError(ScopeToRevenueError):
    """A requested record does not exist."""


class ConflictError(ScopeToRevenueError):
    """The record is in a state that does not allow this transition."""


class ManualPricingRequiredError(ScopeToRevenueError):
    """A decision needs human prices for unlisted items first."""

    def __init__(self, item_ids: list[str]) -> None:
        self.item_ids = item_ids
        super().__init__(
            "manual pricing is required for unlisted item(s) before this request can be decided"
        )


class InvalidInputError(ScopeToRevenueError):
    """Caller input failed a domain validation rule."""
