"""Request DTO primitives: strict bodies and bounded pagination."""

from __future__ import annotations

import pytest
from app.schemas.requests import PaginationParams, StrictRequestModel
from pydantic import Field, ValidationError


class _DemoBody(StrictRequestModel):
    title: str = Field(min_length=1, max_length=120)


def test_strict_body_accepts_declared_fields() -> None:
    body = _DemoBody(title="  Weekly sync  ")

    # str_strip_whitespace is applied before length validation.
    assert body.title == "Weekly sync"


def test_strict_body_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _DemoBody(title="Weekly sync", is_admin=True)


def test_strict_body_rejects_blank_title() -> None:
    with pytest.raises(ValidationError):
        _DemoBody(title="   ")


def test_pagination_defaults() -> None:
    params = PaginationParams()

    assert (params.limit, params.offset) == (20, 0)
    assert params.window == (0, 20)


def test_pagination_window_reflects_offset() -> None:
    assert PaginationParams(limit=50, offset=100).window == (100, 150)


@pytest.mark.parametrize(
    "payload",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"limit": "many"},
    ],
)
def test_pagination_rejects_out_of_range_values(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PaginationParams(**payload)


def test_pagination_rejects_unknown_query_keys() -> None:
    with pytest.raises(ValidationError):
        PaginationParams(sort="created_at")
