"""Exercise geographic discovery, clip rotation, and the Nearby settings path.

The tests use Commons metadata fixtures and isolated runtime directories.
"""

import io
import json
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from gaiascapes_host.app import create_app
from gaiascapes_host.commons_birdsong import CommonsBirdsongClient
from gaiascapes_host.commons_nearby import CATALOG_SEARCH_VERSION, CommonsNearbyBirdsongClient
from gaiascapes_host.config import AppConfig, locations_with_system_location
from gaiascapes_host.xeno_canto import XenoCantoClient


CENTER = {"name": "Tucson, Arizona, United States", "latitude": 32.22, "longitude": -110.97}
AUDIO = b"ID3-test-recording"


def _page(page_id, title, latitude, longitude, *, license_name="CC BY 4.0", bird=True):
    return {
        "pageid": page_id, "title": f"File:{title}",
        "coordinates": [{"lat": latitude, "lon": longitude, "type": "object"}],
        "imageinfo": [{
            "mime": "audio/mpeg", "size": len(AUDIO),
            "url": f"https://upload.wikimedia.org/{page_id}.mp3",
            "descriptionurl": f"https://commons.wikimedia.org/wiki/Special:Redirect/page/{page_id}",
            "extmetadata": {
                "LicenseShortName": {"value": license_name},
                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                "Artist": {"value": "<b>Recordist</b>"},
                "ImageDescription": {"value": "bird-seen:yes <b>Location:</b> Sonora" if bird else "frogs"},
            },
        }],
    }


def test_nearby_paginates_and_rotates_species_before_duplicate_clips(tmp_path):
    pages = [
        _page(1, "Geococcyx californianus - Roadrunner XC100.mp3", 32.1, -111.0),
        _page(2, "Geococcyx californianus - Roadrunner XC101.mp3", 32.0, -111.0),
        _page(3, "Peucaea carpalis - Sparrow XC102.mp3", 31.35, -110.7),
        _page(4, "Peucaea carpalis - Duplicate XC102.mp3", 31.35, -110.7),
        _page(5, "Pipilo maculatus - Towhee XC103.mp3", 29.9, -111.0),
        _page(6, "Aphelocoma woodhouseii - Jay XC104.mp3", 32.1, -111.1, license_name="CC BY-NC-SA 4.0"),
        _page(7, "Anaxyrus punctatus - Toad XC105.mp3", 32.1, -111.1, bird=False),
        _page(8, "Junco phaeonotus - Junco XC106.mp3", 32.1, -111.1),
    ]
    pages[-1]["coordinates"][0]["type"] = "camera"
    searches = []
    downloads = []

    def opener(request, timeout):
        url = urlsplit(request.full_url)
        params = parse_qs(url.query)
        if url.hostname == "upload.wikimedia.org":
            downloads.append(url.path)
            return io.BytesIO(AUDIO)
        if "srsearch" in params:
            search = params["srsearch"][0]
            searches.append(search)
            if "Arizona" in search:
                results, follow = pages[2:], {}
            elif "nearcoord:" not in search:
                results, follow = [], {}
            elif "sroffset" in params:
                assert params["continue"] == ["-||"]
                results, follow = pages[1:4], {}
            else:
                results, follow = pages[:1], {"continue": {"sroffset": 1, "continue": "-||"}}
            result = {"query": {"search": [
                {"pageid": p["pageid"], "title": p["title"]} for p in results
            ]}, **follow}
        else:
            selected_ids = set(map(int, params["pageids"][0].split("|")))
            result = {"query": {"pages": [page for page in pages if page["pageid"] in selected_ids]}}
        return io.BytesIO(json.dumps(result).encode())

    client = CommonsNearbyBirdsongClient(tmp_path, CENTER, opener=opener)
    assert client.catalog_counts(refresh=True) == {"species": 2, "recordings": 3}
    assert searches[:3] == [
        "filetype:audio nearcoord:250km,32.2200,-110.9700",
        "filetype:audio nearcoord:250km,32.2200,-110.9700",
        'filetype:audio Arizona intitle:/XC[0-9]+/',
    ]
    assert downloads == []
    events = [client.event_at(i) for i in range(3)]
    assert [event.traits["recording_id"] for event in events] == ["XC100", "XC102", "XC101"]
    assert events[1].latitude == 31.35
    assert events[1].traits["creator"] == "Recordist"
    assert events[1].traits["region_radius_km"] == 250
    assert downloads == ["/1.mp3", "/3.mp3", "/2.mp3"]

    def offline(request, timeout):
        raise OSError("offline")

    cached = json.loads(client.catalog_path.read_text())
    cached["fetched_at"] = 0
    client.catalog_path.write_text(json.dumps(cached))
    restarted = CommonsNearbyBirdsongClient(tmp_path, CENTER, opener=offline)
    assert restarted.event_at(1).traits["recording_id"] == "XC102"
    other = CommonsNearbyBirdsongClient(tmp_path, dict(CENTER, longitude=-106.49), opener=offline)
    assert other.catalog_counts() is None


def test_silver_city_rebuilds_empty_cache_and_discovers_across_state_lines(tmp_path):
    center = {"name": "Silver City, New Mexico, United States", "latitude": 32.77, "longitude": -108.28}
    nearby = _page(1, "Cyrtonyx montezumae - Quail XC101.mp3", 31.54, -110.38)
    distant = _page(2, "Junco phaeonotus - Junco XC102.mp3", 32.22, -110.98)
    sonora = _page(3, "Geococcyx californianus - Roadrunner XC103.mp3", 31.33, -109.56)
    searches = []

    def opener(request, timeout):
        params = parse_qs(urlsplit(request.full_url).query)
        if "srsearch" in params:
            search = params["srsearch"][0]
            searches.append(search)
            pages = {"Arizona": [nearby, distant], "Sonora": [sonora]}
            results = [page for region, regional_pages in pages.items()
                       if region in search for page in regional_pages]
            document = {"query": {"search": results}}
        else:
            document = {"query": {"pages": [nearby, distant, sonora]}}
        return io.BytesIO(json.dumps(document).encode())

    client = CommonsNearbyBirdsongClient(tmp_path, center, opener=opener)
    client.catalog_path.write_text(json.dumps({
        "center": center, "fetched_at": client.catalog_path.parent.stat().st_mtime, "records": [],
    }))
    assert client.catalog_counts(refresh=True) == {"species": 2, "recordings": 2}
    assert 'filetype:audio Arizona intitle:/XC[0-9]+/' in searches
    assert 'filetype:audio Chihuahua intitle:/XC[0-9]+/' in searches
    assert [record["recording_id"] for record in client._read_catalog()["records"]] == ["XC103", "XC101"]


def test_nearby_source_and_pin_are_independent_from_the_worldwide_catalog(tmp_path):
    config_path = tmp_path / "config.json"
    config = AppConfig(enabled_sources=[], osc_enabled=False, system_location_enabled=False)
    original_locations = config.birdsong_locations.copy()
    config.birdsong_locations = locations_with_system_location(original_locations, CENTER)
    config.save(config_path)
    app = create_app(tmp_path, auto_capture=False)
    with TestClient(app) as client:
        assert "Wikipedia Commons Nearby" in client.get("/").text
        settings = {"enabled_sources": [], "instrument_slots": config.instrument_slots(),
                    "birdsong_provider": "wikimedia_commons_nearby"}
        assert client.put("/api/settings/audio", json=settings).status_code == 200
        assert client.get("/api/settings/birdsong-nearby").json() == {"counts": None}
        assert app.state.service.birdsong.center is None
        assert client.put("/api/settings/locations", json={
            "birdsong_nearby_location": dict(CENTER, latitude=91),
        }).status_code == 422
        assert client.put("/api/settings/locations", json={
            "birdsong_nearby_location": CENTER,
        }).json()["birdsong_nearby_location"] == CENTER
        assert app.state.service.birdsong.center == CENTER
        nearby = app.state.service.birdsong
        nearby.catalog_path.write_text(json.dumps({
            "center": CENTER, "fetched_at": nearby.catalog_path.parent.stat().st_mtime,
            "search_version": CATALOG_SEARCH_VERSION,
            "records": [{"species": "Geococcyx californianus"}],
        }))
        assert client.get("/api/settings/birdsong-nearby").json() == {
            "counts": {"recordings": 1, "species": 1}
        }
        saved = AppConfig.load(config_path)
        assert saved.birdsong_nearby_location == CENTER
        assert saved.birdsong_locations == config.birdsong_locations
        assert client.put("/api/settings/audio", json={
            **settings, "birdsong_provider": "xeno_canto", "xeno_canto_api_key": "test-key",
        }).status_code == 200
        assert isinstance(app.state.service.birdsong, XenoCantoClient)
        assert list(app.state.service.birdsong.locations) == config.birdsong_locations
        assert client.put("/api/settings/audio", json={
            **settings, "birdsong_provider": "wikimedia_commons",
        }).status_code == 200
        assert type(app.state.service.birdsong) is CommonsBirdsongClient
    saved.system_location_enabled = True
    saved.birdsong_nearby_location = None
    assert saved.nearby_birdsong_center() == config.birdsong_locations[0]
