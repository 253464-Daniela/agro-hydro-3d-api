import pytest

from src.modules.parcels_agro.geo_rules import (
    GeospatialValidationError,
    compute_utm_epsg,
    lookup_base_cn_ii,
    suggest_hydrologic_group,
    validate_and_measure_parcel,
    validate_coordinate,
)


def test_compute_utm_epsg_north_and_south():
    # Centro de México (~ -99.13, 19.43) -> Zona 14N (EPSG:32614)
    assert compute_utm_epsg(-99.1332, 19.4326) == 32614
    # Buenos Aires (~ -58.38, -34.60) -> Zona 21S (EPSG:32721)
    assert compute_utm_epsg(-58.3816, -34.6037) == 32721


def test_validate_coordinate_bounds():
    validate_coordinate(-99.0, 19.0, 2240.0)
    with pytest.raises(GeospatialValidationError):
        validate_coordinate(-99.0, 95.0)
    with pytest.raises(GeospatialValidationError):
        validate_coordinate(185.0, 19.0)
    with pytest.raises(GeospatialValidationError):
        validate_coordinate(-99.0, 19.0, 7000.0)


def test_validate_and_measure_parcel_valid_polygon():
    # Polígono ~1 hectárea en zona UTM 14N
    geojson = {
        "type": "Polygon",
        "coordinates": [
            [
                [-99.1350, 19.4320],
                [-99.1340, 19.4320],
                [-99.1340, 19.4330],
                [-99.1350, 19.4330],
                [-99.1350, 19.4320],
            ]
        ],
    }
    metrics = validate_and_measure_parcel(geojson)
    assert metrics.utm_epsg == 32614
    assert 10000.0 <= metrics.area_m2 <= 13000.0
    assert 1.0 <= metrics.area_ha <= 1.3
    assert metrics.perimeter_m > 400.0


def test_validate_and_measure_parcel_rejects_bowtie():
    # Polígono auto-intersectado en forma de "8"
    bowtie = {
        "type": "Polygon",
        "coordinates": [
            [
                [-99.135, 19.432],
                [-99.134, 19.433],
                [-99.134, 19.432],
                [-99.135, 19.433],
                [-99.135, 19.432],
            ]
        ],
    }
    with pytest.raises(GeospatialValidationError, match="inválido"):
        validate_and_measure_parcel(bowtie)


def test_lookup_base_cn_ii_and_hsg():
    assert lookup_base_cn_ii("CULTIVO_HILERA", "CONTORNO", "BUENA", "B") == 75
    assert lookup_base_cn_ii("SUELO_DESNUDO", "SURCO_RECTO", "MALA", "D") == 94
    assert suggest_hydrologic_group(9.2) == ("A", "ALTA")
    assert suggest_hydrologic_group(5.0) == ("B", "MODERADA")
    assert suggest_hydrologic_group(2.0) == ("C", "BAJA")
    assert suggest_hydrologic_group(0.8) == ("D", "MUY_BAJA")
