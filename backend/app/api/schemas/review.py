from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ReviewIn(BaseModel):
    decision: Literal["CONFIRM", "OVERTURN", "UNCERTAIN"]
    reason: str | None = None
