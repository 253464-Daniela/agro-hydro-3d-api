"""Motor hidrológico SCS-CN, Método Racional y Susceptibilidad TWI/SPI (RN-HID, RN-RSK)."""

import math
from dataclasses import dataclass

import numpy as np

ORIGIN_TAG_ESTIMATED = "RESULTADO ESTIMADO (MODELO MATEMÁTICO)"

RISK_LEVELS = [
    ("MUY_BAJA", 0.0, 20.0),
    ("BAJA", 20.0, 40.0),
    ("MEDIA", 40.0, 60.0),
    ("ALTA", 60.0, 80.0),
    ("MUY_ALTA", 80.0, 100.01),
]

HSG_IMPERMEABILITY_SCORE = {
    "A": 0.25,
    "B": 0.50,
    "C": 0.75,
    "D": 1.00,
}


@dataclass
class SimulationResult:
    weighted_cn: float
    estimated_infiltration_mm: float
    estimated_runoff_depth_mm: float
    estimated_runoff_volume_m3: float
    estimated_peak_flow_m3_s: float | None
    time_of_concentration_min: float | None
    runoff_grid_mm: list[list[float]]
    flood_isi_grid: list[list[float]]
    erosion_ies_grid: list[list[float]]
    flood_summary: list[dict[str, float | str]]
    erosion_summary: list[dict[str, float | str]]
    warnings: list[str]
    origin_tag: str


def adjust_cn_for_amc(cn_ii: float, amc_condition: str) -> float:
    """Ajusta CN_II a AMC_I o AMC_III usando fórmulas de Chow / Hawkins (RN-HID-01)."""
    cn_ii = max(30.0, min(100.0, cn_ii))
    if amc_condition == "AMC_I":
        return max(30.0, min(100.0, (4.2 * cn_ii) / (10.0 - 0.058 * cn_ii)))
    if amc_condition == "AMC_III":
        return max(30.0, min(100.0, (23.0 * cn_ii) / (10.0 + 0.13 * cn_ii)))
    return cn_ii


def compute_scs_cn_runoff(
    precip_mm: float,
    cn: float,
    ia_lambda: float = 0.20,
) -> tuple[float, float]:
    """Calcula lámina de escurrimiento Q (mm) e infiltración/retención F (mm) (RN-HID-02)."""
    if cn >= 99.9:
        return precip_mm, 0.0
    s_mm = (25400.0 / cn) - 254.0
    ia_mm = ia_lambda * s_mm
    if precip_mm <= ia_mm:
        return 0.0, precip_mm
    q_mm = ((precip_mm - ia_mm) ** 2) / (precip_mm - ia_mm + s_mm)
    f_mm = precip_mm - q_mm  # Cierre exacto del balance hídrico P ≡ Q + F
    return q_mm, f_mm


def compute_kirpich_tc_min(length_m: float, slope_m_m: float) -> float:
    """Tiempo de concentración de Kirpich en minutos (RN-HID-03)."""
    safe_l = max(10.0, length_m)
    safe_s = max(0.001, slope_m_m)
    return 0.01947 * (safe_l**0.77) * (safe_s**-0.385)


def _minmax_norm(arr: np.ndarray) -> np.ndarray:
    min_v = float(np.min(arr))
    max_v = float(np.max(arr))
    span = max_v - min_v
    if span <= 1e-9:
        return np.zeros_like(arr, dtype=np.float64)
    return (arr - min_v) / span


def _build_risk_levels(thresholds: list[float] | None = None) -> list[tuple[str, float, float]]:
    if not thresholds or len(thresholds) != 4:
        return RISK_LEVELS
    t1, t2, t3, t4 = sorted(max(0.0, min(100.0, float(x))) for x in thresholds)
    return [
        ("MUY_BAJA", 0.0, t1),
        ("BAJA", t1, t2),
        ("MEDIA", t2, t3),
        ("ALTA", t3, t4),
        ("MUY_ALTA", t4, 100.01),
    ]


def _summarize_risk_levels(
    index_grid: np.ndarray,
    total_area_ha: float,
    risk_thresholds: list[float] | None = None,
) -> list[dict[str, float | str]]:
    """Clasifica el índice [0..100] en 5 niveles garantizando suma == 100.0% (RN-RSK-03)."""
    levels = _build_risk_levels(risk_thresholds)
    total_cells = int(index_grid.size)
    summaries: list[dict[str, float | str]] = []
    accum_pct = 0.0

    for idx, (level, low, high) in enumerate(levels):
        if idx < len(levels) - 1:
            count = int(np.sum((index_grid >= low) & (index_grid < high)))
            pct = round((count / total_cells) * 100.0, 2)
            accum_pct += pct
        else:
            count = int(np.sum(index_grid >= low))
            pct = round(max(0.0, 100.0 - accum_pct), 2)
        area_ha = round((pct / 100.0) * total_area_ha, 4)
        summaries.append(
            {
                "level": level,
                "affected_area_ha": area_ha,
                "affected_area_pct": pct,
            }
        )
    return summaries


def run_hydrological_simulation(
    *,
    area_ha: float,
    cell_size_m: float,
    slopes_pct: list[list[float]],
    flow_acc: list[list[int]],
    sink_depth_m: list[list[float]],
    precip_mm: float,
    duration_hours: float,
    mean_intensity_mm_h: float,
    amc_condition: str = "AMC_II",
    ia_lambda: float = 0.20,
    base_cn_ii: float = 78.0,
    rational_c_coeff: float = 0.45,
    hydrologic_group: str = "B",
    rusle_k: float = 0.25,
    rusle_c: float = 0.35,
    rusle_p: float = 1.0,
    hydro_method: str = "SCS_CN_AND_RATIONAL",
    risk_thresholds: list[float] | None = None,
) -> SimulationResult:
    """Ejecuta simulación espacial SCS-CN, Método Racional y susceptibilidad TWI/SPI."""
    warnings: list[str] = []
    slopes_arr = np.array(slopes_pct, dtype=np.float64)
    flow_arr = np.array(flow_acc, dtype=np.float64)
    sinks_arr = np.array(sink_depth_m, dtype=np.float64)

    # 1. Ajuste SCS-CN por AMC (RN-HID-01 y RN-HID-02)
    cn_op = adjust_cn_for_amc(base_cn_ii, amc_condition)
    q_mm, f_mm = compute_scs_cn_runoff(precip_mm, cn_op, ia_lambda=ia_lambda)

    # Distribución espacial modulada ligeramente por pendiente local (manteniendo media exacta)
    slope_factor = 1.0 + 0.08 * (_minmax_norm(slopes_arr) - 0.5)
    runoff_grid = np.clip(q_mm * slope_factor, 0.0, precip_mm)
    if float(np.mean(runoff_grid)) > 1e-9 and q_mm > 0:
        runoff_grid = runoff_grid * (q_mm / float(np.mean(runoff_grid)))

    # Volumen total escurrido V = Q(mm) * Area(m²) * 10^-3
    area_m2 = area_ha * 10000.0
    runoff_volume_m3 = q_mm * area_m2 * 1e-3

    # 2. Método Racional y Tiempo de Concentración Kirpich (RN-HID-03)
    rows, cols = slopes_arr.shape
    diagonal_m = math.hypot(rows * cell_size_m, cols * cell_size_m)
    mean_slope_m_m = max(0.001, float(np.mean(slopes_arr)) / 100.0)
    tc_min = compute_kirpich_tc_min(diagonal_m, mean_slope_m_m)

    peak_flow: float | None = None
    if hydro_method in {"RATIONAL", "SCS_CN_AND_RATIONAL"}:
        if area_ha > 200.0:
            warnings.append(
                f"Método Racional deshabilitado (RN-HID-03): superficie {area_ha:.2f} ha > 200 ha."
            )
        else:
            if area_ha > 80.0:
                warnings.append(
                    f"Precaución (RN-HID-03): superficie {area_ha:.2f} ha entre 80 y 200 ha."
                )
            duration_min = duration_hours * 60.0
            if duration_min < tc_min:
                warnings.append(
                    f"Duración ({duration_min:.1f} min) < Tiempo de concentración Tc ({tc_min:.1f} min): "
                    "no toda la parcela aporta simultáneamente."
                )
            peak_flow = (rational_c_coeff * mean_intensity_mm_h * area_ha) / 360.0

    # 3. Susceptibilidad a Inundación: TWI + Depresiones + Flujo Acumulado + HSG (RN-RSK-01)
    tan_beta = np.maximum(slopes_arr / 100.0, 0.001)
    specific_area_a = flow_arr * cell_size_m  # m²/m
    twi = np.log(np.maximum(specific_area_a / tan_beta, 1.0))

    hsg_score = HSG_IMPERMEABILITY_SCORE.get(hydrologic_group.upper(), 0.5)
    isi_grid = 100.0 * (
        0.35 * _minmax_norm(twi)
        + 0.30 * _minmax_norm(sinks_arr)
        + 0.20 * _minmax_norm(np.log1p(flow_arr))
        + 0.15 * hsg_score
    )
    isi_grid = np.clip(isi_grid, 0.0, 100.0)

    # 4. Susceptibilidad a Erosión: SPI + LS RUSLE + K*C*P (RN-RSK-02)
    sin_beta = np.sin(np.arctan(slopes_arr / 100.0))
    spi = specific_area_a * tan_beta
    ls_factor = ((specific_area_a / 22.13) ** 0.4) * ((np.maximum(sin_beta, 0.001) / 0.0896) ** 1.3)
    erosion_raw = (0.5 * _minmax_norm(np.log1p(spi)) + 0.5 * _minmax_norm(ls_factor)) * (
        0.4 + 0.6 * min(1.0, rusle_k * rusle_c * rusle_p * 5.0)
    )
    ies_grid = np.clip(100.0 * _minmax_norm(erosion_raw), 0.0, 100.0)

    warnings.append(
        f"{ORIGIN_TAG_ESTIMATED}: Resolución DEM {cell_size_m:.1f} m, método {hydro_method}, condición {amc_condition}."
    )

    return SimulationResult(
        weighted_cn=round(cn_op, 2),
        estimated_infiltration_mm=round(f_mm, 2),
        estimated_runoff_depth_mm=round(q_mm, 2),
        estimated_runoff_volume_m3=round(runoff_volume_m3, 2),
        estimated_peak_flow_m3_s=round(peak_flow, 4) if peak_flow is not None else None,
        time_of_concentration_min=round(tc_min, 2),
        runoff_grid_mm=np.round(runoff_grid, 2).tolist(),
        flood_isi_grid=np.round(isi_grid, 1).tolist(),
        erosion_ies_grid=np.round(ies_grid, 1).tolist(),
        flood_summary=_summarize_risk_levels(isi_grid, area_ha, risk_thresholds),
        erosion_summary=_summarize_risk_levels(ies_grid, area_ha, risk_thresholds),
        warnings=warnings,
        origin_tag=ORIGIN_TAG_ESTIMATED,
    )
