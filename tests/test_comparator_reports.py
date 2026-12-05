from uuid import uuid4

import pytest

from src.modules.hydrology.models import RiskZoneSummary, Simulation
from src.modules.parcels_agro.models import Parcel
from src.modules.scenarios_reports.comparator import (
    ScenarioComparisonError,
    compare_simulations,
)
from src.modules.scenarios_reports.report_generator import (
    build_excel_report,
    build_pdf_report,
)


def _dummy_sim(parcel_id, name: str, runoff_mm: float, volume_m3: float, qp: float) -> Simulation:
    return Simulation(
        id=uuid4(),
        parcel_id=parcel_id,
        terrain_model_id=uuid4(),
        rainfall_event_id=uuid4(),
        name=name,
        hydro_method="SCS_CN_AND_RATIONAL",
        amc_condition="AMC_II",
        ia_lambda_ratio=0.20,
        weighted_cn=78.0,
        estimated_infiltration_mm=30.0,
        estimated_runoff_depth_mm=runoff_mm,
        estimated_runoff_volume_m3=volume_m3,
        estimated_peak_flow_m3_s=qp,
        time_of_concentration_min=12.5,
        origin_tag="RESULTADO ESTIMADO (MODELO MATEMÁTICO)",
        model_warnings=["Nota técnica de prueba"],
        risk_summaries=[
            RiskZoneSummary(
                risk_type="INUNDACION",
                level="ALTA",
                affected_area_ha=0.25,
                affected_area_pct=20.0,
            ),
            RiskZoneSummary(
                risk_type="EROSION",
                level="MEDIA",
                affected_area_ha=0.40,
                affected_area_pct=32.0,
            ),
        ],
    )


def test_compare_simulations_rejects_different_parcels():
    s1 = _dummy_sim(uuid4(), "Escenario 1", 25.0, 250.0, 0.45)
    s2 = _dummy_sim(uuid4(), "Escenario 2", 40.0, 400.0, 0.72)
    with pytest.raises(ScenarioComparisonError, match="misma parcela"):
        compare_simulations([s1, s2])


def test_compare_simulations_differential_matrix():
    pid = uuid4()
    s1 = _dummy_sim(pid, "Base AMC II", 25.0, 250.0, 0.45)
    s2 = _dummy_sim(pid, "Humedo AMC III", 42.5, 425.0, 0.80)
    rows = compare_simulations([s1, s2])
    assert len(rows) == 2
    assert rows[0].delta_runoff_mm == 0.0
    assert rows[1].delta_runoff_mm == 17.5
    assert rows[1].delta_volume_m3 == 175.0
    assert rows[1].delta_peak_flow_m3_s == 0.35
    assert rows[1].high_flood_area_pct == 20.0


def test_generate_excel_and_pdf_reports():
    pid = uuid4()
    parcel = Parcel(
        id=pid,
        code="PAR-TEST",
        name="Parcela Prueba",
        utm_epsg=32614,
        area_m2=12500.0,
        area_ha=1.25,
        perimeter_m=450.0,
    )
    sim = _dummy_sim(pid, "Tormenta 70mm", 32.0, 400.0, 0.62)

    xlsx_bytes = build_excel_report(parcel, sim)
    assert xlsx_bytes[:2] == b"PK"  # Cabecera ZIP de .xlsx
    assert len(xlsx_bytes) > 1000

    pdf_bytes = build_pdf_report(parcel, sim)
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 500
