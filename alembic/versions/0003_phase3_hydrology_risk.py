"""Migración Fase 3: weather_stations, rainfall_events, simulations y risk_zones_summary."""

from alembic import op
import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_phase3_hydrology_risk"
down_revision = "0002_phase2_terrain_dem"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "weather_stations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "location_geom",
            geoalchemy2.types.Geometry(geometry_type="POINT", srid=4326),
            nullable=False,
        ),
        sa.Column("elevation_msnm", sa.Float(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )

    op.create_table(
        "rainfall_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("weather_stations.id", ondelete="SET NULL")),
        sa.Column("parcel_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("parcels.id", ondelete="CASCADE")),
        sa.Column("event_name", sa.String(255), nullable=False),
        sa.Column("data_origin", sa.String(32), nullable=False),
        sa.Column("intensity_category", sa.String(32), nullable=False),
        sa.Column("total_depth_mm", sa.Float(), nullable=False),
        sa.Column("duration_hours", sa.Float(), nullable=False),
        sa.Column("mean_intensity_mm_h", sa.Float(), nullable=False),
        sa.Column("antecedent_5d_rain_mm", sa.Float(), nullable=False),
        sa.Column("hyetograph_series", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "simulations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("parcel_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("parcels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("terrain_model_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("terrain_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parcel_snapshot_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("parcel_snapshots.id", ondelete="SET NULL")),
        sa.Column("rainfall_event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("rainfall_events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("hydro_method", sa.String(32), nullable=False),
        sa.Column("amc_condition", sa.String(16), nullable=False),
        sa.Column("ia_lambda_ratio", sa.Float(), nullable=False),
        sa.Column("weighted_cn", sa.Float(), nullable=False),
        sa.Column("estimated_infiltration_mm", sa.Float(), nullable=False),
        sa.Column("estimated_runoff_depth_mm", sa.Float(), nullable=False),
        sa.Column("estimated_runoff_volume_m3", sa.Float(), nullable=False),
        sa.Column("estimated_peak_flow_m3_s", sa.Float(), nullable=True),
        sa.Column("time_of_concentration_min", sa.Float(), nullable=True),
        sa.Column("has_external_inflow", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("origin_tag", sa.String(64), nullable=False),
        sa.Column("runoff_map_s3_key", sa.String(255), nullable=True),
        sa.Column("flood_risk_s3_key", sa.String(255), nullable=True),
        sa.Column("erosion_risk_s3_key", sa.String(255), nullable=True),
        sa.Column("susceptibility_thresholds", postgresql.JSONB(), nullable=False),
        sa.Column("model_warnings", postgresql.JSONB(), nullable=False),
        sa.Column("simulation_grids_cache", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("executed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_simulations_parcel_id", "simulations", ["parcel_id"])

    op.create_table(
        "risk_zones_summary",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("simulation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("risk_type", sa.String(16), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("affected_area_ha", sa.Float(), nullable=False),
        sa.Column("affected_area_pct", sa.Float(), nullable=False),
        sa.Column(
            "critical_polygons",
            geoalchemy2.types.Geometry(geometry_type="MULTIPOLYGON", srid=4326),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("risk_zones_summary")
    op.drop_index("ix_simulations_parcel_id", table_name="simulations")
    op.drop_table("simulations")
    op.drop_table("rainfall_events")
    op.drop_table("weather_stations")
