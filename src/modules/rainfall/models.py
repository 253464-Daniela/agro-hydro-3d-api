from datetime import datetime, timezone
from uuid import UUID, uuid4

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class WeatherStation(Base):
    """Estación meteorológica asociada a registros pluviales (RF-04)."""

    __tablename__ = "weather_stations"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    location_geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326, spatial_index=True),
        nullable=False,
    )
    elevation_msnm: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RainfallEvent(Base):
    """Evento de precipitación pluvial medido o escenario sintético (RF-04)."""

    __tablename__ = "rainfall_events"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    station_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("weather_stations.id", ondelete="SET NULL"),
        nullable=True,
    )
    parcel_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_name: Mapped[str] = mapped_column(String(255), nullable=False)
    data_origin: Mapped[str] = mapped_column(String(32), nullable=False, default="SYNTHETIC_SCENARIO")
    intensity_category: Mapped[str] = mapped_column(String(32), nullable=False, default="MEDIA")
    total_depth_mm: Mapped[float] = mapped_column(Float, nullable=False)
    duration_hours: Mapped[float] = mapped_column(Float, nullable=False)
    mean_intensity_mm_h: Mapped[float] = mapped_column(Float, nullable=False)
    antecedent_5d_rain_mm: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    hyetograph_series: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
