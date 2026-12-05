"""Extracción vectorial de red de cauces naturales (RN-HID-04, RF-05.4)."""

import numpy as np
from pyproj import Transformer

from src.modules.terrain_dem.terrain_engine import D8_NEIGHBORS


def extract_drainage_network_geojson(
    conditioned_dem: np.ndarray,
    flow_acc: np.ndarray,
    cell_size_m: float,
    minx_utm: float,
    maxy_utm: float,
    utm_epsg: int,
    area_ha: float,
) -> dict:
    """Extrae líneas GeoJSON (EPSG:4326) de cauces sobre umbral A_umbral = max(0.25 ha, 1% área)."""
    rows, cols = conditioned_dem.shape
    threshold_ha = max(0.25, 0.01 * area_ha)
    cell_area_ha = (cell_size_m * cell_size_m) / 10000.0
    threshold_cells = max(4, int(threshold_ha / max(cell_area_ha, 1e-6)))

    # Fallback adaptativo para parcelas muy pequeñas: al menos el percentil 90 de acumulación
    p90 = int(np.percentile(flow_acc, 90))
    effective_threshold = min(threshold_cells, max(3, p90))

    to_4326 = Transformer.from_crs(f"EPSG:{utm_epsg}", "EPSG:4326", always_xy=True)
    features: list[dict] = []

    for r in range(rows):
        for c in range(cols):
            acc_val = int(flow_acc[r, c])
            if acc_val < effective_threshold:
                continue

            z0 = conditioned_dem[r, c]
            best_drop = 0.0
            best_target: tuple[int, int] | None = None
            for dr, dc, dist in D8_NEIGHBORS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < rows and 0 <= nc < cols:
                    drop = (z0 - conditioned_dem[nr, nc]) / dist
                    if drop > best_drop:
                        best_drop = drop
                        best_target = (nr, nc)

            if best_target is None:
                continue

            tr, tc = best_target
            x0 = minx_utm + (c + 0.5) * cell_size_m
            y0 = maxy_utm - (r + 0.5) * cell_size_m
            x1 = minx_utm + (tc + 0.5) * cell_size_m
            y1 = maxy_utm - (tr + 0.5) * cell_size_m

            lon0, lat0 = to_4326.transform(x0, y0)
            lon1, lat1 = to_4326.transform(x1, y1)

            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[round(lon0, 6), round(lat0, 6)], [round(lon1, 6), round(lat1, 6)]],
                    },
                    "properties": {"feature_type": "channel", "flow_acc": acc_val},
                }
            )

    # RF-05.7 / RF-05.8: Puntos de convergencia / desagüe (top 5 nodos con mayor acumulación)
    flat_indices = np.argsort(flow_acc, axis=None)[::-1]
    selected_nodes: list[tuple[int, int]] = []
    for idx in flat_indices:
        rr, cc = divmod(int(idx), cols)
        acc_val = int(flow_acc[rr, cc])
        if acc_val < effective_threshold:
            break
        if any(abs(rr - sr) <= 2 and abs(cc - sc) <= 2 for sr, sc in selected_nodes):
            continue
        selected_nodes.append((rr, cc))
        x_node = minx_utm + (cc + 0.5) * cell_size_m
        y_node = maxy_utm - (rr + 0.5) * cell_size_m
        lon_n, lat_n = to_4326.transform(x_node, y_node)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(lon_n, 6), round(lat_n, 6)]},
                "properties": {"feature_type": "pour_point", "flow_acc": acc_val},
            }
        )
        if len(selected_nodes) >= 5:
            break

    return {"type": "FeatureCollection", "features": features}
