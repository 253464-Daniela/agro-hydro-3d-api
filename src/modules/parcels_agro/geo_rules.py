"""Reglas de negocio geoespaciales (RN-GEO) y agronómicas (RN-AGR) para Fase 1."""

import math
from dataclasses import dataclass

from pyproj import Transformer
from shapely.geometry import Polygon, shape
from shapely.ops import transform
from shapely.validation import explain_validity


MIN_ELEVATION_MSNM = -430.0
MAX_ELEVATION_MSNM = 6500.0
MIN_PARCEL_AREA_M2 = 100.0
MAX_PARCEL_AREA_HA = 10000.0


class GeospatialValidationError(ValueError):
    """Error lanzado cuando una geometría o coordenada incumple RN-GEO."""


@dataclass(frozen=True)
class ParcelMetrics:
    """Métricas calculadas en la zona UTM local (RN-GEO-03)."""

    utm_epsg: int
    area_m2: float
    area_ha: float
    perimeter_m: float
    polygon_4326: Polygon


def validate_coordinate(lon: float, lat: float, elevation_msnm: float | None = None) -> None:
    """Valida coordenadas geográficas y elevación según RN-GEO-01."""
    if not (-90.0 <= lat <= 90.0):
        raise GeospatialValidationError(
            f"Latitud fuera de rango [-90, 90]: {lat}"
        )
    if not (-180.0 <= lon <= 180.0):
        raise GeospatialValidationError(
            f"Longitud fuera de rango [-180, 180]: {lon}"
        )
    if elevation_msnm is not None and not (
        MIN_ELEVATION_MSNM <= elevation_msnm <= MAX_ELEVATION_MSNM
    ):
        raise GeospatialValidationError(
            f"Elevación fuera de rango terrestre [{MIN_ELEVATION_MSNM}, {MAX_ELEVATION_MSNM}] m.s.n.m.: {elevation_msnm}"
        )


def compute_utm_epsg(lon: float, lat: float) -> int:
    """Calcula el código EPSG UTM local a partir de longitud y latitud (RN-GEO-03)."""
    validate_coordinate(lon, lat)
    zone = min(60, max(1, math.floor((lon + 180.0) / 6.0) + 1))
    return (32600 + zone) if lat >= 0.0 else (32700 + zone)


def validate_and_measure_parcel(
    geojson_geometry: dict,
    min_area_m2: float = MIN_PARCEL_AREA_M2,
    max_area_ha: float = MAX_PARCEL_AREA_HA,
) -> ParcelMetrics:
    """Valida polígono OGC (RN-GEO-02) y calcula área/perímetro en UTM local (RN-GEO-03)."""
    try:
        geom = shape(geojson_geometry)
    except Exception as exc:
        raise GeospatialValidationError(f"Geometría GeoJSON inválida: {exc}") from exc

    if not isinstance(geom, Polygon):
        raise GeospatialValidationError("La geometría de la parcela debe ser un Polígono (Polygon).")

    coords = list(geom.exterior.coords)
    if len(coords) < 4:
        raise GeospatialValidationError(
            "El polígono debe tener al menos 4 vértices (anillo cerrado)."
        )

    for coord in coords:
        lon, lat = coord[0], coord[1]
        validate_coordinate(lon, lat)

    if not geom.is_valid:
        reason = explain_validity(geom)
        raise GeospatialValidationError(
            f"Polígono topológicamente inválido (OGC Simple Features): {reason}"
        )

    centroid = geom.centroid
    utm_epsg = compute_utm_epsg(centroid.x, centroid.y)

    transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
    geom_utm = transform(transformer.transform, geom)

    area_m2 = float(geom_utm.area)
    area_ha = area_m2 / 10000.0
    perimeter_m = float(geom_utm.length)

    if area_m2 < min_area_m2:
        raise GeospatialValidationError(
            f"Superficie ({area_m2:.2f} m²) menor al mínimo permitido ({min_area_m2:.2f} m²)."
        )
    if area_ha > max_area_ha:
        raise GeospatialValidationError(
            f"Superficie ({area_ha:.2f} ha) excede el máximo permitido ({max_area_ha:.2f} ha)."
        )

    return ParcelMetrics(
        utm_epsg=utm_epsg,
        area_m2=round(area_m2, 2),
        area_ha=round(area_ha, 4),
        perimeter_m=round(perimeter_m, 2),
        polygon_4326=geom,
    )


# Catálogo tabular CN_II USDA-NRCS TR-55 (RN-AGR-03)
# Clave: (land_use_type, practice, hydrologic_condition) -> (A, B, C, D)
CN_II_TABLE: dict[tuple[str, str, str], tuple[int, int, int, int]] = {
    ("SUELO_DESNUDO", "SURCO_RECTO", "MALA"): (77, 86, 91, 94),
    ("SUELO_DESNUDO", "SURCO_RECTO", "BUENA"): (77, 86, 91, 94),
    ("RASTROJO", "LABRANZA_CONSERVACION", "BUENA"): (74, 83, 88, 90),
    ("CULTIVO_HILERA", "SURCO_RECTO", "MALA"): (72, 81, 88, 91),
    ("CULTIVO_HILERA", "SURCO_RECTO", "BUENA"): (67, 78, 85, 89),
    ("CULTIVO_HILERA", "CONTORNO", "MALA"): (70, 79, 84, 88),
    ("CULTIVO_HILERA", "CONTORNO", "BUENA"): (65, 75, 82, 86),
    ("CULTIVO_HILERA", "TERRAZAS", "MALA"): (66, 74, 80, 82),
    ("CULTIVO_HILERA", "TERRAZAS", "BUENA"): (62, 71, 78, 81),
    ("GRANOS_PEQUENOS", "SURCO_RECTO", "MALA"): (65, 76, 84, 88),
    ("GRANOS_PEQUENOS", "SURCO_RECTO", "BUENA"): (63, 75, 83, 87),
    ("GRANOS_PEQUENOS", "TERRAZAS", "MALA"): (61, 72, 79, 82),
    ("GRANOS_PEQUENOS", "TERRAZAS", "BUENA"): (59, 70, 78, 81),
    ("PASTIZAL", "SIN_LABRANZA", "MALA"): (68, 79, 86, 89),
    ("PASTIZAL", "SIN_LABRANZA", "BUENA"): (39, 61, 74, 80),
    ("VEGETACION_ARBOREA", "NATURAL", "BUENA"): (30, 55, 70, 77),
    ("CAMINO_TIERRA", "COMPACTADO", "MALA"): (72, 82, 87, 89),
    ("CAMINO_GRAVA", "IMPERMEABLE_PARCIAL", "MALA"): (76, 85, 89, 91),
}

HSG_INDEX = {"A": 0, "B": 1, "C": 2, "D": 3}


def lookup_base_cn_ii(
    land_use_type: str,
    practice: str,
    hydrologic_condition: str,
    hydrologic_group: str,
) -> int:
    """Obtiene CN_II base desde catálogo TR-55 (RN-AGR-03), acotado a [30, 100]."""
    hsg = hydrologic_group.upper()
    if hsg not in HSG_INDEX:
        raise ValueError(f"Grupo hidrológico inválido (debe ser A, B, C o D): {hydrologic_group}")

    key = (land_use_type.upper(), practice.upper(), hydrologic_condition.upper())
    row = CN_II_TABLE.get(key)
    if row is None:
        # Fallback razonable por uso si no hay coincidencia exacta de práctica
        for (u, _p, _c), values in CN_II_TABLE.items():
            if u == land_use_type.upper():
                row = values
                break
    if row is None:
        raise ValueError(
            f"Combinación sin CN_II definido en catálogo: {land_use_type}/{practice}/{hydrologic_condition}"
        )

    cn = row[HSG_INDEX[hsg]]
    return max(30, min(100, cn))


def suggest_hydrologic_group(infiltration_rate_mm_h: float) -> tuple[str, str]:
    """Mapea tasa de infiltración básica (mm/h) a HSG y permeabilidad según RN-AGR-02."""
    if infiltration_rate_mm_h > 7.6:
        return "A", "ALTA"
    if infiltration_rate_mm_h >= 3.8:
        return "B", "MODERADA"
    if infiltration_rate_mm_h >= 1.3:
        return "C", "BAJA"
    return "D", "MUY_BAJA"
