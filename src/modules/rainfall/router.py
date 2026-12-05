import io
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Point
from sqlalchemy import extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.modules.auth_users.dependencies import (
    get_current_user,
    require_roles,
    verify_parcel_access,
)
from src.modules.auth_users.models import User, UserRole
from src.modules.parcels_agro.geo_rules import GeospatialValidationError, validate_coordinate
from src.modules.rainfall.models import RainfallEvent, WeatherStation
from src.modules.rainfall.rules import (
    RainfallValidationError,
    classify_intensity_category,
    suggest_amc_condition,
    validate_and_compute_rainfall_metrics,
)
from src.modules.rainfall.schemas import (
    RainfallEventCreateRequest,
    RainfallEventResponse,
    WeatherStationCreateRequest,
    WeatherStationResponse,
)

router = APIRouter(prefix="/rainfall", tags=["Precipitación Pluvial"])


@router.post("/stations", response_model=WeatherStationResponse, status_code=status.HTTP_201_CREATED)
async def create_weather_station(
    payload: WeatherStationCreateRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_roles(UserRole.ADMIN, UserRole.AGRO_TECH, UserRole.HYDRO_ANALYST)),
) -> WeatherStationResponse:
    """Registra una estación meteorológica georreferenciada (RF-04.5)."""
    existing = await db.execute(select(WeatherStation).where(WeatherStation.code == payload.code))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail=f"Ya existe la estación '{payload.code}'.")

    try:
        validate_coordinate(payload.lon, payload.lat, payload.elevation_msnm)
    except GeospatialValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    station = WeatherStation(
        code=payload.code,
        name=payload.name,
        location_geom=from_shape(Point(payload.lon, payload.lat), srid=4326),
        elevation_msnm=payload.elevation_msnm,
    )
    db.add(station)
    await db.commit()
    await db.refresh(station)
    geom = to_shape(station.location_geom)
    return WeatherStationResponse(
        id=station.id,
        code=station.code,
        name=station.name,
        lat=geom.y,
        lon=geom.x,
        elevation_msnm=station.elevation_msnm,
        is_active=station.is_active,
    )


@router.get("/stations", response_model=list[WeatherStationResponse])
async def list_weather_stations(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[WeatherStationResponse]:
    """Lista las estaciones meteorológicas registradas (RF-04.6)."""
    res = await db.execute(select(WeatherStation).order_by(WeatherStation.name.asc()))
    out = []
    for st in res.scalars().all():
        geom = to_shape(st.location_geom)
        out.append(
            WeatherStationResponse(
                id=st.id,
                code=st.code,
                name=st.name,
                lat=geom.y,
                lon=geom.x,
                elevation_msnm=st.elevation_msnm,
                is_active=st.is_active,
            )
        )
    return out


@router.post("/events", response_model=RainfallEventResponse, status_code=status.HTTP_201_CREATED)
async def create_rainfall_event(
    payload: RainfallEventCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.AGRO_TECH, UserRole.HYDRO_ANALYST)
    ),
) -> RainfallEventResponse:
    """Registra un evento pluvial validando consistencia P-D-I (RN-PLU-01)."""
    if payload.parcel_id is not None:
        await verify_parcel_access(payload.parcel_id, current_user, db)

    try:
        intensity, _warnings = validate_and_compute_rainfall_metrics(
            total_depth_mm=payload.total_depth_mm,
            duration_hours=payload.duration_hours,
            mean_intensity_mm_h=payload.mean_intensity_mm_h,
        )
    except RainfallValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    category = classify_intensity_category(intensity)
    event = RainfallEvent(
        station_id=payload.station_id,
        parcel_id=payload.parcel_id,
        event_name=payload.event_name,
        data_origin=payload.data_origin,
        intensity_category=category,
        total_depth_mm=payload.total_depth_mm,
        duration_hours=payload.duration_hours,
        mean_intensity_mm_h=intensity,
        antecedent_5d_rain_mm=payload.antecedent_5d_rain_mm,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)

    return RainfallEventResponse(
        id=event.id,
        parcel_id=event.parcel_id,
        event_name=event.event_name,
        data_origin=event.data_origin,
        intensity_category=event.intensity_category,
        total_depth_mm=event.total_depth_mm,
        duration_hours=event.duration_hours,
        mean_intensity_mm_h=event.mean_intensity_mm_h,
        antecedent_5d_rain_mm=event.antecedent_5d_rain_mm,
        suggested_amc=suggest_amc_condition(event.antecedent_5d_rain_mm),
        created_at=event.created_at,
    )


@router.get("/events", response_model=list[RainfallEventResponse])
async def list_rainfall_events(
    parcel_id: UUID | None = None,
    year: int | None = Query(default=None, ge=1900, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    day: int | None = Query(default=None, ge=1, le=31),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RainfallEventResponse]:
    """Lista eventos de lluvia filtrables por parcela, año, mes y día (RF-04.10)."""
    ref_dt = func.coalesce(RainfallEvent.started_at, RainfallEvent.created_at)
    if parcel_id is not None:
        await verify_parcel_access(parcel_id, current_user, db)
        stmt = select(RainfallEvent).where(
            or_(RainfallEvent.parcel_id == parcel_id, RainfallEvent.parcel_id.is_(None))
        )
    else:
        stmt = select(RainfallEvent)

    if year is not None:
        stmt = stmt.where(extract("year", ref_dt) == year)
    if month is not None:
        stmt = stmt.where(extract("month", ref_dt) == month)
    if day is not None:
        stmt = stmt.where(extract("day", ref_dt) == day)

    stmt = stmt.order_by(RainfallEvent.created_at.desc())

    res = await db.execute(stmt)
    events = res.scalars().all()
    return [
        RainfallEventResponse(
            id=e.id,
            parcel_id=e.parcel_id,
            event_name=e.event_name,
            data_origin=e.data_origin,
            intensity_category=e.intensity_category,
            total_depth_mm=e.total_depth_mm,
            duration_hours=e.duration_hours,
            mean_intensity_mm_h=e.mean_intensity_mm_h,
            antecedent_5d_rain_mm=e.antecedent_5d_rain_mm,
            suggested_amc=suggest_amc_condition(e.antecedent_5d_rain_mm),
            created_at=e.created_at,
        )
        for e in events
    ]


@router.post("/import", status_code=status.HTTP_201_CREATED)
async def import_rainfall_file(
    file: UploadFile = File(...),
    parcel_id: UUID | None = Form(default=None),
    station_id: UUID | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.AGRO_TECH, UserRole.HYDRO_ANALYST)
    ),
) -> dict:
    """Importa eventos de precipitación desde CSV o Excel con detección de duplicados (RF-04.8)."""
    if parcel_id is not None:
        await verify_parcel_access(parcel_id, current_user, db)

    content = await file.read()
    lower = (file.filename or "rain.csv").lower()
    if lower.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(content))
    elif lower.endswith(".xlsx"):
        df = pd.read_excel(io.BytesIO(content))
    else:
        raise HTTPException(status_code=422, detail="Formato no soportado. Use .csv o .xlsx")

    df.columns = [str(c).strip().lower() for c in df.columns]
    if "total_depth_mm" not in df.columns or "duration_hours" not in df.columns:
        raise HTTPException(
            status_code=422,
            detail="El archivo debe incluir columnas 'total_depth_mm' y 'duration_hours'.",
        )

    inserted = 0
    duplicates = 0
    errors: list[str] = []

    for idx, row in df.iterrows():
        try:
            name = str(row.get("event_name") or f"Evento #{int(idx) + 1}")
            p_mm = float(row["total_depth_mm"])
            d_h = float(row["duration_hours"])
            p5_mm = float(row.get("antecedent_5d_rain_mm", 20.0))
            intensity, _ = validate_and_compute_rainfall_metrics(p_mm, d_h)

            dup_stmt = select(RainfallEvent).where(
                RainfallEvent.event_name == name,
                RainfallEvent.total_depth_mm == p_mm,
                RainfallEvent.duration_hours == d_h,
            )
            if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
                duplicates += 1
                continue

            db.add(
                RainfallEvent(
                    station_id=station_id,
                    parcel_id=parcel_id,
                    event_name=name,
                    data_origin="MEASURED",
                    intensity_category=classify_intensity_category(intensity),
                    total_depth_mm=p_mm,
                    duration_hours=d_h,
                    mean_intensity_mm_h=intensity,
                    antecedent_5d_rain_mm=p5_mm,
                )
            )
            inserted += 1
        except Exception as exc:
            errors.append(f"Fila {int(idx) + 2}: {exc}")

    await db.commit()
    return {
        "imported_events": inserted,
        "skipped_duplicates": duplicates,
        "rejected_rows": len(errors),
        "errors": errors[:20],
    }
