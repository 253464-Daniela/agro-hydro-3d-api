from uuid import UUID, uuid4

import httpx
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.ops import transform
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.core.storage import upload_bytes
from src.modules.auth_users.dependencies import (
    get_current_user,
    require_roles,
    verify_parcel_access,
)
from src.modules.auth_users.models import User, UserRole
from src.modules.parcels_agro.models import ElevationPoint, Parcel
from src.modules.terrain_dem.drainage import extract_drainage_network_geojson
from src.modules.terrain_dem.models import TerrainModel
from src.modules.terrain_dem.raster_io import array_to_cog_bytes
from src.modules.terrain_dem.schemas import (
    TerrainHeightmapResponse,
    TerrainModelCreateRequest,
    TerrainModelResponse,
)
from src.modules.terrain_dem.tasks import process_geotiff_dem_task
from src.modules.terrain_dem.terrain_engine import (
    TerrainProcessingError,
    build_terrain_model_from_points,
    generate_synthetic_points_for_parcel,
)

settings = get_settings()
router = APIRouter(tags=["Modelos Topográficos y 3D"])


@router.post(
    "/parcels/{parcel_id}/terrain-models",
    response_model=TerrainModelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_terrain_model(
    parcel_id: UUID,
    payload: TerrainModelCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.HYDRO_ANALYST, UserRole.AGRO_TECH)
    ),
) -> TerrainModel:
    """Genera un modelo topográfico DEM, pendientes, sumideros y flujo D8."""
    await verify_parcel_access(parcel_id, current_user, db)
    parcel_res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    parcel = parcel_res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    pts_res = await db.execute(
        select(ElevationPoint).where(ElevationPoint.parcel_id == parcel_id)
    )
    elev_points = pts_res.scalars().all()
    parcel_poly = to_shape(parcel.boundary_geom)

    if len(elev_points) > 0:
        pts_lon_lat_z = [
            (to_shape(p.point_geom).x, to_shape(p.point_geom).y, p.elevation_msnm)
            for p in elev_points
        ]
        extra_warnings: list[str] = []
    elif payload.generate_synthetic_if_empty:
        pts_lon_lat_z = generate_synthetic_points_for_parcel(parcel_poly)
        extra_warnings = [
            "DEM generado con relieve sintético demostrativo (sin puntos topográficos cargados)."
        ]
    else:
        raise HTTPException(
            status_code=422,
            detail="La parcela no tiene puntos de elevación cargados (RN-DEM-01).",
        )

    try:
        result = build_terrain_model_from_points(
            parcel_polygon_4326=parcel_poly,
            utm_epsg=parcel.utm_epsg,
            area_ha=parcel.area_ha,
            points_lon_lat_z=pts_lon_lat_z,
            method=payload.interpolation_method,
            resolution_m=payload.resolution_m,
        )
    except TerrainProcessingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Desactivar modelos previos de la parcela
    await db.execute(
        update(TerrainModel)
        .where(TerrainModel.parcel_id == parcel_id)
        .values(is_active=False)
    )

    # Extraer red de cauces vectoriales y exportar COG a MinIO (si MinIO está disponible)
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{parcel.utm_epsg}", always_xy=True)
    parcel_utm = transform(to_utm.transform, parcel_poly)
    pminx, _pminy, _pmaxx, pmaxy = parcel_utm.bounds
    dem_arr = np.array(result.elevations, dtype=np.float64)
    acc_arr = np.array(result.flow_acc, dtype=np.int32)
    slopes_arr = np.array(result.slopes_pct, dtype=np.float64)

    drainage_geojson = extract_drainage_network_geojson(
        conditioned_dem=dem_arr,
        flow_acc=acc_arr,
        cell_size_m=result.cell_size_m,
        minx_utm=pminx,
        maxy_utm=pmaxy,
        utm_epsg=parcel.utm_epsg,
        area_ha=parcel.area_ha,
    )

    model_id = uuid4()
    cond_key = f"parcels/{parcel_id}/terrain/{model_id}/conditioned_dem.tif"
    slope_key = f"parcels/{parcel_id}/terrain/{model_id}/slope_pct.tif"
    flow_key = f"parcels/{parcel_id}/terrain/{model_id}/flow_acc.tif"
    try:
        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            cond_key,
            array_to_cog_bytes(dem_arr, pminx, pmaxy, result.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )
        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            slope_key,
            array_to_cog_bytes(slopes_arr, pminx, pmaxy, result.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )
        upload_bytes(
            settings.MINIO_BUCKET_RASTERS,
            flow_key,
            array_to_cog_bytes(acc_arr.astype(np.float32), pminx, pmaxy, result.cell_size_m, parcel.utm_epsg),
            "image/tiff",
        )
    except Exception:
        cond_key = slope_key = flow_key = None

    model = TerrainModel(
        id=model_id,
        parcel_id=parcel_id,
        source_type=f"INTERPOLATED_{payload.interpolation_method.upper()}",
        resolution_m=result.cell_size_m,
        min_elevation_msnm=result.min_elevation_msnm,
        max_elevation_msnm=result.max_elevation_msnm,
        mean_slope_pct=result.mean_slope_pct,
        conditioned_dem_s3_key=cond_key,
        slope_pct_s3_key=slope_key,
        flow_acc_s3_key=flow_key,
        status="READY",
        is_active=True,
        warnings=extra_warnings + result.warnings,
        heightmap_cache={
            "rows": result.rows,
            "cols": result.cols,
            "cell_size_m": result.cell_size_m,
            "elevations": result.elevations,
            "slopes_pct": result.slopes_pct,
            "flow_acc": result.flow_acc,
            "sink_depth_m": result.sink_depth_m,
            "drainage_geojson": drainage_geojson,
        },
    )
    db.add(model)
    await db.commit()
    await db.refresh(model)
    return model


@router.get("/parcels/{parcel_id}/terrain-models", response_model=list[TerrainModelResponse])
async def list_terrain_models(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[TerrainModel]:
    """Lista los modelos topográficos generados para una parcela."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(
        select(TerrainModel)
        .where(TerrainModel.parcel_id == parcel_id)
        .order_by(TerrainModel.created_at.desc())
    )
    return list(res.scalars().all())


@router.get("/terrain-models/{terrain_model_id}/heightmap", response_model=TerrainHeightmapResponse)
async def get_terrain_heightmap(
    terrain_model_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TerrainHeightmapResponse:
    """Devuelve la grilla 3D de elevaciones, pendientes y acumulación D8."""
    res = await db.execute(select(TerrainModel).where(TerrainModel.id == terrain_model_id))
    model = res.scalar_one_or_none()
    if model is None:
        raise HTTPException(status_code=404, detail="Modelo de terreno no encontrado.")

    await verify_parcel_access(model.parcel_id, current_user, db)
    if not model.heightmap_cache:
        raise HTTPException(status_code=404, detail="Heightmap no disponible para este modelo.")

    hm = model.heightmap_cache
    return TerrainHeightmapResponse(
        terrain_model_id=model.id,
        parcel_id=model.parcel_id,
        rows=hm["rows"],
        cols=hm["cols"],
        cell_size_m=hm["cell_size_m"],
        min_elevation_msnm=model.min_elevation_msnm,
        max_elevation_msnm=model.max_elevation_msnm,
        mean_slope_pct=model.mean_slope_pct,
        elevations=hm["elevations"],
        slopes_pct=hm["slopes_pct"],
        flow_acc=hm["flow_acc"],
        sink_depth_m=hm["sink_depth_m"],
    )


@router.post("/parcels/{parcel_id}/terrain-models/geotiff", status_code=status.HTTP_202_ACCEPTED)
async def upload_geotiff_terrain_model(
    parcel_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.HYDRO_ANALYST, UserRole.AGRO_TECH)
    ),
) -> dict:
    """Sube un DEM GeoTIFF a MinIO y encola su procesamiento asíncrono en Celery (RNF-02, RNF-03)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    if res.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    content = await file.read()
    model_id = uuid4()
    raw_key = f"parcels/{parcel_id}/terrain/{model_id}/raw_dem.tif"
    upload_bytes(settings.MINIO_BUCKET_RASTERS, raw_key, content, "image/tiff")

    model = TerrainModel(
        id=model_id,
        parcel_id=parcel_id,
        source_type="GEOTIFF_UPLOAD",
        resolution_m=5.0,
        min_elevation_msnm=0.0,
        max_elevation_msnm=0.0,
        mean_slope_pct=0.0,
        raw_dem_s3_key=raw_key,
        status="PROCESSING",
        is_active=False,
        warnings=[],
    )
    db.add(model)
    await db.commit()

    task = process_geotiff_dem_task.delay(str(parcel_id), str(model_id), raw_key)
    return {
        "job_id": task.id,
        "terrain_model_id": str(model_id),
        "status": "PROCESSING",
    }


@router.get("/parcels/{parcel_id}/drainage-network")
async def get_parcel_drainage_network(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Devuelve la red vectorial GeoJSON de cauces naturales del DEM activo (RF-05.4)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(
        select(TerrainModel)
        .where(TerrainModel.parcel_id == parcel_id, TerrainModel.is_active.is_(True))
        .order_by(TerrainModel.created_at.desc())
        .limit(1)
    )
    model = res.scalar_one_or_none()
    if model is None or not model.heightmap_cache:
        return {"type": "FeatureCollection", "features": []}
    return model.heightmap_cache.get("drainage_geojson") or {"type": "FeatureCollection", "features": []}


@router.get("/tiles/cog/{terrain_model_id}/{layer}/{z}/{x}/{y}.png")
async def proxy_titiler_cog_tile(
    terrain_model_id: UUID,
    layer: str,
    z: int,
    x: int,
    y: int,
    colormap_name: str = Query(default="terrain"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Proxy autenticado hacia TiTiler para servir teselas XYZ coloreadas de COGs privados."""
    res = await db.execute(select(TerrainModel).where(TerrainModel.id == terrain_model_id))
    model = res.scalar_one_or_none()
    if model is None:
        raise HTTPException(status_code=404, detail="Modelo de terreno no encontrado.")
    await verify_parcel_access(model.parcel_id, current_user, db)

    layer_map = {
        "dem": model.conditioned_dem_s3_key,
        "slope": model.slope_pct_s3_key,
        "flow_acc": model.flow_acc_s3_key,
    }
    s3_key = layer_map.get(layer)
    if not s3_key:
        raise HTTPException(status_code=404, detail="Capa COG no disponible.")

    cog_url = f"s3://{settings.MINIO_BUCKET_RASTERS}/{s3_key}"
    titiler_url = f"{settings.TITILER_ENDPOINT}/cog/tiles/WebMercatorQuad/{z}/{x}/{y}.png"
    async with httpx.AsyncClient(timeout=15.0) as client:
        tile_res = await client.get(
            titiler_url,
            params={"url": cog_url, "colormap_name": colormap_name},
        )
        if tile_res.status_code != 200:
            raise HTTPException(status_code=tile_res.status_code, detail="Error generando tesela TiTiler.")
        return Response(content=tile_res.content, media_type="image/png")
