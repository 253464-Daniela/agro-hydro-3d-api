from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from src.modules.auth_users.dependencies import require_roles
from src.modules.auth_users.models import UserRole


def test_argon2_password_hash_and_verify():
    hashed = hash_password("AgroSecure2026!")
    assert hashed != "AgroSecure2026!"
    assert verify_password("AgroSecure2026!", hashed) is True
    assert verify_password("WrongPassword123", hashed) is False


def test_access_and_refresh_jwt_claims():
    uid = uuid4()
    acc = create_access_token(subject=uid, role=UserRole.ADMIN.value)
    ref = create_refresh_token(subject=uid)

    acc_claims = decode_token(acc)
    ref_claims = decode_token(ref)

    assert acc_claims["sub"] == str(uid)
    assert acc_claims["role"] == "ADMIN"
    assert acc_claims["type"] == "access"
    assert ref_claims["sub"] == str(uid)
    assert ref_claims["type"] == "refresh"


@pytest.mark.asyncio
async def test_require_roles_enforces_admin_rbac():
    checker = require_roles(UserRole.ADMIN)
    viewer = SimpleNamespace(role=UserRole.VIEWER.value)
    admin = SimpleNamespace(role=UserRole.ADMIN.value)

    with pytest.raises(HTTPException) as exc:
        await checker(current_user=viewer)
    assert exc.value.status_code == 403

    res = await checker(current_user=admin)
    assert res is admin
