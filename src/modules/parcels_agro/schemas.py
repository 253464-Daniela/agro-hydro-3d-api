from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ParcelCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=255)
    description: str | None = None
    boundary_geojson: dict[str, Any]


class ParcelUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = None
    boundary_geojson: dict[str, Any] | None = None


class ParcelResponse(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    utm_epsg: int
    area_m2: float
    area_ha: float
    perimeter_m: float
    boundary_geojson: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class ElevationPointItem(BaseModel):
    lat: float
    lon: float
    elevation_msnm: float
    source: str = "GPS_MANUAL"


class ElevationPointsImportRequest(BaseModel):
    points: list[ElevationPointItem] = Field(min_length=1)


class LandUnitZoneInput(BaseModel):
    zone_geojson: dict[str, Any] | None = None  # Si es None, usa el polígono completo (RN-AGR-01)
    soil_type_name: str = Field(min_length=2, max_length=128)
    texture: str = Field(min_length=2, max_length=64)
    hydrologic_group: str = Field(pattern="^[ABCD]$")
    infiltration_rate_mm_h: float = Field(gt=0.0)
    permeability_class: str = Field(min_length=2, max_length=32)
    land_use_type: str = Field(min_length=2, max_length=64)
    crop_name: str | None = None
    vegetal_cover_pct: float = Field(ge=0.0, le=100.0)
    practice: str = Field(min_length=2, max_length=64)
    hydrologic_condition: str = Field(default="BUENA", pattern="^(BUENA|MALA)$")
    base_cn_ii: int | None = Field(default=None, ge=30, le=100)
    rational_c_coeff: float = Field(gt=0.0, le=1.0)
    rusle_k_factor: float = Field(default=0.25, ge=0.0, le=1.0)
    rusle_c_factor: float = Field(default=0.35, ge=0.0, le=1.0)
    rusle_p_factor: float = Field(default=1.0, ge=0.0, le=1.0)


class LandUnitsUpdateRequest(BaseModel):
    agricultural_period: str = Field(min_length=2, max_length=128)
    change_reason: str | None = Field(default=None, max_length=255)
    zones: list[LandUnitZoneInput] = Field(min_length=1)


class ElevationPointResponse(BaseModel):
    id: UUID
    lat: float
    lon: float
    elevation_msnm: float
    source: str


class LandUnitZoneResponse(BaseModel):
    id: UUID
    soil_type_name: str
    texture: str
    hydrologic_group: str
    infiltration_rate_mm_h: float
    permeability_class: str
    land_use_type: str
    crop_name: str | None
    vegetal_cover_pct: float
    practice: str
    hydrologic_condition: str
    base_cn_ii: int
    rational_c_coeff: float
    rusle_k_factor: float
    rusle_c_factor: float
    rusle_p_factor: float

    model_config = {"from_attributes": True}


class ParcelSnapshotResponse(BaseModel):
    id: UUID
    parcel_id: UUID
    version_number: int
    agricultural_period: str
    change_reason: str | None
    frozen_zones_geojson: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}
