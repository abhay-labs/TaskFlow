import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db
from app.modules.auth.dependencies import get_current_user, require_superadmin
from app.modules.auth.models import User
from app.modules.auth.schemas import UserRead
from app.modules.users.schemas import (
    PaginatedUsersResponse,
    UpdateProfileRequest,
    UserOrgMembershipRead,
    UserStatusUpdateRequest,
)
from app.modules.users.service import UserService

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=UserRead)
async def get_me(current_user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(current_user)


@router.patch("/me", response_model=UserRead)
async def update_me(
    payload: UpdateProfileRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    service = UserService(db)
    user = await service.update_profile(current_user, payload, request=request)
    return UserRead.model_validate(user)


@router.get("/me/memberships", response_model=list[UserOrgMembershipRead])
async def get_my_memberships(
    request: Request,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[UserOrgMembershipRead]:
    service = UserService(db)
    return await service.list_user_memberships(request.state.access_token)


@router.get("", response_model=PaginatedUsersResponse)
async def list_users(
    q: Optional[str] = Query(default=None, max_length=120),
    is_active: Optional[bool] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedUsersResponse:
    service = UserService(db)
    items, total = await service.list_users(q=q, is_active=is_active, page=page, page_size=page_size)
    return PaginatedUsersResponse(
        items=[UserRead.model_validate(u) for u in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    service = UserService(db)
    user = await service.get_user_by_id(current_user, user_id)
    return UserRead.model_validate(user)


@router.patch("/{user_id}/status", response_model=UserRead)
async def update_user_status(
    user_id: uuid.UUID,
    payload: UserStatusUpdateRequest,
    request: Request,
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    service = UserService(db)
    user = await service.update_user_status(admin, user_id, payload.is_active, request=request)
    return UserRead.model_validate(user)
