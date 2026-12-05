"""Lectura de GeoTIFF DEM con buffer hidrológico 200 m y exportación a COG (RN-DEM-02)."""

import math
from dataclasses import dataclass

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import calculate_default_transform, reproject
from shapely.geometry import Polygon, box
from shapely.ops import transform

from src.modules.terrain_dem.terrain_engine import TerrainProcessingError


@dataclass
class GeoTIFFClipResult:
    elevations: np.ndarray
    cell_size_m: float
    minx_utm: float
    maxy_utm: float
    warnings: list[str]


def parse_and_clip_geotiff_dem(
    geotiff_bytes: bytes,
    parcel_polygon_4326: Polygon,
    utm_epsg: int,
    buffer_m: float = 200.0,
    max_grid_dim: int = 80,
) -> GeoTIFFClipResult:
    """Valida cobertura (RN-DEM-02), reproyecta a UTM con buffer 200 m y muestrea."""
    with MemoryFile(geotiff_bytes) as memfile:
        with memfile.open() as src:
            if src.crs is None:
                raise TerrainProcessingError("El archivo GeoTIFF no tiene sistema de coordenadas (CRS).")

            # Verificar cobertura sobre la parcela en EPSG:4326
            src_bounds = src.bounds
            to_4326 = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
            minx_4326, miny_4326 = to_4326.transform(src_bounds.left, src_bounds.bottom)
            maxx_4326, maxy_4326 = to_4326.transform(src_bounds.right, src_bounds.top)
            dem_box = box(minx_4326, miny_4326, maxx_4326, maxy_4326)

            if not dem_box.intersects(parcel_polygon_4326):
                raise TerrainProcessingError(
                    "El GeoTIFF no cubre la ubicación geográfica de la parcela (RN-DEM-02)."
                )

            warnings: list[str] = []
            if not dem_box.covers(parcel_polygon_4326):
                warnings.append(
                    "Advertencia (RN-DEM-02): el GeoTIFF cubre parcialmente el polígono de la parcela."
                )

            to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
            parcel_utm = transform(to_utm.transform, parcel_polygon_4326)
            pminx, pminy, pmaxx, pmaxy = parcel_utm.bounds
            clip_minx = pminx - buffer_m
            clip_miny = pminy - buffer_m
            clip_maxx = pmaxx + buffer_m
            clip_maxy = pmaxy + buffer_m

            width_m = max(clip_maxx - clip_minx, 10.0)
            height_m = max(clip_maxy - clip_miny, 10.0)
            cols = min(max_grid_dim, max(16, int(math.ceil(width_m / 5.0))))
            rows = min(max_grid_dim, max(16, int(math.ceil(height_m / 5.0))))
            cell_size = max(width_m / cols, height_m / rows)

            dst_transform = from_origin(clip_minx, clip_maxy, cell_size, cell_size)
            dst_array = np.full((rows, cols), np.nan, dtype=np.float32)

            reproject(
                source=rasterio.band(src, 1),
                destination=dst_array,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=src.nodata,
                dst_transform=dst_transform,
                dst_crs=f"EPSG:{utm_epsg}",
                dst_nodata=np.nan,
                resampling=Resampling.bilinear,
            )

            # Rellenar NoData de borde con la media válida si existe
            valid_mask = ~np.isnan(dst_array)
            if not np.any(valid_mask):
                raise TerrainProcessingError(
                    "El GeoTIFF no contiene celdas de elevación válidas dentro de la parcela."
                )
            fill_val = float(np.nanmean(dst_array))
            dst_array = np.where(valid_mask, dst_array, fill_val).astype(np.float64)

            return GeoTIFFClipResult(
                elevations=dst_array,
                cell_size_m=round(float(cell_size), 2),
                minx_utm=clip_minx,
                maxy_utm=clip_maxy,
                warnings=warnings,
            )


def array_to_cog_bytes(
    array_2d: np.ndarray,
    minx_utm: float,
    maxy_utm: float,
    cell_size_m: float,
    utm_epsg: int,
) -> bytes:
    """Serializa una matriz 2D como GeoTIFF optimizado (tiled + deflate) para MinIO/TiTiler."""
    rows, cols = array_2d.shape
    transform_utm = from_origin(minx_utm, maxy_utm, cell_size_m, cell_size_m)
    with MemoryFile() as memfile:
        with memfile.open(
            driver="GTiff",
            height=rows,
            width=cols,
            count=1,
            dtype="float32",
            crs=f"EPSG:{utm_epsg}",
            transform=transform_utm,
            tiled=True,
            blockxsize=256,
            blockysize=256,
            compress="deflate",
        ) as dst:
            dst.write(array_2d.astype(np.float32), 1)
        return memfile.read()
