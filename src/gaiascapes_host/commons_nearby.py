"""Build regional birdsong catalogs from Wikimedia Commons metadata.

Commons search supplies candidates. Recording coordinates, attribution and
licenses determine eligibility, and playback reuses the local Commons cache.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from gaiascapes.events import GaiaEvent

from .commons_birdsong import (
    COMMONS_CATALOG, CommonsBirdsongClient, _audio_metadata, _metadata_value, _plain_text,
)


NEARBY_RADIUS_KM = 250
CATALOG_SEARCH_VERSION = 2
CATALOG_TTL = 24 * 60 * 60
RETRY_INTERVAL = 60
MAX_SEARCH_PAGES = 8
SEARCH_PAGE_SIZE = 20
SEARCH_BUDGET_SECONDS = 32
_XC_ID = re.compile(r"\bXC\s*(\d+)\b", re.I)
_SCIENTIFIC_NAME = re.compile(r"^([A-Z][a-z]+ [a-z]+)\b")
_BIRD_EVIDENCE = re.compile(r"\bbird[- ]seen\b|\bbird[ -](?:song|calls?|vocalizations?)\b", re.I)


# Approximate bounds name Southwest jurisdictions for Commons text search.
# They do not determine eligibility; _record checks each recording's coordinates.
_SOUTHWEST_SEARCH_BOUNDS = (
    ("Arizona", 31.3, 37.0, -114.9, -109.0),
    ("New Mexico", 31.3, 37.0, -109.1, -103.0),
    ("Texas", 29.0, 32.1, -106.7, -102.0),
    ("Sonora", 26.3, 32.5, -115.1, -108.4),
    ("Chihuahua", 25.5, 31.8, -109.1, -103.3),
)


class CommonsSearchBusy(RuntimeError):
    """A Commons search exceeded the provider's capacity for the query."""


class CommonsNearbyBirdsongClient(CommonsBirdsongClient):
    """Discover and rotate licensed recordings made within 250 km of one center."""

    def __init__(self, data_dir: Path, center: dict | None, opener=None):
        """Use a selected center and retain separate catalogs for each location."""
        super().__init__(data_dir, opener=opener, allow_downloads=True)
        self.center = center
        self.catalog_path = None
        self._retry_at = 0.0
        self._download_retry_at = 0.0
        self._search_error = ""
        if center is not None:
            cache_dir = self.media_dir / "commons-nearby"
            cache_dir.mkdir(exist_ok=True)
            self.catalog_path = cache_dir / f"{center['latitude']:.4f},{center['longitude']:.4f}.json"

    @property
    def location_count(self) -> int:
        """Expose one rotation site when a center is available."""
        return int(self.center is not None)

    def catalog_counts(self, refresh=False) -> dict | None:
        """Count distinct species and clips in the chosen regional catalog."""
        catalog = self._catalog() if refresh else self._read_catalog()
        if catalog is None:
            return None
        records = catalog["records"]
        return {"recordings": len(records), "species": len({record["species"] for record in records})}

    def event_at(self, index: int) -> GaiaEvent:
        """Pick the next regional clip and acquire its audio on demand."""
        catalog = self._catalog()
        records = catalog["records"]
        if not records:
            raise RuntimeError(f"Commons has no verified birdsong recordings within {NEARBY_RADIUS_KM} km")
        record = records[index % len(records)]
        try:
            if time.monotonic() < self._download_retry_at:
                raise RuntimeError("Commons audio download is temporarily unavailable")
            metadata = self._cached_audio(record)
            if metadata is None:
                metadata = dict(record["audio"])
                try:
                    metadata = self._compatible_audio(metadata)
                except RuntimeError:
                    # Commons may provide only the original Ogg recording.
                    pass
                path = self._download(record["slug"], metadata)
                metadata["file"] = path.name
                self._write_metadata(self.media_dir / f"{record['slug']}.json", metadata)
        except (OSError, RuntimeError) as exc:
            if isinstance(exc, OSError) and getattr(exc, "code", None) not in {404, 410}:
                self._download_retry_at = time.monotonic() + RETRY_INTERVAL
            # Rotate among downloaded clips while the provider is unavailable.
            available = [(item, cached) for item in records if (cached := self._cached_audio(item))]
            if not available:
                raise RuntimeError(f"Could not load nearby Commons birdsong: {exc}") from exc
            record, metadata = available[index % len(available)]
        return self._event(
            record["slug"], {"id": "commons-nearby", **self.center}, record, metadata,
            place=record["place"], scientific_name=record["species"], region_radius_km=NEARBY_RADIUS_KM,
            regional_species_count=len({item["species"] for item in records}),
            regional_recording_count=len(records),
        )

    def _cached_audio(self, record):
        for slug in (record["slug"], record.get("global_slug")):
            if slug and self._local_audio_available(metadata := self._read_cached_metadata(
                self.media_dir / f"{slug}.json"
            )):
                return metadata
        return None

    def _read_catalog(self):
        if self.catalog_path is not None:
            try:
                catalog = json.loads(self.catalog_path.read_text(encoding="utf-8"))
                if (catalog.get("center") == self.center and isinstance(catalog.get("records"), list)
                        and isinstance(catalog.get("fetched_at"), (float, int))):
                    return catalog
            except (OSError, ValueError, AttributeError):
                pass
        return None

    def _catalog(self):
        if self.center is None:
            raise RuntimeError("Choose a Birdsong map location or enable the approximate host location")
        cached = self._read_catalog()
        if (cached is not None and cached.get("search_version") == CATALOG_SEARCH_VERSION
                and time.time() - cached["fetched_at"] < CATALOG_TTL):
            return cached
        if cached is not None and not cached["records"]:
            cached = None
        if time.monotonic() < self._retry_at:
            if cached is not None:
                return cached
            raise RuntimeError(self._search_error)
        try:
            records = self._search()
        except (OSError, ValueError, RuntimeError) as exc:
            self._retry_at = time.monotonic() + RETRY_INTERVAL
            self._search_error = f"Commons Nearby search failed: {exc}"
            if cached is not None:
                return cached
            raise RuntimeError(self._search_error) from exc
        catalog = {"center": self.center, "fetched_at": time.time(),
                   "search_version": CATALOG_SEARCH_VERSION, "records": records}
        self._write_metadata(self.catalog_path, catalog)
        return catalog

    def _search(self):
        latitude, longitude = self.center["latitude"], self.center["longitude"]
        searches = [f"filetype:audio nearcoord:{NEARBY_RADIUS_KM}km,{latitude:.4f},{longitude:.4f}"]
        for name in _place_search_hints(self.center):
            term = f'"{name}"' if " " in name else name
            searches.append(f"filetype:audio {term} intitle:/XC[0-9]+/")

        known = {entry["page_id"]: (location, entry)
                 for location in COMMONS_CATALOG for entry in location["recordings"]}
        page_ids = dict.fromkeys(
            page_id for page_id, (_, entry) in known.items()
            if _distance_km(self.center, entry["latitude"], entry["longitude"]) <= NEARBY_RADIUS_KM
        )
        search_errors = []
        deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
        for search in searches:
            try:
                for page_id in self._search_ids(search, deadline):
                    page_ids[page_id] = None
            except (OSError, RuntimeError) as exc:
                search_errors.append(exc)
        if not page_ids and search_errors:
            raise RuntimeError(str(search_errors[-1])) from search_errors[-1]

        records = {}
        ids = list(page_ids)
        for start in range(0, len(ids), 50):
            document = self._commons_query({
                "pageids": "|".join(map(str, ids[start:start + 50])),
                "prop": "coordinates|imageinfo", "coprimary": "all", "coprop": "type",
                "iiprop": "url|mime|size|extmetadata",
                "iiextmetadatafilter": "Artist|LicenseShortName|LicenseUrl|ImageDescription|Categories",
            })
            for page in document.get("query", {}).get("pages", ()):
                record = self._record(page, known.get(page.get("pageid")))
                if record is not None:
                    previous = records.get(record["recording_id"])
                    if previous is None or _record_rank(record) < _record_rank(previous):
                        records[record["recording_id"]] = record
        if not records and search_errors:
            raise RuntimeError(str(search_errors[-1])) from search_errors[-1]
        return _species_first(records.values())

    def _search_ids(self, search, deadline):
        continuation = {}
        for _ in range(MAX_SEARCH_PAGES):
            if time.monotonic() >= deadline:
                raise RuntimeError("Commons search exceeded its time budget")
            query = {
                "list": "search", "srsearch": search, "srnamespace": 6, "srlimit": SEARCH_PAGE_SIZE,
                "srprop": "", **continuation,
            }
            try:
                document = self._commons_query(query)
            except CommonsSearchBusy:
                document = self._commons_query({**query, "srlimit": 5})
            for page in document.get("query", {}).get("search", ()):
                if _SCIENTIFIC_NAME.match(page["title"].removeprefix("File:")):
                    yield page["pageid"]
            continuation = document.get("continue")
            if not continuation:
                break

    def _commons_query(self, parameters):
        document = self._query({
            "action": "query", "format": "json", "formatversion": 2, **parameters,
        }, timeout=8)
        if "error" in document:
            error = document["error"]
            message = error.get("info", "Commons returned a search error")
            if error.get("code") == "cirrussearch-too-busy-error":
                raise CommonsSearchBusy(message)
            raise RuntimeError(message)
        return document

    def _record(self, page, known):
        audio = _audio_metadata(page)
        if audio is None:
            return None
        target = urlsplit(audio["download_url"])
        if target.scheme != "https" or target.hostname != "upload.wikimedia.org":
            return None
        info = page["imageinfo"][0].get("extmetadata", {})
        description = _metadata_value(info, "ImageDescription")
        categories = _metadata_value(info, "Categories")
        if not known and not _BIRD_EVIDENCE.search(f"{description} {categories}"):
            return None
        taxon = _SCIENTIFIC_NAME.match(audio["title"])
        if not taxon:
            return None
        coords = [coord for coord in page.get("coordinates", ()) if coord.get("type") == "object"]
        if not coords and known:
            coords = [{"lat": known[1]["latitude"], "lon": known[1]["longitude"]}]
        # Multiple object locations do not unambiguously locate this recording.
        points = {(coord["lat"], coord["lon"]) for coord in coords}
        if len(points) != 1:
            return None
        latitude, longitude = points.pop()
        distance = _distance_km(self.center, latitude, longitude)
        if distance > NEARBY_RADIUS_KM:
            return None
        xc = _XC_ID.search(audio["title"])
        place = re.search(r"<b>Location:</b>\s*([^<]+)", description, flags=re.I)
        record = {
            "recording_id": f"XC{xc[1]}" if xc else f"commons-{audio['page_id']}",
            "slug": f"nearby-commons-{audio['page_id']}",
            "latitude": latitude, "longitude": longitude, "distance": distance,
            "species": taxon[1],
            "place": _plain_text(place[1]) if place else f"{latitude:.2f}, {longitude:.2f}",
            "audio": audio,
        }
        if known:
            location, entry = known
            record["global_slug"] = f"{location['id']}-XC{entry['recording_id']}"
        return record


def _place_search_hints(center):
    name = center["name"].removeprefix("My location: ")
    place_names = [part.strip() for part in name.split(",")
                   if any(char.isalpha() for char in part) and "°" not in part]
    hints = []
    if place_names:
        hint = place_names[1] if len(place_names) >= 2 else place_names[0]
        hint = re.sub(r"[^\w\s\-]", " ", hint).strip()
        if hint and hint != "Approximate host location":
            hints.append(hint)
    neighbors = []
    for region, south, north, west, east in _SOUTHWEST_SEARCH_BOUNDS:
        latitude = min(north, max(south, center["latitude"]))
        longitude = min(east, max(west, center["longitude"]))
        distance = _distance_km(center, latitude, longitude)
        if distance <= NEARBY_RADIUS_KM:
            neighbors.append((distance, region))
    hints.extend(region for _, region in sorted(neighbors))
    return list(dict.fromkeys(hints))


def _distance_km(center, latitude, longitude):
    start_lat, end_lat = map(math.radians, (center["latitude"], latitude))
    longitude_delta = math.radians(longitude - center["longitude"])
    haversine = math.sin((end_lat - start_lat) / 2) ** 2
    haversine += math.cos(start_lat) * math.cos(end_lat) * math.sin(longitude_delta / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(max(0, haversine))))


def _record_rank(record):
    return record["distance"], record["audio"]["mime"] != "audio/mpeg", record["audio"]["page_id"]


def _species_first(records):
    rounds = {}
    for record in sorted(records, key=_record_rank):
        rounds.setdefault(record["species"], []).append(record)
    return [clips[index] for index in range(max(map(len, rounds.values()), default=0))
            for clips in rounds.values() if index < len(clips)]
