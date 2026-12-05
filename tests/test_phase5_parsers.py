import json

from src.modules.parcels_agro.file_parsers import parse_elevation_points_file


def test_parse_csv_elevation_points_valid_and_rejected():
    csv_bytes = (
        b"lat,lon,elevation_msnm\n"
        b"19.432,-99.135,2240.5\n"
        b"95.0,-99.134,2241.0\n"
        b"19.433,-99.134,2242.0\n"
    )
    valid, errors = parse_elevation_points_file("puntos.csv", csv_bytes)
    assert len(valid) == 2
    assert len(errors) == 1
    assert valid[0]["source"] == "CSV_IMPORT"


def test_parse_geojson_elevation_points():
    gj = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-99.135, 19.432, 2245.0]},
                "properties": {},
            }
        ],
    }
    valid, errors = parse_elevation_points_file("puntos.geojson", json.dumps(gj).encode("utf-8"))
    assert len(valid) == 1
    assert len(errors) == 0
    assert valid[0]["elevation_msnm"] == 2245.0
