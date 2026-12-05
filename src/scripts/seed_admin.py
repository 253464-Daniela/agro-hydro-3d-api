"""Script semilla para crear el usuario ADMIN inicial si no existe."""

import asyncio
import os

from sqlalchemy import select

from src.core.database import AsyncSessionLocal
from src.core.security import hash_password
from src.modules.auth_users.models import User, UserRole


async def seed_admin() -> None:
    admin_email = os.getenv("SEED_ADMIN_EMAIL", "admin@agrohydro.org")
    admin_password = os.getenv("SEED_ADMIN_PASSWORD", "AdminAgro2026!")
    admin_name = os.getenv("SEED_ADMIN_NAME", "Administrador AgroHydro")

    async with AsyncSessionLocal() as session:
        res = await session.execute(select(User).where(User.email == admin_email))
        existing = res.scalar_one_or_none()
        if existing is not None:
            print(f"Usuario ADMIN ya existe: {admin_email}")
            return

        admin = User(
            email=admin_email,
            password_hash=hash_password(admin_password),
            full_name=admin_name,
            role=UserRole.ADMIN.value,
            is_active=True,
        )
        session.add(admin)
        await session.commit()
        print(f"Usuario ADMIN creado exitosamente: {admin_email}")


if __name__ == "__main__":
    asyncio.run(seed_admin())
