"""Reglas de negocio de precipitación pluvial (RN-PLU-01, RN-PLU-02)."""


class RainfallValidationError(ValueError):
    """Error lanzado ante inconsistencia física o dimensional en eventos de lluvia."""


def validate_and_compute_rainfall_metrics(
    total_depth_mm: float,
    duration_hours: float,
    mean_intensity_mm_h: float | None = None,
) -> tuple[float, list[str]]:
    """Valida P > 0, D > 0 y consistencia I = P / D (tolerancia 1%, RN-PLU-01)."""
    if total_depth_mm <= 0.0:
        raise RainfallValidationError("La precipitación total acumulada P debe ser > 0 mm.")
    if duration_hours <= 0.0:
        raise RainfallValidationError("La duración del evento D debe ser > 0 horas.")

    computed_intensity = total_depth_mm / duration_hours
    if mean_intensity_mm_h is not None:
        rel_diff = abs(mean_intensity_mm_h - computed_intensity) / max(computed_intensity, 1e-9)
        if rel_diff > 0.01:
            raise RainfallValidationError(
                f"Inconsistencia dimensional (RN-PLU-01): I={mean_intensity_mm_h:.2f} mm/h "
                f"difiere > 1% de P/D={computed_intensity:.2f} mm/h."
            )
        intensity = mean_intensity_mm_h
    else:
        intensity = computed_intensity

    warnings: list[str] = []
    if total_depth_mm > 1000.0:
        warnings.append(
            f"Alerta de plausibilidad física: P={total_depth_mm:.1f} mm supera 1000 mm/evento."
        )

    return round(intensity, 2), warnings


def suggest_amc_condition(
    antecedent_5d_rain_mm: float,
    growing_season: bool = True,
) -> str:
    """Sugiere condición AMC según lluvia antecedente de 5 días P5 (RN-PLU-02)."""
    if growing_season:
        if antecedent_5d_rain_mm < 35.6:
            return "AMC_I"
        if antecedent_5d_rain_mm <= 53.3:
            return "AMC_II"
        return "AMC_III"

    if antecedent_5d_rain_mm < 12.7:
        return "AMC_I"
    if antecedent_5d_rain_mm <= 27.9:
        return "AMC_II"
    return "AMC_III"


def classify_intensity_category(mean_intensity_mm_h: float) -> str:
    if mean_intensity_mm_h < 5.0:
        return "BAJA"
    if mean_intensity_mm_h < 20.0:
        return "MEDIA"
    return "ALTA"
