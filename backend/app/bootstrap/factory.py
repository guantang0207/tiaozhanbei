from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.algorithms.provider import configure_algorithms
from app.api import dependencies as api_dependencies
from app.api.errors import install_exception_handlers
from app.api.routers import (
    auth_public_router,
    auth_router,
    courses_router,
    health_router,
    jobs_router,
    planning_router,
    practice_router,
    review_router,
    user_router,
    variants_router,
)
from app.bootstrap import container
from app.core.config import get_settings
from app.core.database import SessionLocal, initialize_database
from app.core.http import reset_request_id, sanitize_request_id, set_request_id
from app.core.storage import cleanup_material_storage


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    initialize_database()
    configure_algorithms()
    with SessionLocal() as db:
        cleanup_material_storage(db, settings)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health_router, prefix=settings.api_prefix)
    application.include_router(auth_public_router, prefix=settings.api_prefix)
    application.include_router(auth_router, prefix=settings.api_prefix)
    application.include_router(courses_router, prefix=settings.api_prefix)
    application.include_router(practice_router, prefix=settings.api_prefix)
    application.include_router(review_router, prefix=settings.api_prefix)
    application.include_router(user_router, prefix=settings.api_prefix)
    application.include_router(planning_router, prefix=settings.api_prefix)
    application.include_router(variants_router, prefix=settings.api_prefix)
    application.include_router(jobs_router, prefix=settings.api_prefix)
    application.dependency_overrides[api_dependencies.get_auth_service] = (
        container.get_auth_service
    )
    application.dependency_overrides[api_dependencies.get_health_service] = (
        container.get_health_service
    )
    application.dependency_overrides[api_dependencies.get_course_service] = (
        container.get_course_service
    )
    application.dependency_overrides[api_dependencies.get_review_service] = (
        container.get_review_service
    )
    application.dependency_overrides[api_dependencies.get_user_service] = (
        container.get_user_service
    )
    application.dependency_overrides[api_dependencies.get_planning_service] = (
        container.get_planning_service
    )
    application.dependency_overrides[api_dependencies.get_variant_service] = (
        container.get_variant_service
    )
    application.dependency_overrides[api_dependencies.get_job_service] = (
        container.get_job_service
    )
    application.dependency_overrides[api_dependencies.get_practice_service] = (
        container.get_practice_service
    )
    application.dependency_overrides[api_dependencies.get_practice_route_context] = (
        container.get_practice_route_context
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        request_id = sanitize_request_id(
            request.headers.get("x-request-id"),
            max_length=settings.request_id_max_length,
        )
        request.state.request_id = request_id
        token = set_request_id(request_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            reset_request_id(token)

    install_exception_handlers(application)
    return application
