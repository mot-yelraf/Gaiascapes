"""Tests for the Unidata wind coverage consumed by the world map."""

from datetime import datetime, timezone
import json

import pytest

from gaiascapes_host import weather


def test_gfs_wind_pairs_components_on_the_same_geographic_grid(monkeypatch):
    """Keep the provider's ordering and reject grids with mismatched valid times."""
    valid = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    cell_count = 180 * 90

    def coverage(name, first, last):
        return {
            "domain": {"axes": {
                "x": {"start": -179, "stop": 179, "num": 180},
                "y": {"start": -89, "stop": 89, "num": 90},
                "z": {"values": [10]},
                "t": {"values": ["2026-12-15T12:00:00.000Z"]},
            }},
            "ranges": {name: {
                "axisNames": ["t", "z", "y", "x"], "shape": [1, 1, 90, 180],
                "values": [first, *([None] * (cell_count - 2)), last],
            }},
        }

    east = coverage(weather.WIND_EAST, -2.123, 4)
    north = coverage(weather.WIND_NORTH, 3, -6.789)

    def upstream(options, limit):
        assert options["layers"] == f"{weather.WIND_EAST}:{weather.WIND_NORTH}-group"
        assert options["elevation"] == 10
        return json.dumps({"coverages": [north, east]}).encode(), valid

    monkeypatch.setattr(weather, "_get_gfs_map", upstream)
    wind = weather.fetch_gfs_wind()
    assert wind["time"] == int(valid.timestamp())
    assert wind["east"][:2] == [-2.12, None]
    assert wind["east"][-1] == 4
    assert wind["north"][:2] == [3, None]
    assert wind["north"][-1] == -6.79

    north["domain"]["axes"]["t"]["values"] = ["2026-12-15T09:00:00Z"]
    with pytest.raises(OSError, match="valid wind grid"):
        weather.fetch_gfs_wind()
