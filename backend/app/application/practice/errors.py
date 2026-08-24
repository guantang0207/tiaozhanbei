from __future__ import annotations


class PracticeUseCaseError(Exception):
    def __init__(self, *, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PracticeQuestionNotFound(PracticeUseCaseError):
    def __init__(self) -> None:
        super().__init__(code=5002, message="题目或练习任务不存在")


class InvalidPracticeAction(PracticeUseCaseError):
    def __init__(self, message: str) -> None:
        super().__init__(code=5004, message=message)
