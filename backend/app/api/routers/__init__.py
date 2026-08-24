"""Feature-oriented HTTP routers."""

from app.api.routers.auth import public_router as auth_public_router
from app.api.routers.auth import router as auth_router
from app.api.routers.courses import router as courses_router
from app.api.routers.health import router as health_router
from app.api.routers.jobs import router as jobs_router
from app.api.routers.planning import router as planning_router
from app.api.routers.practice import router as practice_router
from app.api.routers.review import router as review_router
from app.api.routers.user import router as user_router
from app.api.routers.variants import router as variants_router

__all__ = [
    "auth_public_router",
    "auth_router",
    "courses_router",
    "health_router",
    "jobs_router",
    "planning_router",
    "practice_router",
    "review_router",
    "user_router",
    "variants_router",
]
