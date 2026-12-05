from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class TerrainModelCreateRequest(BaseModel):
    interpolation_method: str = Field(default="IDW", pattern="^(IDW|TIN)$")
    resolution_m: float = Field(default=5.0, ge=1.0, le=50.0)
    generate_synthetic_if_empty: bool = True


class TerrainModelResponse(BaseModel):
    id: UUID
    parcel_id: UUID
    source_type: str
    resolution_m: float
    min_elevation_msnm: float
    max_elevation_msnm: float
    mean_slope_pct: float
    status: str
    is_active: bool
    warnings: list[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class TerrainHeightmapResponse(BaseModel):
    terrain_model_id: UUID
    parcel_id: UUID
    rows: int
    cols: int
    cell_size_m: float
    min_elevation_msnm: float
    max_elevation_msnm: float
    mean_slope_pct: float
    elevations: list[list[float]]
    slopes_pct: list[list[float]]
    flow_acc: list[list[int]]
    sink_depth_m: list[list[float]]
