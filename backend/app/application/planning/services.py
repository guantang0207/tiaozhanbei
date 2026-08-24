from app.ports.planning import PlanningRepository


class PlanningApplicationService:
    def __init__(self, repository: PlanningRepository) -> None:
        self._repository = repository

    def get_plan(self, course_id: str) -> dict:
        return self._repository.get_plan(course_id)
