from fastapi.routing import APIRoute

from app.api.routers.practice import router


PRACTICE_PATHS = {
    "/courses/{course_id}/tasks",
    "/courses/{course_id}/tasks/{task_id}/questions",
    "/courses/{course_id}/questions",
    "/courses/{course_id}/tasks/{task_id}/submit",
    "/courses/{course_id}/tasks/{task_id}/hint",
}


def test_practice_routes_live_in_the_practice_http_adapter() -> None:
    routes = {
        route.path: route
        for route in router.routes
        if isinstance(route, APIRoute) and route.path in PRACTICE_PATHS
    }

    assert routes.keys() == PRACTICE_PATHS
    assert all(route.endpoint.__module__ == "app.api.routers.practice" for route in routes.values())
