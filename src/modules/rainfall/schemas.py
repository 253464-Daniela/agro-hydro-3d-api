from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class WeatherStationCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=255)
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    elevation_msnm: float | None = Field(default=None, ge=-430.0, le=6500.0)


class WeatherStationResponse(BaseModel):
    id: UUID
    code: str
    name: str
    lat: float
    lon: float
    elevation_msnm: float | None
    is_active: bool


class RainfallEventCreateRequest(BaseModel):
    station_id: UUID | None = None
    parcel_id: UUID | None = None
    event_name: str = Field(min_length=2, max_length=255)
    data_origin: str = Field(default="SYNTHETIC_SCENARIO", pattern="^(MEASURED|SYNTHETIC_SCENARIO)$")
    total_depth_mm: float = Field(gt=0.0)
    duration_hours: float = Field(gt=0.0)
    mean_intensity_mm_h: float | None = Field(default=None, gt=0.0)
    antecedent_5d_rain_mm: float = Field(default=20.0, ge=0.0)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class RainfallEventResponse(BaseModel):
    id: UUID
    parcel_id: UUID | None
    event_name: str
    data_origin: str
    intensity_category: str
    total_depth_mm: float
    duration_hours: float
    mean_intensity_mm_h: float
    antecedent_5d_rain_mm: float
    suggested_amc: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
