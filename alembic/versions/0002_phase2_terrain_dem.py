"""Migración Fase 2: tabla terrain_models para DEM, pendientes, sumideros y D8."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_phase2_terrain_dem"
down_revision = "0001_initial_phase1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "terrain_models",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "parcel_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("parcels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("resolution_m", sa.Float(), nullable=False),
        sa.Column("min_elevation_msnm", sa.Float(), nullable=False),
        sa.Column("max_elevation_msnm", sa.Float(), nullable=False),
        sa.Column("mean_slope_pct", sa.Float(), nullable=False),
        sa.Column("raw_dem_s3_key", sa.String(255), nullable=True),
        sa.Column("conditioned_dem_s3_key", sa.String(255), nullable=True),
        sa.Column("slope_deg_s3_key", sa.String(255), nullable=True),
        sa.Column("slope_pct_s3_key", sa.String(255), nullable=True),
        sa.Column("flow_dir_s3_key", sa.String(255), nullable=True),
        sa.Column("flow_acc_s3_key", sa.String(255), nullable=True),
        sa.Column("sink_depth_s3_key", sa.String(255), nullable=True),
        sa.Column("mesh_3d_s3_key", sa.String(255), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("warnings", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("heightmap_cache", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_terrain_models_parcel_id", "terrain_models", ["parcel_id"])


def downgrade() -> None:
    op.drop_index("ix_terrain_models_parcel_id", table_name="terrain_models")
    op.drop_table("terrain_models")
