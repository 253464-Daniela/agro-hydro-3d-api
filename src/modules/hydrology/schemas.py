from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SimulationCreateRequest(BaseModel):
    parcel_id: UUID
    terrain_model_id: UUID | None = None
    rainfall_event_id: UUID
    name: str = Field(min_length=2, max_length=255)
    hydro_method: str = Field(
        default="SCS_CN_AND_RATIONAL",
        pattern="^(SCS_CN|RATIONAL|SCS_CN_AND_RATIONAL)$",
    )
    amc_condition: str = Field(default="AMC_II", pattern="^(AMC_I|AMC_II|AMC_III)$")
    ia_lambda_ratio: float = Field(default=0.20, ge=0.05, le=0.30)
    risk_thresholds: list[float] | None = Field(
        default=None,
        min_length=4,
        max_length=4,
        description="Umbrales ascendentes [t1, t2, t3, t4] en 0..100 para clasificar 5 niveles (RF-08.6).",
    )


class RiskSummaryItem(BaseModel):
    risk_type: str
    level: str
    affected_area_ha: float
    affected_area_pct: float


class SimulationResponse(BaseModel):
    id: UUID
    parcel_id: UUID
    terrain_model_id: UUID
    rainfall_event_id: UUID
    name: str
    hydro_method: str
    amc_condition: str
    ia_lambda_ratio: float
    weighted_cn: float
    estimated_infiltration_mm: float
    estimated_runoff_depth_mm: float
    estimated_runoff_volume_m3: float
    estimated_peak_flow_m3_s: float | None
    time_of_concentration_min: float | None
    origin_tag: str
    model_warnings: list[str]
    status: str
    executed_at: datetime
    risk_summaries: list[RiskSummaryItem] = []
    grids: dict | None = None
