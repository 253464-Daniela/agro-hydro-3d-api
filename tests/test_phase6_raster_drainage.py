import numpy as np
from shapely.geometry import Polygon

from src.modules.terrain_dem.drainage import extract_drainage_network_geojson
from src.modules.terrain_dem.raster_io import (
    array_to_cog_bytes,
    parse_and_clip_geotiff_dem,
)
from src.modules.terrain_dem.terrain_engine import _compute_d8_accumulation


def test_cog_export_and_geotiff_clip():
    poly = Polygon([
        (-99.1355, 19.4320),
        (-99.1342, 19.4320),
        (-99.1342, 19.4331),
        (-99.1355, 19.4331),
        (-99.1355, 19.4320),
    ])
    # Crear DEM sintético UTM 14N que cubre ampliamente la parcela + 200m buffer
    minx_utm, maxy_utm, cell_size = 485000.0, 2149500.0, 20.0
    dem = np.linspace(2250.0, 2235.0, 50 * 50).reshape((50, 50))
    cog_bytes = array_to_cog_bytes(dem, minx_utm, maxy_utm, cell_size, 32614)
    assert len(cog_bytes) > 500

    clip = parse_and_clip_geotiff_dem(cog_bytes, poly, 32614, buffer_m=200.0)
    assert clip.elevations.shape[0] >= 16
    assert clip.elevations.shape[1] >= 16


def test_extract_drainage_network_geojson():
    dem = np.array([
        [100.0, 99.0, 98.0, 97.0],
        [99.5, 98.0, 96.5, 95.0],
        [99.0, 97.0, 95.0, 93.0],
        [98.5, 96.0, 94.0, 91.0],
    ])
    acc = _compute_d8_accumulation(dem)
    fc = extract_drainage_network_geojson(
        conditioned_dem=dem,
        flow_acc=acc,
        cell_size_m=10.0,
        minx_utm=485700.0,
        maxy_utm=2148900.0,
        utm_epsg=32614,
        area_ha=1.0,
    )
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) >= 1
    assert fc["features"][0]["geometry"]["type"] == "LineString"
