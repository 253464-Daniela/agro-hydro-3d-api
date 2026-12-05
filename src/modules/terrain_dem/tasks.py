"""Tareas asíncronas Celery para procesamiento pesado de GeoTIFF DEM y COG (RNF-03)."""

import numpy as np
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.ops import transform
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from src.core.celery_app import celery_app
from src.core.config import get_settings
from src.core.storage import get_s3_client, upload_bytes
from src.modules.parcels_agro.models import Parcel
from src.modules.terrain_dem.drainage import extract_drainage_network_geojson
from src.modules.terrain_dem.models import TerrainModel
from src.modules.terrain_dem.raster_io import (
    array_to_cog_bytes,
    parse_and_clip_geotiff_dem,
)
from src.modules.terrain_dem.terrain_engine import (
    SINK_SIGNIFICANT_DEPTH_M,
    _compute_d8_accumulation,
    _compute_horn_slope_pct,
    _priority_flood_fill,
)

settings = get_settings()
sync_engine = create_engine(settings.DATABASE_URL_SYNC, pool_pre_ping=True)


@celery_app.task(bind=True, name="terrain_dem.process_geotiff")
def process_geotiff_dem_task(
    self,
    parcel_id: str,
    terrain_model_id: str,
    raw_s3_key: str,
) -> dict:
    """Procesa un GeoTIFF desde MinIO: recorte 200 m, Priority-Flood, D8, cauces y COG."""
    self.update_state(state="PROGRESS", meta={"progress": 15, "message": "Descargando GeoTIFF de MinIO..."})
    s3 = get_s3_client()
    obj = s3.get_object(Bucket=settings.MINIO_BUCKET_RASTERS, Key=raw_s3_key)
    geotiff_bytes = obj["Body"].read()

    with Session(sync_engine) as db:
        parcel = db.execute(select(Parcel).where(Parcel.id == parcel_id)).scalar_one()
        parcel_poly = to_shape(parcel.boundary_geom)

        self.update_state(state="PROGRESS", meta={"progress": 35, "message": "Reproyectando a UTM y recortando..."})
        clip = parse_and_clip_geotiff_dem(
            geotiff_bytes=geotiff_bytes,
            parcel_polygon_4326=parcel_poly,
            utm_epsg=parcel.utm_epsg,
        )

        self.update_state(state="PROGRESS", meta={"progress": 60, "message": "Calculando Priority-Flood, Horn y D8..."})
        dem = clip.elevations
        conditioned = _priority_flood_fill(dem)
        sink_depth = np.maximum(0.0, conditioned - dem)
        sink_depth = np.where(sink_depth >= SINK_SIGNIFICANT_DEPTH_M, sink_depth, 0.0)
        slopes_pct = _compute_horn_slope_pct(dem, clip.cell_size_m)
        flow_acc = _compute_d8_accumulation(conditioned)

        drainage_geojson = extract_drainage_network_geojson(
            conditioned_dem=conditioned,
            flow_acc=flow_acc,
            cell_size_m=clip.cell_size_m,
            minx_utm=clip.minx_utm,
            maxy_utm=clip.maxy_utm,
            utm_epsg=parcel.utm_epsg,
            area_ha=parcel.area_ha,
        )

        self.update_state(state="PROGRESS", meta={"progress": 85, "message": "Exportando capas COG a MinIO..."})
        prefix = f"parcels/{parcel_id}/terrain/{terrain_model_id}"
        cond_key = f"{prefix}/conditioned_dem.tif"
        slope_key = f"{prefix}/slope_pct.tif"
        flow_key = f"{prefix}/flow_acc.tif"

        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            cond_key,
            array_to_cog_bytes(conditioned, clip.minx_utm, clip.maxy_utm, clip.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )
        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            slope_key,
            array_to_cog_bytes(slopes_pct, clip.minx_utm, clip.maxy_utm, clip.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )
        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            flow_key,
            array_to_cog_bytes(flow_acc.astype(np.float32), clip.minx_utm, clip.maxy_utm, clip.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )

        rows, cols = dem.shape
        db.execute(
            update(TerrainModel)
            .where(TerrainModel.parcel_id == parcel.id, TerrainModel.id != terrain_model_id)
            .values(is_active=False)
        )
        db.execute(
            update(TerrainModel)
            .where(TerrainModel.id == terrain_model_id)
            .values(
                resolution_m=clip.cell_size_m,
                min_elevation_msnm=round(float(np.min(dem)), 2),
                max_elevation_msnm=round(float(np.max(dem)), 2),
                mean_slope_pct=round(float(np.mean(slopes_pct)), 2),
                conditioned_dem_s3_key=cond_key,
                slope_pct_s3_key=slope_key,
                flow_acc_s3_key=flow_key,
                status="READY",
                is_active=True,
                warnings=clip.warnings,
                heightmap_cache={
                    "rows": rows,
                    "cols": cols,
                    "cell_size_m": clip.cell_size_m,
                    "elevations": np.round(dem, 3).tolist(),
                    "slopes_pct": np.round(slopes_pct, 2).tolist(),
                    "flow_acc": flow_acc.tolist(),
                    "sink_depth_m": np.round(sink_depth, 3).tolist(),
                    "drainage_geojson": drainage_geojson,
                },
            )
        )
        db.commit()

    return {"terrain_model_id": terrain_model_id, "status": "READY"}
