from pathlib import Path

from fastapi.routing import APIRoute

from app.main import app


EXPECTED_ROUTES = {
    (method, path)
    for method, path in (
        line.split(maxsplit=1)
        for line in """
GET /api/algorithm-jobs/{job_id}
POST /api/algorithms/knowledge-extraction/jobs
POST /api/algorithms/practice-planning/jobs
POST /api/algorithms/variant-generation/jobs
POST /api/auth/login
POST /api/auth/logout
POST /api/auth/register
GET /api/auth/session
GET /api/courses
POST /api/courses
GET /api/courses/{course_id}
GET /api/courses/{course_id}/algorithm-jobs/latest
POST /api/courses/{course_id}/files
GET /api/courses/{course_id}/files
DELETE /api/courses/{course_id}/files/{material_id}
GET /api/courses/{course_id}/knowledge-graph
GET /api/courses/{course_id}/plan
GET /api/courses/{course_id}/questions
GET /api/courses/{course_id}/tasks
GET /api/courses/{course_id}/tasks/{task_id}/hint
GET /api/courses/{course_id}/tasks/{task_id}/questions
POST /api/courses/{course_id}/tasks/{task_id}/submit
GET /api/health
POST /api/llm/analyze/{question_id}
POST /api/llm/plan/{course_id}
POST /api/llm/questions/generate
POST /api/llm/variants/{question_id}
GET /api/questions/{question_id}/variants
POST /api/study-time
DELETE /api/user/cache
GET /api/user/profile
GET /api/user/stats
POST /api/variants/{variant_id}/submit
GET /api/wrong-answers
GET /api/wrong-answers/{wrong_id}
DELETE /api/wrong-answers/{wrong_id}
GET /api/wrong-answers/{wrong_id}/hint
POST /api/wrong-answers/{wrong_id}/redo
POST /api/wrong-answers/{wrong_id}/review
GET /api/wrong-answers/{wrong_id}/solution
""".strip().splitlines()
    )
}


def test_public_route_inventory_is_exact_and_has_no_duplicates() -> None:
    schema = app.openapi()
    actual = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
    }
    assert actual == EXPECTED_ROUTES


def test_health_and_auth_routes_are_owned_by_focused_router_modules() -> None:
    expected_modules = {
        ("GET", "/api/health"): "app.api.routers.health",
        ("POST", "/api/auth/register"): "app.api.routers.auth",
        ("POST", "/api/auth/login"): "app.api.routers.auth",
        ("GET", "/api/auth/session"): "app.api.routers.auth",
        ("POST", "/api/auth/logout"): "app.api.routers.auth",
    }
    assert _route_endpoint_modules(set(expected_modules)) == expected_modules


def test_course_material_and_graph_routes_are_owned_by_course_router() -> None:
    expected_modules = {
        ("GET", "/api/courses"): "app.api.routers.courses",
        ("POST", "/api/courses"): "app.api.routers.courses",
        ("GET", "/api/courses/{course_id}"): "app.api.routers.courses",
        ("POST", "/api/courses/{course_id}/files"): "app.api.routers.courses",
        ("GET", "/api/courses/{course_id}/files"): "app.api.routers.courses",
        ("DELETE", "/api/courses/{course_id}/files/{material_id}"): (
            "app.api.routers.courses"
        ),
        ("GET", "/api/courses/{course_id}/knowledge-graph"): (
            "app.api.routers.courses"
        ),
    }

    assert _route_endpoint_modules(set(expected_modules)) == expected_modules


def test_review_and_user_routes_are_owned_by_focused_router_modules() -> None:
    expected_modules = {
        ("GET", "/api/wrong-answers"): "app.api.routers.review",
        ("GET", "/api/wrong-answers/{wrong_id}"): "app.api.routers.review",
        ("POST", "/api/wrong-answers/{wrong_id}/redo"): "app.api.routers.review",
        ("GET", "/api/wrong-answers/{wrong_id}/hint"): "app.api.routers.review",
        ("GET", "/api/wrong-answers/{wrong_id}/solution"): "app.api.routers.review",
        ("DELETE", "/api/wrong-answers/{wrong_id}"): "app.api.routers.review",
        ("POST", "/api/wrong-answers/{wrong_id}/review"): "app.api.routers.review",
        ("GET", "/api/user/profile"): "app.api.routers.user",
        ("GET", "/api/user/stats"): "app.api.routers.user",
        ("POST", "/api/study-time"): "app.api.routers.user",
        ("DELETE", "/api/user/cache"): "app.api.routers.user",
    }

    assert _route_endpoint_modules(set(expected_modules)) == expected_modules


def test_planning_variant_and_job_routes_are_owned_by_focused_modules() -> None:
    expected_modules = {
        ("GET", "/api/courses/{course_id}/plan"): "app.api.routers.planning",
        ("GET", "/api/questions/{question_id}/variants"): "app.api.routers.variants",
        ("POST", "/api/variants/{variant_id}/submit"): "app.api.routers.variants",
        ("POST", "/api/algorithms/knowledge-extraction/jobs"): "app.api.routers.jobs",
        ("POST", "/api/algorithms/practice-planning/jobs"): "app.api.routers.jobs",
        ("POST", "/api/algorithms/variant-generation/jobs"): "app.api.routers.jobs",
        ("GET", "/api/algorithm-jobs/{job_id}"): "app.api.routers.jobs",
        ("GET", "/api/courses/{course_id}/algorithm-jobs/latest"): (
            "app.api.routers.jobs"
        ),
        ("POST", "/api/llm/questions/generate"): "app.api.routers.jobs",
        ("POST", "/api/llm/variants/{question_id}"): "app.api.routers.jobs",
        ("POST", "/api/llm/analyze/{question_id}"): "app.api.routers.jobs",
        ("POST", "/api/llm/plan/{course_id}"): "app.api.routers.jobs",
    }

    assert _route_endpoint_modules(set(expected_modules)) == expected_modules


def _route_endpoint_modules(
    selected_routes: set[tuple[str, str]],
) -> dict[tuple[str, str], str]:
    actual_modules: dict[tuple[str, str], str] = {}
    for included in app.routes:
        original_router = getattr(included, "original_router", None)
        include_context = getattr(included, "include_context", None)
        if original_router is None or include_context is None:
            continue
        for route in original_router.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in route.methods:
                key = (method, f"{include_context.prefix}{route.path}")
                if key in selected_routes:
                    actual_modules[key] = route.endpoint.__module__
    return actual_modules


def test_legacy_router_module_is_removed() -> None:
    app_root = Path(__file__).resolve().parents[2] / "app"
    assert not (app_root / "api" / "legacy.py").exists()
