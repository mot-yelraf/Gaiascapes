"""Xeno-canto bird and frog recordings with verified locations and local caching.

The authenticated API supplies catalog metadata; audio is downloaded without
credentials. Only identified birds and frogs with usable coordinates and reusable licenses
enter the rotation. Catalogs and recordings live beneath the runtime data folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from gaiascapes.events import GaiaEvent


API_URL = "https://xeno-canto.org/api/3/recordings"
COUNTRIES = (
    "Canada", "United States", "Mexico", "Costa Rica", "Ecuador", "Brazil",
    "Argentina", "Poland", "Germany", "United Kingdom", "France", "Spain",
    "Sweden", "Netherlands", "Morocco", "Kenya", "South Africa", "India",
    "Australia",
)
MAX_AUDIO_BYTES = 64 * 1024 * 1024
CATALOG_TTL = 24 * 60 * 60
CATALOG_POLICY_VERSION = 2
REGION_RADIUS_KM = 100.0
NEARBY_RADIUS_KM = 250.0
NEARBY_MAX_PAGES = 4
NEARBY_PAGE_SIZE = 250
NEARBY_SEARCH_SECONDS = 30
NEW_MEXICO_ROADRUNNER_ID = "254791"
EARTH_RADIUS_KM = 6371.0
USER_AGENT = "Gaiascapes (https://github.com/mot-yelraf/Gaiascapes)"


class NoRecordingsError(RuntimeError):
    """Signal that a region has no suitable recordings in the searched catalog."""


# Preserve the original exception import for Birdsong callers.
NoBirdsongRecordingsError = NoRecordingsError


class XenoCantoClient:
    """Rotate attributed recordings through countries or selected regions."""

    def __init__(self, data_dir: Path, api_key: str, opener=None, *, locations=None, group="birds", nearby=False):
        """Create a bird or frog client with optional geographic region centers."""
        if group not in {"birds", "frogs"}:
            raise ValueError("Unsupported Xeno-canto animal group")
        self.group = group
        self.kind = "birdsong" if group == "birds" else "frog_calls"
        self.label = "Birdsong" if group == "birds" else "Frog Calls"
        self.media_url_prefix = "/birdsong-media" if group == "birds" else "/frog-calls-media"
        self.media_dir = Path(data_dir) / "media" / self.kind / "xeno-canto"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.locations = tuple(dict(location) for location in locations) if locations is not None else None
        if self.locations == ():
            raise ValueError(f"{self.label} requires at least one location")
        if nearby and (group != "birds" or (self.locations is not None and len(self.locations) != 1)):
            raise ValueError("Nearby Xeno-canto Birdsong uses one regional center")
        self.nearby = nearby
        self.radius_km = NEARBY_RADIUS_KM if nearby else REGION_RADIUS_KM
        self._api_key = api_key
        self._opener = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self._retry_at = 0.0

    @property
    def location_count(self) -> int:
        """Return the number of locations traversed by one recording round."""
        return len(self.locations) if self.locations else (0 if self.nearby else len(COUNTRIES))

    def catalog_counts(self, refresh=False) -> dict | None:
        """Count species and clips in the current Nearby catalog."""
        if not self.nearby or not self.locations:
            return None
        with self._lock:
            location = self.locations[0]
            if refresh:
                self._require_key()
                records = self._catalog(location["name"], location)
            else:
                records = self._read_catalog(location["name"], location, featured_id=None)[1]
        if records is None:
            return None
        return {"recordings": len(records), "species": len({record["scientific_name"] for record in records})}

    def _require_key(self):
        if not self._api_key:
            raise RuntimeError("Enter a Xeno-canto API key in Sound settings")

    def event_at(self, index: int) -> GaiaEvent:
        """Return a playback event at the recording's documented coordinates."""
        with self._lock:
            self._require_key()
            if self.nearby and not self.locations:
                raise NoRecordingsError("Choose a Birdsong map location or enable the approximate host location")
            location = self.locations[index % len(self.locations)] if self.locations else None
            place = location["name"] if location else COUNTRIES[index % len(COUNTRIES)]
            records = self._catalog(place, location)
            if not records:
                raise NoRecordingsError(f"Xeno-canto found no suitable birdsong within {self.radius_km:g} km of {place}")
            record = records[(index // self.location_count) % len(records)]
            filename = _audio_filename(record)
            destination = self.media_dir / filename
            if not destination.is_file():
                try:
                    self._download(record, destination)
                except RuntimeError:
                    if not self.nearby:
                        raise
                    cached = [item for item in records if (self.media_dir / _audio_filename(item)).is_file()]
                    if not cached:
                        raise
                    record = cached[index % len(cached)]
                    filename = _audio_filename(record)
            return GaiaEvent(
                provider="xeno_canto", event_id=f"XC{record['id']}-{time.time_ns()}",
                kind=self.kind, timestamp=time.time(),
                latitude=record["latitude"], longitude=record["longitude"], strength=0.6,
                traits={
                    "place": record["place"], "magnitude": 1.0,
                    "media_url": f"{self.media_url_prefix}/xeno-canto/{filename}",
                    "title": record["title"], "creator": record["creator"],
                    "license": record["license"], "license_url": record["license_url"],
                    "source_url": record["source_url"], "recording_id": record["id"],
                    "recorded_date": record["date"], "recorded_time": record["time"],
                    "location_kind": "recording", "quality": record["quality"],
                    "scientific_name": record["scientific_name"],
                    **({"region_name": place, "region_latitude": location["latitude"],
                        "region_longitude": location["longitude"],
                        **({"recording_selection": "New Mexico state bird"}
                           if not self.nearby and _featured_recording(self.group, location)
                           else {"region_radius_km": self.radius_km})}
                       if location else {}),
                },
            )

    def _open(self, url, *, timeout=30):
        if time.monotonic() < self._retry_at:
            raise RuntimeError("Xeno-canto is temporarily unavailable; retry in a minute")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            return self._opener(request, timeout=timeout)
        except (OSError, ValueError) as exc:
            self._retry_at = time.monotonic() + 60
            code = exc.code if isinstance(exc, urllib.error.HTTPError) else None
            message = {
                401: "Xeno-canto rejected the API key",
                403: "Xeno-canto denied access; check the API key and account",
                429: "Xeno-canto rate limit reached; retry in a minute",
            }.get(code, "Xeno-canto request failed; check network access")
            # Transport errors can contain the authenticated URL.
            raise RuntimeError(message) from None

    def _read_catalog(self, place, location, featured_id):
        path = self.media_dir / _catalog_filename(place, location, featured_id, nearby=self.nearby)
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("policy_version") == CATALOG_POLICY_VERSION:
                records = cached["records"]
                if featured_id:
                    records = [record for record in records if record["id"] == featured_id]
                elif location:
                    records = [record for record in records if _within_region(record, location, self.radius_km)]
                if records or self.nearby:
                    return float(cached["fetched_at"]), records, path
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        return 0, None, path

    def _catalog(self, place, location=None):
        featured_id = None if self.nearby else _featured_recording(self.group, location)
        fetched_at, cached, path = self._read_catalog(place, location, featured_id)
        if cached is not None and time.time() - fetched_at < CATALOG_TTL:
            return cached
        if featured_id:
            query_regions = [f"nr:{featured_id}"]
        elif location:
            query_regions = [
                f"box:{south:.6f},{west:.6f},{north:.6f},{east:.6f}"
                for south, west, north, east in _region_boxes(location, self.radius_km)
            ]
            if self.nearby and _new_mexico_region(location):
                query_regions.append(f"nr:{NEW_MEXICO_ROADRUNNER_ID}")
        else:
            query_regions = [f'cnt:"{place}"']

        try:
            records = self._search(query_regions, location, featured_id)
        except RuntimeError:
            if self.nearby and cached:
                return cached
            raise
        if self.nearby:
            records = _rotation_by_species(records, prefer_roadrunner=_new_mexico_region(location))
        elif not records:
            if featured_id:
                raise NoRecordingsError(
                    f"New Mexico's Greater Roadrunner song (XC{featured_id}) is unavailable or unsuitable"
                )
            region_description = f"within {self.radius_km:g} km of {place}" if location else f"for {place}"
            licenses = "CC BY/CC BY-SA/CC BY-NC-SA"
            raise NoRecordingsError(f"Xeno-canto found no suitable {licenses} {self.group} recordings {region_description}")
        temporary = path.with_suffix(".json.part")
        temporary.write_text(json.dumps({
            "policy_version": CATALOG_POLICY_VERSION,
            "fetched_at": time.time(),
            "records": records,
        }), encoding="utf-8")
        temporary.replace(path)
        return records

    def _search(self, query_regions, location, featured_id):
        records = {}
        filters = ' q:">C"' if self.group == "birds" else ""
        deadline = time.monotonic() + NEARBY_SEARCH_SECONDS
        try:
            for region in query_regions:
                nearby_feature = self.nearby and region == f"nr:{NEW_MEXICO_ROADRUNNER_ID}"
                if nearby_feature and any(
                    record["scientific_name"] == "Geococcyx californianus" for record in records.values()
                ):
                    continue
                expected_id = NEW_MEXICO_ROADRUNNER_ID if nearby_feature else featured_id
                max_pages = 1 if nearby_feature else (NEARBY_MAX_PAGES if self.nearby else 5)
                for page in range(1, max_pages + 1):
                    timeout = min(8, deadline - time.monotonic()) if self.nearby else 30
                    if timeout <= 0:
                        return list(records.values())
                    params = urllib.parse.urlencode({
                        "query": f"grp:{self.group} {region}{filters}", "key": self._api_key,
                        "per_page": NEARBY_PAGE_SIZE if self.nearby else 50, "page": page,
                    })
                    with self._open(f"{API_URL}?{params}", timeout=timeout) as response:
                        document = json.load(response)
                    if "error" in document:
                        raise RuntimeError("Xeno-canto rejected the recording search")
                    for item in document.get("recordings", []):
                        record = _record(item, self.group)
                        if record is None:
                            continue
                        if expected_id and record["id"] != expected_id:
                            continue
                        if not featured_id and location and not _within_region(record, location, self.radius_km):
                            continue
                        records[record["id"]] = record
                    if (records and not self.nearby) or page >= int(document.get("numPages", 1)):
                        break
        except RuntimeError:
            if not self.nearby or not records:
                raise
        except (OSError, ValueError, AttributeError, TypeError):
            if not self.nearby or not records:
                raise RuntimeError("Xeno-canto returned an invalid catalog response") from None
        return list(records.values())

    def _download(self, record, destination):
        pending_dir = os.environ.get("GAIASCAPES_WORKER_TEMP_DIR")
        temporary = (Path(pending_dir) / (destination.name + ".part") if pending_dir
                     else destination.with_suffix(destination.suffix + ".part"))
        try:
            with self._open(record["download_url"]) as response, temporary.open("wb") as output:
                content_type = response.headers.get("Content-Type", "").split(";")[0]
                if content_type not in {"audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav",
                                        "audio/ogg", "application/ogg", "application/octet-stream"}:
                    raise RuntimeError("Xeno-canto did not return an audio file")
                size = 0
                while chunk := response.read(64 * 1024):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise RuntimeError("Xeno-canto recording exceeds the 64 MiB limit")
                    output.write(chunk)
            if not size:
                raise RuntimeError("Xeno-canto returned an empty recording")
            temporary.replace(destination)
        except OSError:
            raise RuntimeError("Unable to download or cache the Xeno-canto recording") from None
        finally:
            temporary.unlink(missing_ok=True)


def cached_recording_count(data_dir: Path, group: str, locations: list[dict]) -> int | None:
    """Count unique eligible matches from the last searches of configured regions.

    Cache snapshots may be partial or older than the playback refresh interval.
    Return None when there are no usable snapshots and never query the provider.
    """
    kind = {"birds": "birdsong", "frogs": "frog_calls"}[group]
    media_dir = data_dir / "media" / kind / "xeno-canto"
    recording_ids = set()
    for location in locations:
        featured_id = _featured_recording(group, location)
        path = media_dir / _catalog_filename(location["name"], location, featured_id)
        try:
            cache = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(cache, dict) and cache.get("policy_version") == CATALOG_POLICY_VERSION:
                recording_ids.update({
                    record["id"] for record in cache.get("records", [])
                    if (record["id"] == featured_id if featured_id else _within_region(record, location))
                })
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return len(recording_ids) or None


def _catalog_filename(place, location, featured_id, *, nearby=False):
    if featured_id:
        return f"recording-{featured_id}.json"
    if location:
        radius = NEARBY_RADIUS_KM if nearby else REGION_RADIUS_KM
        identity = json.dumps([location["latitude"], location["longitude"], radius])
        prefix = "nearby-" if nearby else "region-"
        return prefix + hashlib.sha256(identity.encode()).hexdigest()[:24] + ".json"
    return place.lower().replace(" ", "-") + ".json"


def _featured_recording(group, location):
    return NEW_MEXICO_ROADRUNNER_ID if group == "birds" and _new_mexico_region(location) else None


def _new_mexico_region(location):
    """Recognize New Mexico in GeoIP or user-supplied sound location names."""
    return bool(location and re.search(r"\b(?:new mexico|nm)\b", location["name"], re.IGNORECASE))


def _region_boxes(location, radius_km=REGION_RADIUS_KM):
    """Bound a spherical search radius, splitting regions at the date line."""
    latitude = float(location["latitude"])
    longitude = float(location["longitude"])
    angular_radius = radius_km / EARTH_RADIUS_KM
    latitude_span = math.degrees(angular_radius)
    south, north = max(-90.0, latitude - latitude_span), min(90.0, latitude + latitude_span)
    if south <= -90 or north >= 90:
        return [(south, -180.0, north, 180.0)]
    longitude_span = math.degrees(math.asin(math.sin(angular_radius) / math.cos(math.radians(latitude))))
    west, east = longitude - longitude_span, longitude + longitude_span
    if west < -180:
        return [(south, west + 360, north, 180.0), (south, -180.0, north, east)]
    if east > 180:
        return [(south, west, north, 180.0), (south, -180.0, north, east - 360)]
    return [(south, west, north, east)]


def _within_region(record, location, radius_km=REGION_RADIUS_KM):
    """Reject recordings outside the selected radius using their real coordinates."""
    latitude, longitude = math.radians(float(record["latitude"])), math.radians(float(record["longitude"]))
    center_latitude = math.radians(float(location["latitude"]))
    center_longitude = math.radians(float(location["longitude"]))
    haversine = (math.sin((latitude - center_latitude) / 2) ** 2
                 + math.cos(latitude) * math.cos(center_latitude)
                 * math.sin((longitude - center_longitude) / 2) ** 2)
    distance = 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, max(0.0, haversine))))
    return distance <= radius_km


def _audio_filename(record):
    return f"XC{record['id']}{record['extension']}"


def _rotation_by_species(records, *, prefer_roadrunner):
    species = {}
    if prefer_roadrunner:
        records = sorted(records, key=lambda record: (
            record["scientific_name"] != "Geococcyx californianus", record["id"] != NEW_MEXICO_ROADRUNNER_ID
        ))
    for record in records:
        species.setdefault(record["scientific_name"], []).append(record)
    return [clips[index] for index in range(max(map(len, species.values()), default=0))
            for clips in species.values() if index < len(clips)]


def _record(item, group="birds"):
    """Normalize only playable, attributed records with public coordinates."""
    try:
        if item.get("grp") != group or item.get("status", "identified") != "identified":
            return None
        if group == "birds" and item.get("q") not in {"A", "B"}:
            return None
        latitude, longitude = float(item["lat"]), float(item["lon"])
        if not (math.isfinite(latitude) and math.isfinite(longitude)
                and -90 <= latitude <= 90 and -180 <= longitude <= 180):
            return None
        license_url = item["lic"]
        license_match = re.fullmatch(
            r"https?://creativecommons\.org/licenses/(by|by-sa|by-nc-sa)/(2\.0|2\.5|3\.0|4\.0)/?", license_url
        )
        recording_id = str(item["id"])
        extension = Path(item["file-name"]).suffix.lower()
        if (not license_match or not recording_id.isdigit()
                or extension not in {".mp3", ".wav", ".ogg"} or not item.get("rec")):
            return None
        minutes, seconds = map(int, item["length"].split(":"))
        minimum_seconds = 1 if group == "frogs" else 10
        if not minimum_seconds <= minutes * 60 + seconds <= 180:
            return None
        # Build public URLs from the numeric ID, never from credential-bearing data.
        source_url = f"https://xeno-canto.org/{recording_id}"
        return {
            "id": recording_id, "extension": extension,
            "latitude": latitude, "longitude": longitude,
            "place": ", ".join(filter(None, [item.get("loc"), item.get("cnt")])),
            "title": f"{item['en']} · {item.get('type', 'animal recording')}",
            "scientific_name": f"{item['gen']} {item['sp']}",
            "creator": item["rec"], "license_url": license_url,
            "license": f"CC {license_match[1].upper()} {license_match[2]}",
            "source_url": source_url, "download_url": source_url + "/download",
            "date": item.get("date", ""), "time": item.get("time", ""),
            "quality": item.get("q", ""),
        }
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
