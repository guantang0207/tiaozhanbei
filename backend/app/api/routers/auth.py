from fastapi import APIRouter, Depends, Request, Response, status

from app.application.auth.services import (
    AuthApplicationService,
    LoginCommand,
    RegisterCommand,
)
from app.api.dependencies import get_auth_service
from app.core.auth import optional_session, require_session
from app.core.http import ApiJSONResponse
from app.ports.auth import AuthUser
from app.schemas import LoginRequest, RegisterRequest


public_router = APIRouter(default_response_class=ApiJSONResponse)
router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@public_router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    service: AuthApplicationService = Depends(get_auth_service),
) -> dict:
    return service.register(
        RegisterCommand(
            name=payload.name,
            email=payload.email,
            password=payload.password,
        ),
        response,
    )


@public_router.post("/auth/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: AuthApplicationService = Depends(get_auth_service),
) -> dict:
    source_ip = request.client.host if request.client is not None else "unknown"
    return service.login(
        LoginCommand(email=payload.email, password=payload.password),
        source_ip,
        response,
    )


@public_router.get("/auth/session")
def auth_session(
    user=Depends(optional_session),
    service: AuthApplicationService = Depends(get_auth_service),
) -> dict | None:
    auth_user = (
        None
        if user is None
        else AuthUser(id=user.id, name=user.name, email=user.email or "")
    )
    return service.session(auth_user)


@router.post("/auth/logout")
def logout(
    response: Response,
    service: AuthApplicationService = Depends(get_auth_service),
) -> dict:
    return service.logout(response)
