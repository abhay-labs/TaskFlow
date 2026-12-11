import secrets
import uuid
from typing import Optional
from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.exceptions import ForbiddenError
from app.core.middleware import enforce_rate_limit
from app.database.session import get_db
from app.modules.auth.dependencies import bearer_scheme, get_current_user
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserRead,
    UserSessionRead,
)
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])

REFRESH_COOKIE_NAME = "taskflow_refresh_token"
CSRF_COOKIE_NAME = "taskflow_csrf"


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: Optional[str] = None


class MessageResponse(BaseModel):
    message: str


def _set_auth_cookies(response: Response, refresh_token: str) -> None:
    settings = get_settings()
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path=f"{settings.API_V1_PREFIX}/auth",
        max_age=max_age,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=secrets.token_urlsafe(24),
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
        max_age=max_age,
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(REFRESH_COOKIE_NAME, path=f"{settings.API_V1_PREFIX}/auth")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


def _verify_cookie_csrf(
    cookie_token: Optional[str],
    csrf_cookie: Optional[str],
    csrf_header: Optional[str],
) -> None:
    if cookie_token:
        if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
            raise ForbiddenError("Invalid or missing CSRF token", code="csrf_validation_failed")


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    settings = get_settings()
    await enforce_rate_limit(f"register:{_client_ip(request)}", settings.RATE_LIMIT_REGISTER_PER_MIN)
    service = AuthService(db)
    user, access_token, refresh_token = await service.register(payload, request=request)
    _set_auth_cookies(response, refresh_token)
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    settings = get_settings()
    client_ip = _client_ip(request)
    await enforce_rate_limit(f"login_ip:{client_ip}", settings.RATE_LIMIT_LOGIN_PER_MIN * 3)
    await enforce_rate_limit(
        f"login:{client_ip}:{payload.email.strip().lower()}",
        settings.RATE_LIMIT_LOGIN_PER_MIN,
    )
    service = AuthService(db)
    user, access_token, refresh_token = await service.login(payload, request=request)
    _set_auth_cookies(response, refresh_token)
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    request: Request,
    response: Response,
    body: Optional[RefreshRequest] = None,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    csrf_cookie: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE_NAME),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    raw_token = body.refresh_token if (body and body.refresh_token) else refresh_cookie
    if not (body and body.refresh_token):
        _verify_cookie_csrf(refresh_cookie, csrf_cookie, x_csrf_token)

    settings = get_settings()
    service = AuthService(db)
    user, access_token, new_refresh = await service.refresh(raw_token, request=request)
    _set_auth_cookies(response, new_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    body: Optional[RefreshRequest] = None,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    csrf_cookie: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE_NAME),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    raw_refresh = body.refresh_token if (body and body.refresh_token) else refresh_cookie
    if not (body and body.refresh_token) and refresh_cookie:
        _verify_cookie_csrf(refresh_cookie, csrf_cookie, x_csrf_token)

    raw_access = credentials.credentials if credentials else None
    service = AuthService(db)
    await service.logout(raw_refresh, raw_access, request=request)
    _clear_auth_cookies(response)
    return MessageResponse(message="Logged out successfully")


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    service = AuthService(db)
    await service.change_password(
        current_user,
        payload.current_password,
        payload.new_password,
        request=request,
    )
    _clear_auth_cookies(response)
    return MessageResponse(message="Password updated and active sessions revoked")


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ForgotPasswordResponse:
    settings = get_settings()
    await enforce_rate_limit(
        f"forgot:{_client_ip(request)}:{payload.email.strip().lower()}",
        settings.RATE_LIMIT_FORGOT_PER_MIN,
    )
    service = AuthService(db)
    reset_token = await service.request_password_reset(payload.email, request=request)
    return ForgotPasswordResponse(
        message="If an active account exists for that email, reset instructions have been issued.",
        reset_token=reset_token,
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    service = AuthService(db)
    await service.reset_password(payload.token, payload.new_password, request=request)
    return MessageResponse(message="Password has been reset successfully")


@router.get("/sessions", response_model=list[UserSessionRead])
async def list_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[UserSessionRead]:
    service = AuthService(db)
    sessions = await service.list_sessions(current_user.id)
    return [UserSessionRead.model_validate(s) for s in sessions]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    service = AuthService(db)
    await service.revoke_session(current_user, session_id, request=request)
    return MessageResponse(message="Session revoked")


@router.get("/oidc/providers")
async def oidc_providers() -> dict:
    settings = get_settings()
    return {
        "local_password_enabled": True,
        "oidc_ready": True,
        "oidc_enabled": settings.OIDC_ENABLED,
        "provider_name": settings.OIDC_PROVIDER_NAME,
    }
