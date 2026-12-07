"""Shared request-side DTO primitives.

No endpoint accepts a body yet (M0 exposes only probes), but every future
request schema builds on these two pieces so validation behaviour is uniform:

* :class:`StrictRequestModel` rejects unknown fields instead of silently
  dropping them - a typo in a client payload becomes a 422, not a no-op.
* :class:`PaginationParams` gives list endpoints one validated paging contract.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StrictRequestModel(BaseModel):
    """Base class for request bodies."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PaginationParams(BaseModel):
    """Validated, bounded pagination used by list endpoints."""

    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=100, description="Maximum rows to return.")
    offset: int = Field(default=0, ge=0, description="Rows to skip before returning results.")

    @property
    def window(self) -> tuple[int, int]:
        """``(start, end)`` index pair for slicing a result list."""
        return self.offset, self.offset + self.limit
