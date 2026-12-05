import json
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Point, Polygon, mapping, shape
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.modules.auth_users.dependencies import (
    get_current_user,
    require_roles,
    verify_parcel_access,
)
from src.modules.auth_users.models import ParcelAccess, User, UserRole
from src.modules.parcels_agro.file_parsers import parse_elevation_points_file
from src.modules.parcels_agro.geo_rules import (
    CN_II_TABLE,
    GeospatialValidationError,
    lookup_base_cn_ii,
    validate_and_measure_parcel,
    validate_coordinate,
)
from src.modules.parcels_agro.models import (
    ElevationPoint,
    Parcel,
    ParcelSnapshot,
    SoilCoverZone,
)
from src.modules.parcels_agro.schemas import (
    ElevationPointResponse,
    ElevationPointsImportRequest,
    LandUnitZoneResponse,
    LandUnitsUpdateRequest,
    ParcelCreateRequest,
    ParcelResponse,
    ParcelSnapshotResponse,
    ParcelUpdateRequest,
)

settings = get_settings()
router = APIRouter(prefix="/parcels", tags=["Parcelas y Agronomía"])


def _parcel_to_response(parcel: Parcel) -> ParcelResponse:
    geom_dict = mapping(to_shape(parcel.boundary_geom))
    return ParcelResponse(
        id=parcel.id,
        code=parcel.code,
        name=parcel.name,
        description=parcel.description,
        utm_epsg=parcel.utm_epsg,
        area_m2=parcel.area_m2,
        area_ha=parcel.area_ha,
        perimeter_m=parcel.perimeter_m,
        boundary_geojson=geom_dict,
        created_at=parcel.created_at,
        updated_at=parcel.updated_at,
    )


@router.post("", response_model=ParcelResponse, status_code=status.HTTP_201_CREATED)
async def create_parcel(
    payload: ParcelCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.AGRO_TECH)),
) -> ParcelResponse:
    """Crea una parcela validando polígono OGC y calculando métricas en UTM local."""
    existing = await db.execute(select(Parcel).where(Parcel.code == payload.code))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una parcela con el código '{payload.code}'.",
        )

    try:
        metrics = validate_and_measure_parcel(
            payload.boundary_geojson,
            min_area_m2=settings.MIN_PARCEL_AREA_M2,
            max_area_ha=settings.MAX_PARCEL_AREA_HA,
        )
    except GeospatialValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    parcel = Parcel(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        boundary_geom=from_shape(metrics.polygon_4326, srid=4326),
        utm_epsg=metrics.utm_epsg,
        area_m2=metrics.area_m2,
        area_ha=metrics.area_ha,
        perimeter_m=metrics.perimeter_m,
        created_by=current_user.id,
    )
    db.add(parcel)
    await db.flush()

    if current_user.role == UserRole.AGRO_TECH.value:
        db.add(
            ParcelAccess(
                user_id=current_user.id,
                parcel_id=parcel.id,
                granted_by=current_user.id,
            )
        )

    await db.commit()
    await db.refresh(parcel)
    return _parcel_to_response(parcel)


@router.get("", response_model=list[ParcelResponse])
async def list_parcels(
    q: str | None = Query(default=None, description="Buscar por código o nombre"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ParcelResponse]:
    """Lista y filtra las parcelas autorizadas para el usuario actual (ParcelScopeGuard)."""
    if current_user.role in {UserRole.ADMIN.value, UserRole.HYDRO_ANALYST.value}:
        stmt = select(Parcel)
    else:
        stmt = (
            select(Parcel)
            .join(ParcelAccess, ParcelAccess.parcel_id == Parcel.id)
            .where(ParcelAccess.user_id == current_user.id)
        )
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(Parcel.name.ilike(pattern), Parcel.code.ilike(pattern)))
    stmt = stmt.order_by(Parcel.created_at.desc())
    result = await db.execute(stmt)
    return [_parcel_to_response(p) for p in result.scalars().all()]


@router.get("/agronomy/cn-catalog")
async def get_cn_catalog(
    _current_user: User = Depends(get_current_user),
) -> list[dict]:
    """Devuelve el catálogo normativo USDA-NRCS TR-55 de CN_II (RN-AGR-03)."""
    return [
        {
            "land_use_type": land_use,
            "practice": practice,
            "hydrologic_condition": cond,
            "cn_a": vals[0],
            "cn_b": vals[1],
            "cn_c": vals[2],
            "cn_d": vals[3],
        }
        for (land_use, practice, cond), vals in CN_II_TABLE.items()
    ]


@router.patch("/{parcel_id}", response_model=ParcelResponse)
async def update_parcel(
    parcel_id: UUID,
    payload: ParcelUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.AGRO_TECH)),
) -> ParcelResponse:
    """Actualiza metadatos o polígono de una parcela recalculando métricas UTM (RF-01.5)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    parcel = res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    if payload.name is not None:
        parcel.name = payload.name
    if payload.description is not None:
        parcel.description = payload.description
    if payload.boundary_geojson is not None:
        try:
            metrics = validate_and_measure_parcel(
                payload.boundary_geojson,
                min_area_m2=settings.MIN_PARCEL_AREA_M2,
                max_area_ha=settings.MAX_PARCEL_AREA_HA,
            )
        except GeospatialValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        parcel.boundary_geom = from_shape(metrics.polygon_4326, srid=4326)
        parcel.utm_epsg = metrics.utm_epsg
        parcel.area_m2 = metrics.area_m2
        parcel.area_ha = metrics.area_ha
        parcel.perimeter_m = metrics.perimeter_m

    await db.commit()
    await db.refresh(parcel)
    return _parcel_to_response(parcel)


@router.delete("/{parcel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_parcel(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.AGRO_TECH)),
) -> None:
    """Elimina una parcela y sus datos asociados (RF-01.5)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    parcel = res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")
    await db.delete(parcel)
    await db.commit()


@router.get("/{parcel_id}", response_model=ParcelResponse)
async def get_parcel(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ParcelResponse:
    """Obtiene el detalle de una parcela verificando acceso."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    parcel = res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")
    return _parcel_to_response(parcel)


@router.post("/{parcel_id}/points/import", status_code=status.HTTP_201_CREATED)
async def import_elevation_points(
    parcel_id: UUID,
    payload: ElevationPointsImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.AGRO_TECH, UserRole.HYDRO_ANALYST)
    ),
) -> dict:
    """Importa puntos topográficos (lat, lon, m.s.n.m.) validando RN-GEO-01."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    if res.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    inserted = 0
    for pt in payload.points:
        try:
            validate_coordinate(pt.lon, pt.lat, pt.elevation_msnm)
        except GeospatialValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        point_3d = Point(pt.lon, pt.lat, pt.elevation_msnm)
        db.add(
            ElevationPoint(
                parcel_id=parcel_id,
                point_geom=from_shape(point_3d, srid=4326),
                elevation_msnm=pt.elevation_msnm,
                source=pt.source,
            )
        )
        inserted += 1

    await db.commit()
    return {"parcel_id": str(parcel_id), "imported_points": inserted}


@router.post("/{parcel_id}/points/import-file", status_code=status.HTTP_201_CREATED)
async def import_elevation_points_file(
    parcel_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.AGRO_TECH, UserRole.HYDRO_ANALYST)
    ),
) -> dict:
    """Importa lote masivo de puntos GPS desde CSV, Excel (.xlsx) o GeoJSON (RF-01.3)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    if res.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    content = await file.read()
    try:
        valid_points, row_errors = parse_elevation_points_file(file.filename or "points.csv", content)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    for pt in valid_points:
        point_3d = Point(pt["lon"], pt["lat"], pt["elevation_msnm"])
        db.add(
            ElevationPoint(
                parcel_id=parcel_id,
                point_geom=from_shape(point_3d, srid=4326),
                elevation_msnm=pt["elevation_msnm"],
                source=pt["source"],
            )
        )

    await db.commit()
    return {
        "parcel_id": str(parcel_id),
        "imported_points": len(valid_points),
        "rejected_rows": len(row_errors),
        "errors": row_errors[:20],
    }


@router.get("/{parcel_id}/points", response_model=list[ElevationPointResponse])
async def list_elevation_points(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ElevationPointResponse]:
    """Devuelve los puntos topográficos de la parcela para visualizarlos en el mapa (RF-01.4)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(
        select(ElevationPoint).where(ElevationPoint.parcel_id == parcel_id)
    )
    out = []
    for p in res.scalars().all():
        geom = to_shape(p.point_geom)
        out.append(
            ElevationPointResponse(
                id=p.id,
                lat=geom.y,
                lon=geom.x,
                elevation_msnm=p.elevation_msnm,
                source=p.source,
            )
        )
    return out


@router.get("/{parcel_id}/land-units", response_model=list[LandUnitZoneResponse])
async def list_land_units(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[SoilCoverZone]:
    """Lista las unidades edáficas/cultivos actuales de la parcela (RF-03)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(SoilCoverZone).where(SoilCoverZone.parcel_id == parcel_id))
    return list(res.scalars().all())


@router.put("/{parcel_id}/land-units", response_model=ParcelSnapshotResponse)
async def update_land_units(
    parcel_id: UUID,
    payload: LandUnitsUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.AGRO_TECH)),
) -> ParcelSnapshot:
    """Actualiza suelo/cultivo/prácticas y crea un snapshot histórico inmutable (RN-AGR-04)."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(select(Parcel).where(Parcel.id == parcel_id))
    parcel = res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    parcel_polygon = to_shape(parcel.boundary_geom)

    # Reemplazar zonas actuales tras validar cada una
    await db.execute(delete(SoilCoverZone).where(SoilCoverZone.parcel_id == parcel_id))

    features = []
    for z in payload.zones:
        zone_poly = shape(z.zone_geojson) if z.zone_geojson else parcel_polygon
        if not isinstance(zone_poly, Polygon) or not zone_poly.is_valid:
            raise HTTPException(status_code=422, detail="Geometría de zona edáfica inválida.")

        try:
            cn_ii = (
                z.base_cn_ii
                if z.base_cn_ii is not None
                else lookup_base_cn_ii(
                    z.land_use_type, z.practice, z.hydrologic_condition, z.hydrologic_group
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        db.add(
            SoilCoverZone(
                parcel_id=parcel_id,
                zone_geom=from_shape(zone_poly, srid=4326),
                soil_type_name=z.soil_type_name,
                texture=z.texture,
                hydrologic_group=z.hydrologic_group,
                infiltration_rate_mm_h=z.infiltration_rate_mm_h,
                permeability_class=z.permeability_class,
                land_use_type=z.land_use_type,
                crop_name=z.crop_name,
                vegetal_cover_pct=z.vegetal_cover_pct,
                practice=z.practice,
                hydrologic_condition=z.hydrologic_condition,
                base_cn_ii=cn_ii,
                rational_c_coeff=z.rational_c_coeff,
                rusle_k_factor=z.rusle_k_factor,
                rusle_c_factor=z.rusle_c_factor,
                rusle_p_factor=z.rusle_p_factor,
            )
        )

        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(json.dumps(mapping(zone_poly))),
                "properties": {
                    "soil_type_name": z.soil_type_name,
                    "texture": z.texture,
                    "hydrologic_group": z.hydrologic_group,
                    "land_use_type": z.land_use_type,
                    "crop_name": z.crop_name,
                    "practice": z.practice,
                    "base_cn_ii": cn_ii,
                    "rational_c_coeff": z.rational_c_coeff,
                },
            }
        )

    max_ver_res = await db.execute(
        select(func.coalesce(func.max(ParcelSnapshot.version_number), 0)).where(
            ParcelSnapshot.parcel_id == parcel_id
        )
    )
    next_version = int(max_ver_res.scalar_one()) + 1

    snapshot = ParcelSnapshot(
        parcel_id=parcel_id,
        version_number=next_version,
        agricultural_period=payload.agricultural_period,
        frozen_zones_geojson={"type": "FeatureCollection", "features": features},
        modified_by=current_user.id,
        change_reason=payload.change_reason,
    )
    db.add(snapshot)
    await db.commit()
    await db.refresh(snapshot)
    return snapshot


@router.get("/{parcel_id}/snapshots", response_model=list[ParcelSnapshotResponse])
async def list_parcel_snapshots(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ParcelSnapshot]:
    """Lista el historial inmutable de versiones agronómicas de la parcela."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(
        select(ParcelSnapshot)
        .where(ParcelSnapshot.parcel_id == parcel_id)
        .order_by(ParcelSnapshot.version_number.desc())
    )
    return list(res.scalars().all())
