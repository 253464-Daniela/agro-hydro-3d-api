import pytest
from shapely.geometry import Polygon

from src.modules.terrain_dem.terrain_engine import (
    TerrainProcessingError,
    build_terrain_model_from_points,
    generate_synthetic_points_for_parcel,
)


def test_terrain_engine_requires_minimum_6_points():
    poly = Polygon([(-99.135, 19.432), (-99.134, 19.432), (-99.134, 19.433), (-99.135, 19.433), (-99.135, 19.432)])
    with pytest.raises(TerrainProcessingError, match="al menos 6"):
        build_terrain_model_from_points(
            parcel_polygon_4326=poly,
            utm_epsg=32614,
            area_ha=1.15,
            points_lon_lat_z=[(-99.135, 19.432, 2240.0)] * 4,
        )


def test_terrain_engine_idw_and_d8_flow():
    poly = Polygon([(-99.135, 19.432), (-99.134, 19.432), (-99.134, 19.433), (-99.135, 19.433), (-99.135, 19.432)])
    pts = generate_synthetic_points_for_parcel(poly)
    result = build_terrain_model_from_points(
        parcel_polygon_4326=poly,
        utm_epsg=32614,
        area_ha=1.15,
        points_lon_lat_z=pts,
        method="IDW",
        resolution_m=5.0,
    )
    assert result.rows >= 12
    assert result.cols >= 12
    assert result.max_elevation_msnm > result.min_elevation_msnm
    assert result.mean_slope_pct > 0.0
    max_acc = max(max(row) for row in result.flow_acc)
    assert max_acc > 10
