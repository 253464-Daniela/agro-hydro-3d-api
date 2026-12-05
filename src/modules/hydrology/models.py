from datetime import datetime, timezone
from uuid import UUID, uuid4

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database import Base


class Simulation(Base):
    """Simulación hidrológica SCS-CN / Racional y evaluación de susceptibilidad (RF-06, RF-08)."""

    __tablename__ = "simulations"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parcel_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    terrain_model_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("terrain_models.id", ondelete="CASCADE"),
        nullable=False,
    )
    parcel_snapshot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parcel_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    rainfall_event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rainfall_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    hydro_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default="SCS_CN_AND_RATIONAL"
    )
    amc_condition: Mapped[str] = mapped_column(String(16), nullable=False, default="AMC_II")
    ia_lambda_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    weighted_cn: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_infiltration_mm: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_runoff_depth_mm: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_runoff_volume_m3: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_peak_flow_m3_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_of_concentration_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_external_inflow: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    origin_tag: Mapped[str] = mapped_column(
        String(64), nullable=False, default="RESULTADO ESTIMADO (MODELO MATEMÁTICO)"
    )
    runoff_map_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flood_risk_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    erosion_risk_s3_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    susceptibility_thresholds: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    model_warnings: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    simulation_grids_cache: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="COMPLETED")
    executed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    risk_summaries: Mapped[list["RiskZoneSummary"]] = relationship(
        back_populates="simulation",
        cascade="all, delete-orphan",
    )


class RiskZoneSummary(Base):
    """Resumen cuantitativo de superficie afectada por nivel de riesgo (RN-RSK-03)."""

    __tablename__ = "risk_zones_summary"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    simulation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("simulations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    risk_type: Mapped[str] = mapped_column(String(16), nullable=False)  # INUNDACION | EROSION
    level: Mapped[str] = mapped_column(
        String(16), nullable=False
    )  # MUY_BAJA | BAJA | MEDIA | ALTA | MUY_ALTA
    affected_area_ha: Mapped[float] = mapped_column(Float, nullable=False)
    affected_area_pct: Mapped[float] = mapped_column(Float, nullable=False)
    critical_polygons: Mapped[object | None] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=4326),
        nullable=True,
    )

    simulation: Mapped["Simulation"] = relationship(back_populates="risk_summaries")
