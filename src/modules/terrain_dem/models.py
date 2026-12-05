from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class TerrainModel(Base):
    """Modelo Digital de Elevaciones (DEM) y productos topográficos derivados (RF-02, RF-05)."""

    __tablename__ = "terrain_models"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parcel_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="INTERPOLATED_IDW")
    resolution_m: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    min_elevation_msnm: Mapped[float] = mapped_column(Float, nullable=False)
    max_elevation_msnm: Mapped[float] = mapped_column(Float, nullable=False)
    mean_slope_pct: Mapped[float] = mapped_column(Float, nullable=False)
    raw_dem_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    conditioned_dem_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    slope_deg_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    slope_pct_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flow_dir_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flow_acc_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sink_depth_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mesh_3d_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="READY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    warnings: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    heightmap_cache: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
