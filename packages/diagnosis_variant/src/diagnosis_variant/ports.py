"""Ports that keep provider integrations outside the algorithm core."""

from typing import Callable, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
ProgressReporter = Callable[[str, int], None]


class StructuredLLM(Protocol):
    def structured_call(
        self,
        *,
        system_prompt: str,
        user_message: str,
        output_schema: type[T],
        temperature: float = 0.0,
    ) -> T: ...
