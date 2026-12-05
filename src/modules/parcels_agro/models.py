from datetime import datetime, timezone
from uuid import UUID, uuid4

from geoalchemy2 import Geometry
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database import Base


class Parcel(Base):
    """Entidad principal de parcela agrícola en SRID 4326 con métricas UTM."""

    __tablename__ = "parcels"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    boundary_geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="POLYGON", srid=4326, spatial_index=True),
        nullable=False,
    )
    utm_epsg: Mapped[int] = mapped_column(Integer, nullable=False)
    area_m2: Mapped[float] = mapped_column(Float, nullable=False)
    area_ha: Mapped[float] = mapped_column(Float, nullable=False)
    perimeter_m: Mapped[float] = mapped_column(Float, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    elevation_points: Mapped[list["ElevationPoint"]] = relationship(
        back_populates="parcel",
        cascade="all, delete-orphan",
    )
    soil_cover_zones: Mapped[list["SoilCoverZone"]] = relationship(
        back_populates="parcel",
        cascade="all, delete-orphan",
    )
    snapshots: Mapped[list["ParcelSnapshot"]] = relationship(
        back_populates="parcel",
        cascade="all, delete-orphan",
        order_by="ParcelSnapshot.version_number.desc()",
    )


class ElevationPoint(Base):
    """Puntos topográficos (lat, lon, m.s.n.m.) asociados a una parcela (RF-01.3)."""

    __tablename__ = "elevation_points"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parcel_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    point_geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="POINTZ", srid=4326, dimension=3, spatial_index=True),
        nullable=False,
    )
    elevation_msnm: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="GPS_MANUAL")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    parcel: Mapped["Parcel"] = relationship(back_populates="elevation_points")


class SoilCoverZone(Base):
    """Zonificación edáfica, cultivo y prácticas agrícolas dentro de la parcela (RF-03)."""

    __tablename__ = "soil_cover_zones"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parcel_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    zone_geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="POLYGON", srid=4326, spatial_index=True),
        nullable=False,
    )
    soil_type_name: Mapped[str] = mapped_column(String(128), nullable=False)
    texture: Mapped[str] = mapped_column(String(64), nullable=False)
    hydrologic_group: Mapped[str] = mapped_column(String(1), nullable=False)  # A, B, C, D
    infiltration_rate_mm_h: Mapped[float] = mapped_column(Float, nullable=False)
    permeability_class: Mapped[str] = mapped_column(String(32), nullable=False)
    land_use_type: Mapped[str] = mapped_column(String(64), nullable=False)
    crop_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    vegetal_cover_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    practice: Mapped[str] = mapped_column(String(64), nullable=False)
    hydrologic_condition: Mapped[str] = mapped_column(String(16), nullable=False, default="BUENA")
    base_cn_ii: Mapped[int] = mapped_column(Integer, nullable=False)
    rational_c_coeff: Mapped[float] = mapped_column(Float, nullable=False)
    rusle_k_factor: Mapped[float] = mapped_column(Float, nullable=False, default=0.25)
    rusle_c_factor: Mapped[float] = mapped_column(Float, nullable=False, default=0.35)
    rusle_p_factor: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    parcel: Mapped["Parcel"] = relationship(back_populates="soil_cover_zones")


class ParcelSnapshot(Base):
    """Historial inmutable de estado edáfico y agronómico de la parcela (RN-AGR-04)."""

    __tablename__ = "parcel_snapshots"
    __table_args__ = (
        UniqueConstraint("parcel_id", "version_number", name="uq_parcel_snapshot_version"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parcel_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    agricultural_period: Mapped[str] = mapped_column(String(128), nullable=False)
    frozen_zones_geojson: Mapped[dict] = mapped_column(JSONB, nullable=False)
    modified_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    parcel: Mapped["Parcel"] = relationship(back_populates="snapshots")
