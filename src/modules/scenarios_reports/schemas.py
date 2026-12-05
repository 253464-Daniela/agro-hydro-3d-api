from uuid import UUID

from pydantic import BaseModel, Field


class CompareSimulationsRequest(BaseModel):
    simulation_ids: list[UUID] = Field(min_length=2, max_length=10)


class ComparisonRowResponse(BaseModel):
    simulation_id: str
    name: str
    amc_condition: str
    weighted_cn: float
    runoff_depth_mm: float
    infiltration_mm: float
    runoff_volume_m3: float
    peak_flow_m3_s: float | None
    delta_runoff_mm: float
    delta_volume_m3: float
    delta_peak_flow_m3_s: float | None
    high_flood_area_pct: float
    high_erosion_area_pct: float
