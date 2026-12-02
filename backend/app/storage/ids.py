from __future__ import annotations

import time
import uuid


def new_id(prefix: str) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:8]}"
