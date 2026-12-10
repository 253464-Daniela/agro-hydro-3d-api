from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.database import get_db
from src.modules.auth_users.dependencies import (
    get_current_user,
    require_roles,
    verify_parcel_access,
)
from src.modules.auth_users.models import User, UserRole
from src.modules.hydrology.hydro_engine import run_hydrological_simulation
from src.modules.hydrology.models import RiskZoneSummary, Simulation
from src.modules.hydrology.schemas import (
    RiskSummaryItem,
    SimulationCreateRequest,
    SimulationResponse,
)
from src.modules.parcels_agro.models import Parcel, ParcelSnapshot, SoilCoverZone
from src.modules.rainfall.models import RainfallEvent
from src.modules.terrain_dem.models import TerrainModel

router = APIRouter(tags=["Simulación Hidrológica y Riesgo"])


def _to_simulation_response(sim: Simulation, include_grids: bool = False) -> SimulationResponse:
    return SimulationResponse(
        id=sim.id,
        parcel_id=sim.parcel_id,
        terrain_model_id=sim.terrain_model_id,
        rainfall_event_id=sim.rainfall_event_id,
        name=sim.name,
        hydro_method=sim.hydro_method,
        amc_condition=sim.amc_condition,
        ia_lambda_ratio=sim.ia_lambda_ratio,
        weighted_cn=sim.weighted_cn,
        estimated_infiltration_mm=sim.estimated_infiltration_mm,
        estimated_runoff_depth_mm=sim.estimated_runoff_depth_mm,
        estimated_runoff_volume_m3=sim.estimated_runoff_volume_m3,
        estimated_peak_flow_m3_s=sim.estimated_peak_flow_m3_s,
        time_of_concentration_min=sim.time_of_concentration_min,
        origin_tag=sim.origin_tag,
        model_warnings=sim.model_warnings or [],
        status=sim.status,
        executed_at=sim.executed_at,
        risk_summaries=[
            RiskSummaryItem(
                risk_type=r.risk_type,
                level=r.level,
                affected_area_ha=r.affected_area_ha,
                affected_area_pct=r.affected_area_pct,
            )
            for r in (sim.risk_summaries or [])
        ],
        grids=sim.simulation_grids_cache if include_grids else None,
    )


@router.post("/simulations", response_model=SimulationResponse, status_code=status.HTTP_201_CREATED)
async def create_simulation(
    payload: SimulationCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.HYDRO_ANALYST)),
) -> SimulationResponse:
    """Ejecuta simulación SCS-CN / Método Racional y susceptibilidad a inundación/erosión."""
    await verify_parcel_access(payload.parcel_id, current_user, db)

    parcel_res = await db.execute(select(Parcel).where(Parcel.id == payload.parcel_id))
    parcel = parcel_res.scalar_one_or_none()
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcela no encontrada.")

    # Obtener DEM activo o especificado
    if payload.terrain_model_id is not None:
        tm_stmt = select(TerrainModel).where(
            TerrainModel.id == payload.terrain_model_id,
            TerrainModel.parcel_id == payload.parcel_id,
        )
    else:
        tm_stmt = (
            select(TerrainModel)
            .where(TerrainModel.parcel_id == payload.parcel_id, TerrainModel.is_active.is_(True))
            .order_by(TerrainModel.created_at.desc())
        )
    tm_res = await db.execute(tm_stmt)
    terrain = tm_res.scalar_one_or_none()
    if terrain is None or not terrain.heightmap_cache:
        raise HTTPException(
            status_code=422,
            detail="La parcela requiere un Modelo de Terreno (DEM) generado antes de simular.",
        )

    rain_res = await db.execute(
        select(RainfallEvent).where(RainfallEvent.id == payload.rainfall_event_id)
    )
    rainfall = rain_res.scalar_one_or_none()
    if rainfall is None:
        raise HTTPException(status_code=404, detail="Evento de lluvia no encontrado.")

    # Obtener snapshot vigente y zonas edáficas (con fallback estándar si no se han cargado zonas)
    snap_res = await db.execute(
        select(ParcelSnapshot)
        .where(ParcelSnapshot.parcel_id == payload.parcel_id)
        .order_by(ParcelSnapshot.version_number.desc())
        .limit(1)
    )
    snapshot = snap_res.scalar_one_or_none()

    zones_res = await db.execute(
        select(SoilCoverZone).where(SoilCoverZone.parcel_id == payload.parcel_id)
    )
    zones = zones_res.scalars().all()

    if zones:
        base_cn_ii = sum(z.base_cn_ii for z in zones) / len(zones)
        rational_c = sum(z.rational_c_coeff for z in zones) / len(zones)
        hsg = zones[0].hydrologic_group
        rusle_k = sum(z.rusle_k_factor for z in zones) / len(zones)
        rusle_c = sum(z.rusle_c_factor for z in zones) / len(zones)
        rusle_p = sum(z.rusle_p_factor for z in zones) / len(zones)
        zone_warnings: list[str] = []
    else:
        base_cn_ii = 78.0
        rational_c = 0.45
        hsg = "B"
        rusle_k, rusle_c, rusle_p = 0.25, 0.35, 1.0
        zone_warnings = [
            "Sin zonificación edáfica cargada: usando parámetros agrícolas de referencia (HSG B, CN_II=78, C=0.45)."
        ]

    hm = terrain.heightmap_cache
    result = run_hydrological_simulation(
        area_ha=parcel.area_ha,
        cell_size_m=hm["cell_size_m"],
        slopes_pct=hm["slopes_pct"],
        flow_acc=hm["flow_acc"],
        sink_depth_m=hm["sink_depth_m"],
        precip_mm=rainfall.total_depth_mm,
        duration_hours=rainfall.duration_hours,
        mean_intensity_mm_h=rainfall.mean_intensity_mm_h,
        amc_condition=payload.amc_condition,
        ia_lambda=payload.ia_lambda_ratio,
        base_cn_ii=base_cn_ii,
        rational_c_coeff=rational_c,
        hydrologic_group=hsg,
        rusle_k=rusle_k,
        rusle_c=rusle_c,
        rusle_p=rusle_p,
        hydro_method=payload.hydro_method,
        risk_thresholds=payload.risk_thresholds,
    )

    # RF-08.9: Detectar parcelas vecinas en buffer de 200 m que puedan aportar escurrimiento externo
    target_geom = select(Parcel.boundary_geom).where(Parcel.id == parcel.id).scalar_subquery()
    neighbors_res = await db.execute(
        select(Parcel).where(
            Parcel.id != parcel.id,
            func.ST_DWithin(
                func.ST_Transform(Parcel.boundary_geom, parcel.utm_epsg),
                func.ST_Transform(target_geom, parcel.utm_epsg),
                200.0,
            ),
        )
    )
    nearby_parcels = neighbors_res.scalars().all()
    if nearby_parcels:
        codes = ", ".join(p.code for p in nearby_parcels[:5])
        zone_warnings.append(
            f"Parcelas vecinas a <=200 m ({codes}): considerar posible escurrimiento entrante externo (RF-08.9)."
        )

    sim = Simulation(
        parcel_id=parcel.id,
        terrain_model_id=terrain.id,
        parcel_snapshot_id=snapshot.id if snapshot else None,
        rainfall_event_id=rainfall.id,
        name=payload.name,
        hydro_method=payload.hydro_method,
        amc_condition=payload.amc_condition,
        ia_lambda_ratio=payload.ia_lambda_ratio,
        weighted_cn=result.weighted_cn,
        estimated_infiltration_mm=result.estimated_infiltration_mm,
        estimated_runoff_depth_mm=result.estimated_runoff_depth_mm,
        estimated_runoff_volume_m3=result.estimated_runoff_volume_m3,
        estimated_peak_flow_m3_s=result.estimated_peak_flow_m3_s,
        time_of_concentration_min=result.time_of_concentration_min,
        origin_tag=result.origin_tag,
        susceptibility_thresholds={"MUY_BAJA": [0, 20], "BAJA": [20, 40], "MEDIA": [40, 60], "ALTA": [60, 80], "MUY_ALTA": [80, 100]},
        model_warnings=zone_warnings + result.warnings,
        simulation_grids_cache={
            "runoff_mm": result.runoff_grid_mm,
            "flood_isi": result.flood_isi_grid,
            "erosion_ies": result.erosion_ies_grid,
        },
        executed_by=current_user.id,
    )
    db.add(sim)
    await db.flush()

    for item in result.flood_summary:
        db.add(
            RiskZoneSummary(
                simulation_id=sim.id,
                risk_type="INUNDACION",
                level=str(item["level"]),
                affected_area_ha=float(item["affected_area_ha"]),
                affected_area_pct=float(item["affected_area_pct"]),
            )
        )
    for item in result.erosion_summary:
        db.add(
            RiskZoneSummary(
                simulation_id=sim.id,
                risk_type="EROSION",
                level=str(item["level"]),
                affected_area_ha=float(item["affected_area_ha"]),
                affected_area_pct=float(item["affected_area_pct"]),
            )
        )

    await db.commit()
    loaded = await db.execute(
        select(Simulation)
        .options(selectinload(Simulation.risk_summaries))
        .where(Simulation.id == sim.id)
    )
    return _to_simulation_response(loaded.scalar_one(), include_grids=True)


@router.get("/parcels/{parcel_id}/simulations", response_model=list[SimulationResponse])
async def list_parcel_simulations(
    parcel_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[SimulationResponse]:
    """Lista las simulaciones ejecutadas para una parcela."""
    await verify_parcel_access(parcel_id, current_user, db)
    res = await db.execute(
        select(Simulation)
        .options(selectinload(Simulation.risk_summaries))
        .where(Simulation.parcel_id == parcel_id)
        .order_by(Simulation.executed_at.desc())
    )
    return [_to_simulation_response(s, include_grids=False) for s in res.scalars().all()]


@router.get("/simulations/{simulation_id}", response_model=SimulationResponse)
async def get_simulation(
    simulation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SimulationResponse:
    """Obtiene el detalle completo y grillas de una simulación."""
    res = await db.execute(
        select(Simulation)
        .options(selectinload(Simulation.risk_summaries))
        .where(Simulation.id == simulation_id)
    )
    sim = res.scalar_one_or_none()
    if sim is None:
        raise HTTPException(status_code=404, detail="Simulación no encontrada.")
    await verify_parcel_access(sim.parcel_id, current_user, db)
    return _to_simulation_response(sim, include_grids=True)
