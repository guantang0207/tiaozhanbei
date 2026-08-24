from __future__ import annotations


class AuthUseCaseError(Exception):
    code: int
    message: str

    def __init__(self, *, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class EmailAlreadyRegistered(AuthUseCaseError):
    def __init__(self) -> None:
        super().__init__(code=1005, message="该邮箱已注册")


class InvalidCredentials(AuthUseCaseError):
    def __init__(self) -> None:
        super().__init__(code=2001, message="邮箱或密码错误")


class LoginRateLimited(AuthUseCaseError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(code=1007, message="登录尝试过于频繁，请稍后重试")
        self.retry_after_seconds = retry_after_seconds
