from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración global de la aplicación cargada desde variables de entorno."""

    APP_NAME: str = "AgroHydro 3D API"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = False

    # Base de datos PostGIS
    DATABASE_URL: str = (
        "postgresql+asyncpg://agrohydro:agrohydro_dev_password@localhost:5432/agrohydro_db"
    )
    DATABASE_URL_SYNC: str = (
        "postgresql+psycopg://agrohydro:agrohydro_dev_password@localhost:5432/agrohydro_db"
    )

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"

    # MinIO / S3
    MINIO_ENDPOINT: str = "http://localhost:9000"
    MINIO_ROOT_USER: str = "agrohydro_minio"
    MINIO_ROOT_PASSWORD: str = "agrohydro_minio_secret"
    MINIO_BUCKET_RASTERS: str = "agrohydro-rasters"
    MINIO_BUCKET_REPORTS: str = "agrohydro-reports"

    # TiTiler
    TITILER_ENDPOINT: str = "http://localhost:8081"

    # Seguridad JWT
    JWT_SECRET_KEY: str = "dev_super_secret_key_change_in_production_32chars_min"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # CORS
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Reglas geográficas configurables (RN-GEO-02)
    MAX_PARCEL_AREA_HA: float = 10000.0
    MIN_PARCEL_AREA_M2: float = 100.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
