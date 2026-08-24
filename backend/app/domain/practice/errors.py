from __future__ import annotations


class PracticeDomainError(Exception):
    def __init__(self, *, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InvalidPracticeSet(PracticeDomainError):
    def __init__(self, message: str) -> None:
        super().__init__(code="PRACTICE_SET_INVALID", message=message)
