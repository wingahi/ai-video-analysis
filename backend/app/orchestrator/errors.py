from __future__ import annotations


class StageError(RuntimeError):
    """阶段内的确定性失败。code 直接落入 analysis_task.error_code。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
