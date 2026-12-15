"""Read wind and temperature map data from NOAA GFS.

Unidata serves global rasters and wind vectors on a geographic grid. The host
makes fixed map requests because the upstream does not offer browser CORS.
"""

from datetime import datetime, timezone
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen


GFS_WMS = "https://thredds.ucar.edu/thredds/wms/grib/NCEP/GFS/Global_0p25deg/Best"
WIND_EAST = "u-component_of_wind_height_above_ground"
WIND_NORTH = "v-component_of_wind_height_above_ground"
GFS_MAPS = {
    "wind": {
        "layers": f"{WIND_EAST}:{WIND_NORTH}-mag",
        "elevation": 10,
        "styles": "raster/psu-viridis",
        "colorscalerange": "0,30",
    },
    "temperature": {
        "layers": "Temperature_height_above_ground",
        "elevation": 2,
        "styles": "raster/x-Rainbow",
        "colorscalerange": "233.15,323.15",
    },
}


def _get_gfs_map(options: dict, limit: int) -> tuple[bytes, datetime]:
    current = datetime.now(timezone.utc)
    valid = current.replace(hour=current.hour // 3 * 3, minute=0, second=0, microsecond=0)
    params = urlencode({
        "service": "WMS", "version": "1.3.0", "request": "GetMap", "crs": "CRS:84",
        "bbox": "-180,-90,180,90", "width": 720, "height": 360, "format": "image/png",
        "transparent": "true", "time": valid.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "belowmincolor": "extend", "abovemaxcolor": "extend", **options,
    })
    request = Request(f"{GFS_WMS}?{params}", headers={"User-Agent": "Gaiascapes"})
    with urlopen(request, timeout=12) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise OSError("GFS map response exceeds the size limit")
    return body, valid


def fetch_gfs_map(kind: str) -> tuple[bytes, int]:
    """Return a global PNG and the latest three-hour valid time at or before now."""
    image, valid = _get_gfs_map(GFS_MAPS[kind], 1024 * 1024)
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise OSError("GFS did not return a valid map image")
    return image, int(valid.timestamp())


def fetch_gfs_wind() -> dict:
    """Read paired eastward and northward 10-meter winds in meters per second."""
    width, height = 180, 90
    payload, valid = _get_gfs_map({
        "format": "application/prs.coverage+json", "width": width, "height": height,
        "layers": f"{WIND_EAST}:{WIND_NORTH}-group", "styles": "default-vector/default",
        "elevation": 10,
    }, 2 * 1024 * 1024)
    axes = {
        "x": {"start": -179, "stop": 179, "num": width},
        "y": {"start": -89, "stop": 89, "num": height},
    }
    components = {}
    try:
        for coverage in json.loads(payload)["coverages"]:
            for name in (WIND_EAST, WIND_NORTH):
                field = coverage["ranges"].get(name)
                if field is None:
                    continue
                domain = coverage["domain"]["axes"]
                timestamp, = domain["t"]["values"]
                if (
                    name in components
                    or any(domain[axis] != expected for axis, expected in axes.items())
                    or datetime.fromisoformat(timestamp.replace("Z", "+00:00")) != valid
                    or domain["z"]["values"] != [10]
                    or field["axisNames"] != ["t", "z", "y", "x"]
                    or field["shape"] != [1, 1, height, width]
                    or len(field["values"]) != width * height
                ):
                    raise ValueError("Unexpected wind grid")
                components[name] = [
                    round(value, 2) if isinstance(value, (int, float)) and math.isfinite(value) else None
                    for value in field["values"]
                ]
        return {"time": int(valid.timestamp()), "width": width, "height": height,
                "east": components[WIND_EAST], "north": components[WIND_NORTH]}
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise OSError("GFS did not return a valid wind grid") from exc
