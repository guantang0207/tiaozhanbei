from typing import Protocol


class PlanningRepository(Protocol):
    def get_plan(self, course_id: str) -> dict: ...
