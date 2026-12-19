"""Bound list requests so future routers cannot load unbounded history.

Use Pagination through Depends; domain services apply offset and limit to SQL.
"""
from typing import Annotated

from fastapi import Query


class Pagination:
    """Share one page/size vocabulary across all feature list endpoints."""

    def __init__(
        self, page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> None:
        self.page = page
        self.page_size = page_size
        self.offset = (page - 1) * page_size
