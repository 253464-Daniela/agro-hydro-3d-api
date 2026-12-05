from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from src.core.config import get_settings
from src.core.database import Base

# Importar todos los modelos para autogenerate
from src.modules.auth_users.models import AuditLog, ParcelAccess, User  # noqa: F401
from src.modules.hydrology.models import RiskZoneSummary, Simulation  # noqa: F401
from src.modules.parcels_agro.models import (  # noqa: F401
    ElevationPoint,
    Parcel,
    ParcelSnapshot,
    SoilCoverZone,
)
from src.modules.rainfall.models import RainfallEvent, WeatherStation  # noqa: F401
from src.modules.scenarios_reports.models import GeneratedReport  # noqa: F401
from src.modules.terrain_dem.models import TerrainModel  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL_SYNC)

target_metadata = Base.metadata


def include_object(object, name, type_, reflected, compare_to):
    # Ignorar tablas internas de PostGIS/TIGER
    if type_ == "table" and name in {"spatial_ref_sys"}:
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
