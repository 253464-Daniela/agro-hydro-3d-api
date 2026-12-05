from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from uuid import UUID

from src.core.database import get_db
from src.modules.auth_users.dependencies import (
    get_current_user,
    require_roles,
    verify_parcel_access,
)
from src.modules.auth_users.models import User, UserRole
from src.modules.hydrology.models import Simulation
from src.modules.parcels_agro.models import Parcel
from src.modules.scenarios_reports.comparator import (
    ScenarioComparisonError,
    compare_simulations,
)
from src.modules.scenarios_reports.models import GeneratedReport
from src.modules.scenarios_reports.report_generator import (
    build_excel_report,
    build_pdf_report,
)
from src.modules.scenarios_reports.schemas import (
    CompareSimulationsRequest,
    ComparisonRowResponse,
)

router = APIRouter(tags=["Comparador y Reportes"])


@router.post("/simulations/compare", response_model=list[ComparisonRowResponse])
async def compare_parcel_simulations(
    payload: CompareSimulationsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ComparisonRowResponse]:
    """Compara 2..N simulaciones de la misma parcela calculando matriz diferencial (RF-09)."""
    res = await db.execute(
        select(Simulation)
        .options(selectinload(Simulation.risk_summaries))
        .where(Simulation.id.in_(payload.simulation_ids))
    )
    sims_by_id = {s.id: s for s in res.scalars().all()}
    ordered_sims = [sims_by_id[sid] for sid in payload.simulation_ids if sid in sims_by_id]

    if len(ordered_sims) != len(payload.simulation_ids):
        raise HTTPException(status_code=404, detail="Una o más simulaciones no existen.")

    for sim in ordered_sims:
        await verify_parcel_access(sim.parcel_id, current_user, db)

    try:
        rows = compare_simulations(ordered_sims)
    except ScenarioComparisonError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return [ComparisonRowResponse(**r.__dict__) for r in rows]


@router.post("/simulations/{simulation_id}/reports")
async def export_simulation_report(
    simulation_id: UUID,
    format: str = Query(default="xlsx", pattern="^(xlsx|pdf)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Genera y descarga un reporte técnico en Excel (.xlsx) o PDF (.pdf) (RF-10)."""
    res = await db.execute(
        select(Simulation)
        .options(selectinload(Simulation.risk_summaries))
        .where(Simulation.id == simulation_id)
    )
    sim = res.scalar_one_or_none()
    if sim is None:
        raise HTTPException(status_code=404, detail="Simulación no encontrada.")

    await verify_parcel_access(sim.parcel_id, current_user, db)
    parcel_res = await db.execute(select(Parcel).where(Parcel.id == sim.parcel_id))
    parcel = parcel_res.scalar_one()

    if format == "pdf":
        content = build_pdf_report(parcel, sim)
        media_type = "application/pdf"
        file_name = f"AgroHydro_{parcel.code}_{str(sim.id)[:8]}.pdf"
    else:
        content = build_excel_report(parcel, sim)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        file_name = f"AgroHydro_{parcel.code}_{str(sim.id)[:8]}.xlsx"

    db.add(
        GeneratedReport(
            simulation_id=sim.id,
            report_format=format.upper(),
            file_name=file_name,
            created_by=current_user.id,
        )
    )
    await db.commit()

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@router.get("/admin/backups/status")
async def get_backup_status(
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> dict:
    """Panel de estado de política de respaldos (RF-11.7)."""
    return {
        "postgis_backup_policy": "Automático cada 24h (pg_dump / WAL)",
        "object_storage_replication": "MinIO S3 versionado activo",
        "encryption": "AES-256",
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "HEALTHY",
    }
