"""Lógica de comparación diferencial multi-escenario (RF-09, RN-SIM-01)."""

from dataclasses import dataclass

from src.modules.hydrology.models import Simulation


class ScenarioComparisonError(ValueError):
    """Error cuando los escenarios no son comparables según RN-SIM-01."""


@dataclass
class ComparisonRow:
    simulation_id: str
    name: str
    amc_condition: str
    weighted_cn: float
    runoff_depth_mm: float
    infiltration_mm: float
    runoff_volume_m3: float
    peak_flow_m3_s: float | None
    delta_runoff_mm: float
    delta_volume_m3: float
    delta_peak_flow_m3_s: float | None
    high_flood_area_pct: float
    high_erosion_area_pct: float


def compare_simulations(simulations: list[Simulation]) -> list[ComparisonRow]:
    """Calcula la matriz diferencial respecto al primer escenario base (RN-SIM-01)."""
    if len(simulations) < 2:
        raise ScenarioComparisonError("Se requieren al menos 2 simulaciones para comparar.")

    parcel_ids = {s.parcel_id for s in simulations}
    if len(parcel_ids) > 1:
        raise ScenarioComparisonError(
            "Comparación inválida (RN-SIM-01): todas las simulaciones deben pertenecer a la misma parcela."
        )

    baseline = simulations[0]
    rows: list[ComparisonRow] = []

    for sim in simulations:
        high_flood = sum(
            r.affected_area_pct
            for r in (sim.risk_summaries or [])
            if r.risk_type == "INUNDACION" and r.level in {"ALTA", "MUY_ALTA"}
        )
        high_erosion = sum(
            r.affected_area_pct
            for r in (sim.risk_summaries or [])
            if r.risk_type == "EROSION" and r.level in {"ALTA", "MUY_ALTA"}
        )
        delta_qp: float | None = None
        if sim.estimated_peak_flow_m3_s is not None and baseline.estimated_peak_flow_m3_s is not None:
            delta_qp = round(sim.estimated_peak_flow_m3_s - baseline.estimated_peak_flow_m3_s, 4)

        rows.append(
            ComparisonRow(
                simulation_id=str(sim.id),
                name=sim.name,
                amc_condition=sim.amc_condition,
                weighted_cn=sim.weighted_cn,
                runoff_depth_mm=sim.estimated_runoff_depth_mm,
                infiltration_mm=sim.estimated_infiltration_mm,
                runoff_volume_m3=sim.estimated_runoff_volume_m3,
                peak_flow_m3_s=sim.estimated_peak_flow_m3_s,
                delta_runoff_mm=round(
                    sim.estimated_runoff_depth_mm - baseline.estimated_runoff_depth_mm, 2
                ),
                delta_volume_m3=round(
                    sim.estimated_runoff_volume_m3 - baseline.estimated_runoff_volume_m3, 2
                ),
                delta_peak_flow_m3_s=delta_qp,
                high_flood_area_pct=round(high_flood, 2),
                high_erosion_area_pct=round(high_erosion, 2),
            )
        )
    return rows
