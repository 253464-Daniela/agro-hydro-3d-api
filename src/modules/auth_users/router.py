from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from src.modules.auth_users.dependencies import get_current_user, require_roles
from src.modules.auth_users.models import AuditLog, ParcelAccess, User, UserRole
from src.modules.auth_users.schemas import (
    LoginRequest,
    ParcelAccessAssignRequest,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
)

settings = get_settings()
router = APIRouter(tags=["Autenticación y Usuarios"])


@router.post("/auth/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Inicio de sesión con JWT Access Token y cookie HttpOnly de refresco."""
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cuenta de usuario desactivada.",
        )

    access_token = create_access_token(subject=user.id, role=user.role)
    refresh_token = create_refresh_token(subject=user.id)

    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        samesite="lax",
        secure=not settings.DEBUG,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )

    db.add(
        AuditLog(
            user_id=user.id,
            action="LOGIN",
            resource_type="USER",
            resource_id=str(user.id),
        )
    )
    await db.commit()

    return TokenResponse(
        access_token=access_token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
    )


@router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    """Devuelve el perfil del usuario autenticado."""
    return current_user


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    payload: UserCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> User:
    """Crea un nuevo usuario con rol asignado (solo ADMIN)."""
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un usuario con ese correo electrónico.",
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role.value,
    )
    db.add(user)
    await db.flush()

    db.add(
        AuditLog(
            user_id=admin_user.id,
            action="CREATE_USER",
            resource_type="USER",
            resource_id=str(user.id),
            details={"role": user.role, "email": user.email},
        )
    )
    await db.commit()
    await db.refresh(user)
    return user


@router.patch("/users/{user_id}/parcels", status_code=status.HTTP_200_OK)
async def assign_parcels_to_user(
    user_id: UUID,
    payload: ParcelAccessAssignRequest,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> dict:
    """Asigna parcelas autorizadas a un usuario (RF-11.4)."""
    user_res = await db.execute(select(User).where(User.id == user_id))
    target_user = user_res.scalar_one_or_none()
    if target_user is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    assigned_count = 0
    for pid in payload.parcel_ids:
        exists_stmt = select(ParcelAccess).where(
            ParcelAccess.user_id == user_id,
            ParcelAccess.parcel_id == pid,
        )
        if (await db.execute(exists_stmt)).scalar_one_or_none() is None:
            db.add(
                ParcelAccess(
                    user_id=user_id,
                    parcel_id=pid,
                    granted_by=admin_user.id,
                )
            )
            assigned_count += 1

    await db.commit()
    return {"user_id": str(user_id), "newly_assigned": assigned_count}
