"""Motor topográfico y de flujo superficial (RN-DEM-01, RN-DEM-03, RN-DEM-04, RF-05)."""

import heapq
import math
from dataclasses import dataclass

import numpy as np
from pyproj import Transformer
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
from shapely.geometry import Polygon
from shapely.ops import transform

MIN_INTERPOLATION_POINTS = 6
LOW_DENSITY_THRESHOLD_PTS_PER_HA = 2.0
SINK_SIGNIFICANT_DEPTH_M = 0.05

# 8 vecinos D8: (dr, dc, distancia relativa)
D8_NEIGHBORS = [
    (-1, -1, math.sqrt(2.0)),
    (-1, 0, 1.0),
    (-1, 1, math.sqrt(2.0)),
    (0, 1, 1.0),
    (1, 1, math.sqrt(2.0)),
    (1, 0, 1.0),
    (1, -1, math.sqrt(2.0)),
    (0, -1, 1.0),
]


class TerrainProcessingError(ValueError):
    """Error lanzado ante datos topográficos inválidos o insuficientes."""


@dataclass
class TerrainResult:
    rows: int
    cols: int
    cell_size_m: float
    min_elevation_msnm: float
    max_elevation_msnm: float
    mean_slope_pct: float
    elevations: list[list[float]]
    slopes_pct: list[list[float]]
    flow_acc: list[list[int]]
    sink_depth_m: list[list[float]]
    warnings: list[str]


def _check_non_collinear(points_xy: np.ndarray) -> bool:
    """Verifica que los puntos no sean colineales (área del triángulo > 0)."""
    if len(points_xy) < 3:
        return False
    centered = points_xy - points_xy.mean(axis=0)
    cov = np.cov(centered.T)
    eigvals = np.linalg.eigvalsh(cov)
    return bool(eigvals.min() > 1e-6)


def _priority_flood_fill(dem: np.ndarray) -> np.ndarray:
    """Relleno de depresiones (Priority-Flood) para acondicionamiento hidrológico (RN-DEM-04)."""
    rows, cols = dem.shape
    filled = dem.copy()
    visited = np.zeros((rows, cols), dtype=bool)
    heap: list[tuple[float, int, int]] = []

    for r in range(rows):
        for c in (0, cols - 1):
            visited[r, c] = True
            heapq.heappush(heap, (float(filled[r, c]), r, c))
    for c in range(1, cols - 1):
        for r in (0, rows - 1):
            visited[r, c] = True
            heapq.heappush(heap, (float(filled[r, c]), r, c))

    eps = 1e-5
    while heap:
        elev, r, c = heapq.heappop(heap)
        for dr, dc, _ in D8_NEIGHBORS:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and not visited[nr, nc]:
                visited[nr, nc] = True
                if filled[nr, nc] <= elev:
                    filled[nr, nc] = elev + eps
                heapq.heappush(heap, (float(filled[nr, nc]), nr, nc))

    return filled


def _compute_horn_slope_pct(dem: np.ndarray, cell_size_m: float) -> np.ndarray:
    """Calcula pendiente en % usando ventana de Horn 3x3 (RN-DEM-03)."""
    padded = np.pad(dem, 1, mode="edge")
    dz_dx = (
        (padded[:-2, 2:] + 2.0 * padded[1:-1, 2:] + padded[2:, 2:])
        - (padded[:-2, :-2] + 2.0 * padded[1:-1, :-2] + padded[2:, :-2])
    ) / (8.0 * cell_size_m)
    dz_dy = (
        (padded[2:, :-2] + 2.0 * padded[2:, 1:-1] + padded[2:, 2:])
        - (padded[:-2, :-2] + 2.0 * padded[:-2, 1:-1] + padded[:-2, 2:])
    ) / (8.0 * cell_size_m)
    return np.sqrt(dz_dx**2 + dz_dy**2) * 100.0


def _compute_d8_accumulation(conditioned_dem: np.ndarray) -> np.ndarray:
    """Calcula dirección y acumulación de flujo D8 sobre DEM acondicionado (RF-05)."""
    rows, cols = conditioned_dem.shape
    receiver = np.full((rows, cols, 2), -1, dtype=np.int32)

    for r in range(rows):
        for c in range(cols):
            best_slope = 0.0
            best_target = (-1, -1)
            z0 = conditioned_dem[r, c]
            for dr, dc, dist in D8_NEIGHBORS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < rows and 0 <= nc < cols:
                    drop = (z0 - conditioned_dem[nr, nc]) / dist
                    if drop > best_slope:
                        best_slope = drop
                        best_target = (nr, nc)
            receiver[r, c] = best_target

    # Ordenar celdas de mayor a menor elevación para acumular flujo en una pasada
    order = np.argsort(-conditioned_dem, axis=None)
    acc = np.ones((rows, cols), dtype=np.int32)
    for flat_idx in order:
        r, c = divmod(int(flat_idx), cols)
        tr, tc = int(receiver[r, c, 0]), int(receiver[r, c, 1])
        if tr >= 0 and tc >= 0:
            acc[tr, tc] += acc[r, c]

    return acc


def build_terrain_model_from_points(
    parcel_polygon_4326: Polygon,
    utm_epsg: int,
    area_ha: float,
    points_lon_lat_z: list[tuple[float, float, float]],
    method: str = "IDW",
    resolution_m: float = 5.0,
    max_grid_dim: int = 80,
) -> TerrainResult:
    """Interpola puntos (lon, lat, z) a grilla UTM y calcula pendientes, sumideros y D8."""
    if len(points_lon_lat_z) < MIN_INTERPOLATION_POINTS:
        raise TerrainProcessingError(
            f"Se requieren al menos {MIN_INTERPOLATION_POINTS} puntos topográficos (RN-DEM-01)."
        )

    transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
    parcel_utm = transform(transformer.transform, parcel_polygon_4326)
    minx, miny, maxx, maxy = parcel_utm.bounds

    pts_utm = np.array(
        [(*transformer.transform(lon, lat), z) for lon, lat, z in points_lon_lat_z],
        dtype=np.float64,
    )
    # Verificar que los puntos cubran o estén cerca de la parcela (buffer 500 m)
    inside_count = int(
        np.sum(
            (pts_utm[:, 0] >= minx - 500.0)
            & (pts_utm[:, 0] <= maxx + 500.0)
            & (pts_utm[:, 1] >= miny - 500.0)
            & (pts_utm[:, 1] <= maxy + 500.0)
        )
    )
    if inside_count == 0:
        raise TerrainProcessingError(
            "Los puntos GPS cargados están fuera del área de la parcela (> 500 m); "
            "el DEM resultaría plano. Carga puntos dentro de la parcela."
        )

    if not _check_non_collinear(pts_utm[:, :2]):
        raise TerrainProcessingError(
            "Los puntos topográficos son colineales; se requieren puntos distribuidos en 2D (RN-DEM-01)."
        )

    warnings: list[str] = []
    density = len(points_lon_lat_z) / max(area_ha, 0.01)
    if density < LOW_DENSITY_THRESHOLD_PTS_PER_HA:
        warnings.append(
            f"Advertencia de Baja Resolución Topográfica: {density:.2f} puntos/ha (< 2.0 puntos/ha)."
        )

    width = max(maxx - minx, resolution_m)
    height = max(maxy - miny, resolution_m)
    cols = min(max_grid_dim, max(12, int(math.ceil(width / resolution_m))))
    rows = min(max_grid_dim, max(12, int(math.ceil(height / resolution_m))))
    cell_size = max(width / cols, height / rows)

    gx = np.linspace(minx, maxx, cols)
    gy = np.linspace(maxy, miny, rows)  # Norte arriba
    grid_x, grid_y = np.meshgrid(gx, gy)

    if method.upper() == "TIN":
        lin = LinearNDInterpolator(pts_utm[:, :2], pts_utm[:, 2])
        dem = lin(grid_x, grid_y)
        nan_mask = np.isnan(dem)
        if np.any(nan_mask):
            near = NearestNDInterpolator(pts_utm[:, :2], pts_utm[:, 2])
            dem[nan_mask] = near(grid_x[nan_mask], grid_y[nan_mask])
    else:
        # Interpolación IDW (potencia p=2)
        dx = grid_x[..., None] - pts_utm[:, 0][None, None, :]
        dy = grid_y[..., None] - pts_utm[:, 1][None, None, :]
        dist2 = dx**2 + dy**2 + 1e-6
        weights = 1.0 / dist2
        dem = np.sum(weights * pts_utm[:, 2][None, None, :], axis=2) / np.sum(weights, axis=2)

    conditioned = _priority_flood_fill(dem)
    sink_depth = np.maximum(0.0, conditioned - dem)
    sink_depth = np.where(sink_depth >= SINK_SIGNIFICANT_DEPTH_M, sink_depth, 0.0)
    slopes_pct = _compute_horn_slope_pct(dem, cell_size)
    flow_acc = _compute_d8_accumulation(conditioned)

    return TerrainResult(
        rows=rows,
        cols=cols,
        cell_size_m=round(float(cell_size), 2),
        min_elevation_msnm=round(float(np.min(dem)), 2),
        max_elevation_msnm=round(float(np.max(dem)), 2),
        mean_slope_pct=round(float(np.mean(slopes_pct)), 2),
        elevations=np.round(dem, 3).tolist(),
        slopes_pct=np.round(slopes_pct, 2).tolist(),
        flow_acc=flow_acc.tolist(),
        sink_depth_m=np.round(sink_depth, 3).tolist(),
        warnings=warnings,
    )


def generate_synthetic_points_for_parcel(
    parcel_polygon_4326: Polygon,
    base_elevation_msnm: float = 2240.0,
) -> list[tuple[float, float, float]]:
    """Genera una nube de puntos topográficos sintéticos dentro del bbox de la parcela."""
    minx, miny, maxx, maxy = parcel_polygon_4326.bounds
    pts: list[tuple[float, float, float]] = []
    steps = 5
    for i in range(steps):
        for j in range(steps):
            fx = i / (steps - 1)
            fy = j / (steps - 1)
            lon = minx + fx * (maxx - minx)
            lat = miny + fy * (maxy - miny)
            # Relieve suave con pendiente NW->SE y una ligera micro-depresión central
            z = (
                base_elevation_msnm
                + 8.5 * (1.0 - fx)
                + 6.0 * fy
                - 1.2 * math.exp(-((fx - 0.55) ** 2 + (fy - 0.45) ** 2) / 0.04)
            )
            pts.append((lon, lat, round(z, 2)))
    return pts
