"""Parsers de archivos CSV, Excel (.xlsx) y GeoJSON para puntos GPS y eventos de lluvia."""

import io
import json
from typing import Any

import pandas as pd

from src.modules.parcels_agro.geo_rules import GeospatialValidationError, validate_coordinate


def parse_elevation_points_file(filename: str, content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Extrae puntos (lat, lon, elevation_msnm, source) desde CSV, XLSX o GeoJSON."""
    lower = filename.lower()
    valid_points: list[dict[str, Any]] = []
    errors: list[str] = []

    if lower.endswith(".geojson") or lower.endswith(".json"):
        data = json.loads(content.decode("utf-8"))
        features = data.get("features", [])
        for idx, feat in enumerate(features, start=1):
            geom = feat.get("geometry") or {}
            props = feat.get("properties") or {}
            coords = geom.get("coordinates") or []
            if geom.get("type") != "Point" or len(coords) < 2:
                errors.append(f"Feature #{idx}: geometría no es Point.")
                continue
            lon, lat = float(coords[0]), float(coords[1])
            elev = float(coords[2]) if len(coords) >= 3 else float(props.get("elevation_msnm", props.get("z", 0.0)))
            try:
                validate_coordinate(lon, lat, elev)
                valid_points.append({"lat": lat, "lon": lon, "elevation_msnm": elev, "source": "GEOJSON_IMPORT"})
            except GeospatialValidationError as exc:
                errors.append(f"Feature #{idx}: {exc}")
        return valid_points, errors

    if lower.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(content))
        source_tag = "CSV_IMPORT"
    elif lower.endswith(".xlsx"):
        df = pd.read_excel(io.BytesIO(content))
        source_tag = "XLSX_IMPORT"
    else:
        raise ValueError("Formato no soportado. Use .csv, .xlsx o .geojson")

    df.columns = [str(c).strip().lower() for c in df.columns]
    lat_col = next((c for c in ("lat", "latitud", "latitude", "y") if c in df.columns), None)
    lon_col = next((c for c in ("lon", "lng", "longitud", "longitude", "x") if c in df.columns), None)
    z_col = next((c for c in ("elevation_msnm", "msnm", "elevacion", "elevation", "z") if c in df.columns), None)

    if not lat_col or not lon_col or not z_col:
        raise ValueError("El archivo debe contener columnas lat, lon y elevation_msnm (o z/msnm).")

    for idx, row in df.iterrows():
        try:
            lat = float(row[lat_col])
            lon = float(row[lon_col])
            elev = float(row[z_col])
            validate_coordinate(lon, lat, elev)
            valid_points.append({"lat": lat, "lon": lon, "elevation_msnm": elev, "source": source_tag})
        except Exception as exc:
            errors.append(f"Fila {int(idx) + 2}: {exc}")

    return valid_points, errors
