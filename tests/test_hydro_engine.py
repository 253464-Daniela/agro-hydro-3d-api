import pytest

from src.modules.hydrology.hydro_engine import (
    adjust_cn_for_amc,
    compute_kirpich_tc_min,
    compute_scs_cn_runoff,
    run_hydrological_simulation,
)
from src.modules.rainfall.rules import (
    RainfallValidationError,
    suggest_amc_condition,
    validate_and_compute_rainfall_metrics,
)


def test_rainfall_consistency_and_amc():
    intensity, warnings = validate_and_compute_rainfall_metrics(60.0, 2.0)
    assert intensity == 30.0
    assert warnings == []

    with pytest.raises(RainfallValidationError, match="Inconsistencia"):
        validate_and_compute_rainfall_metrics(60.0, 2.0, mean_intensity_mm_h=45.0)

    assert suggest_amc_condition(10.0, growing_season=True) == "AMC_I"
    assert suggest_amc_condition(40.0, growing_season=True) == "AMC_II"
    assert suggest_amc_condition(65.0, growing_season=True) == "AMC_III"


def test_scs_cn_water_balance_and_amc():
    cn_i = adjust_cn_for_amc(78.0, "AMC_I")
    cn_iii = adjust_cn_for_amc(78.0, "AMC_III")
    assert cn_i < 78.0 < cn_iii

    precip = 80.0
    q_mm, f_mm = compute_scs_cn_runoff(precip, 78.0, ia_lambda=0.20)
    assert q_mm > 0.0
    assert f_mm > 0.0
    assert pytest.approx(q_mm + f_mm, rel=1e-6) == precip


def test_rational_method_area_limit_and_risk_sum_100():
    slopes = [[3.0, 4.0, 5.0], [2.0, 3.5, 6.0], [1.5, 2.5, 4.5]]
    flow_acc = [[1, 2, 1], [3, 6, 2], [4, 9, 1]]
    sinks = [[0.0, 0.0, 0.0], [0.0, 0.12, 0.0], [0.0, 0.0, 0.0]]

    # Parcela > 200 ha debe deshabilitar Método Racional (RN-HID-03)
    res_large = run_hydrological_simulation(
        area_ha=250.0,
        cell_size_m=5.0,
        slopes_pct=slopes,
        flow_acc=flow_acc,
        sink_depth_m=sinks,
        precip_mm=75.0,
        duration_hours=2.0,
        mean_intensity_mm_h=37.5,
    )
    assert res_large.estimated_peak_flow_m3_s is None
    assert any("deshabilitado" in w for w in res_large.warnings)

    # Suma de áreas de riesgo debe cuadrar exactamente al 100.0% (RN-RSK-03)
    flood_pct_sum = sum(float(item["affected_area_pct"]) for item in res_large.flood_summary)
    erosion_pct_sum = sum(float(item["affected_area_pct"]) for item in res_large.erosion_summary)
    assert pytest.approx(flood_pct_sum, abs=0.02) == 100.0
    assert pytest.approx(erosion_pct_sum, abs=0.02) == 100.0
    assert compute_kirpich_tc_min(150.0, 0.04) > 0.0
