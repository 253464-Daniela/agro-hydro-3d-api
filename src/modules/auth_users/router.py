import json
from datetime import datetime, timezone
from uuid import UUID

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from src.core.storage import ensure_bucket, get_s3_client, upload_bytes
from src.modules.auth_users.dependencies import get_current_user, require_roles
from src.modules.auth_users.models import AuditLog, ParcelAccess, User, UserRole
from src.modules.auth_users.schemas import (
    AuditLogResponse,
    BackupTriggerResponse,
    ChangePasswordRequest,
    LoginRequest,
    ParcelAccessAssignRequest,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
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


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh_access_token(
    refresh_token: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Emite un nuevo access_token usando la cookie HttpOnly refresh_token."""
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token no proporcionado.",
        )
    try:
        payload = decode_token(refresh_token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token inválido o expirado.",
        ) from exc

    if payload.get("type") != "refresh" or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de refresco inválido.",
        )

    res = await db.execute(select(User).where(User.id == UUID(payload["sub"])))
    user = res.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario inactivo o no encontrado.",
        )

    return TokenResponse(
        access_token=create_access_token(subject=user.id, role=user.role),
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
    )


@router.post("/auth/logout")
async def logout(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Cierra la sesión eliminando la cookie refresh_token y registrando auditoría."""
    response.delete_cookie(key="refresh_token")
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="LOGOUT",
            resource_type="USER",
            resource_id=str(current_user.id),
        )
    )
    await db.commit()
    return {"status": "ok"}


@router.post("/auth/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Permite al usuario autenticado cambiar su contraseña (RF-11.1)."""
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contraseña actual es incorrecta.",
        )
    current_user.password_hash = hash_password(payload.new_password)
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="CHANGE_PASSWORD",
            resource_type="USER",
            resource_id=str(current_user.id),
        )
    )
    await db.commit()
    return {"status": "password_updated"}


@router.get("/users", response_model=list[UserResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[User]:
    """Lista todos los usuarios del sistema (solo ADMIN)."""
    res = await db.execute(select(User).order_by(User.created_at.desc()))
    return list(res.scalars().all())


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> User:
    """Actualiza nombre, rol o estado activo de un usuario (solo ADMIN)."""
    res = await db.execute(select(User).where(User.id == user_id))
    target = res.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    changes: dict[str, object] = {}
    if payload.full_name is not None:
        target.full_name = payload.full_name
        changes["full_name"] = payload.full_name
    if payload.role is not None:
        target.role = payload.role.value
        changes["role"] = payload.role.value
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changes["is_active"] = payload.is_active

    db.add(
        AuditLog(
            user_id=admin_user.id,
            action="UPDATE_USER",
            resource_type="USER",
            resource_id=str(target.id),
            details=changes,
        )
    )
    await db.commit()
    await db.refresh(target)
    return target


@router.delete("/users/{user_id}/parcels/{parcel_id}")
async def revoke_parcel_access(
    user_id: UUID,
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> dict:
    """Revoca el acceso de un usuario a una parcela (RF-11.4)."""
    res = await db.execute(
        select(ParcelAccess).where(
            ParcelAccess.user_id == user_id,
            ParcelAccess.parcel_id == parcel_id,
        )
    )
    access = res.scalar_one_or_none()
    if access is None:
        raise HTTPException(status_code=404, detail="Asignación de parcela no encontrada.")
    await db.delete(access)
    db.add(
        AuditLog(
            user_id=admin_user.id,
            action="REVOKE_PARCEL_ACCESS",
            resource_type="PARCEL",
            resource_id=str(parcel_id),
            details={"target_user_id": str(user_id)},
        )
    )
    await db.commit()
    return {"revoked": True}


@router.get("/audit-logs", response_model=list[AuditLogResponse])
async def list_audit_logs(
    action: str | None = Query(default=None),
    user_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[AuditLog]:
    """Consulta la bitácora de auditoría filtrable (solo ADMIN, RF-11.5)."""
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action.strip().upper())
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.get("/admin/backups/status")
async def get_backups_status(
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> dict:
    """Verifica el estado del bucket de respaldos en MinIO (RF-11.7)."""
    bucket = "agrohydro-backups"
    try:
        ensure_bucket(bucket)
        client = get_s3_client()
        resp = client.list_objects_v2(Bucket=bucket, Prefix="snapshots/")
        items = [
            {
                "key": obj["Key"],
                "size_bytes": obj["Size"],
                "last_modified": obj["LastModified"].isoformat(),
            }
            for obj in sorted(
                resp.get("Contents", []),
                key=lambda x: x["LastModified"],
                reverse=True,
            )[:10]
        ]
        return {"status": "ONLINE", "bucket": bucket, "recent_backups": items}
    except Exception as exc:
        return {"status": "DEGRADED", "bucket": bucket, "error": str(exc), "recent_backups": []}


@router.post("/admin/backups/trigger", response_model=BackupTriggerResponse)
async def trigger_manual_backup(
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> BackupTriggerResponse:
    """Genera un respaldo lógico inmediato de metadatos en MinIO (RF-11.7)."""
    from src.modules.hydrology.models import Simulation
    from src.modules.parcels_agro.models import Parcel

    users_count = int((await db.execute(select(func.count()).select_from(User))).scalar_one())
    parcels_count = int((await db.execute(select(func.count()).select_from(Parcel))).scalar_one())
    sims_count = int((await db.execute(select(func.count()).select_from(Simulation))).scalar_one())

    now = datetime.now(timezone.utc)
    key = f"snapshots/agrohydro_snapshot_{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    snapshot = {
        "generated_at": now.isoformat(),
        "triggered_by": admin_user.email,
        "counts": {
            "users": users_count,
            "parcels": parcels_count,
            "simulations": sims_count,
        },
    }
    uri = upload_bytes(
        "agrohydro-backups",
        key,
        json.dumps(snapshot, indent=2).encode("utf-8"),
        "application/json",
    )
    db.add(
        AuditLog(
            user_id=admin_user.id,
            action="TRIGGER_BACKUP",
            resource_type="SYSTEM",
            resource_id=key,
            details=snapshot["counts"],
        )
    )
    await db.commit()
    return BackupTriggerResponse(
        backup_key=key,
        storage_uri=uri,
        created_at=now,
        users_count=users_count,
        parcels_count=parcels_count,
        simulations_count=sims_count,
    )
