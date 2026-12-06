"""Domain exceptions.

Every error the engine raises on bad input derives from :class:`BondEngineError`
so callers (CLI, HTTP service) can map them to a clean user-facing response
without catching unrelated programming errors.
"""

from __future__ import annotations


class BondEngineError(ValueError):
    """Base class for all domain / validation errors raised by the engine."""


class InvalidTermSheetError(BondEngineError):
    """The bond definition is internally inconsistent (dates, rates, frequency)."""


class SettlementError(BondEngineError):
    """The settlement date is outside the life of the instrument."""


class ConvergenceError(BondEngineError):
    """A numerical solver failed to converge to the requested tolerance."""


class MarketDataError(BondEngineError):
    """Market data (curve pillars, quotes, demand observations) is invalid."""
