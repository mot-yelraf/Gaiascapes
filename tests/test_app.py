"""Integration tests for the Gaiascapes web application.

These tests exercise HTTP routes and service coordination with deterministic
provider doubles while verifying rendered controls and persisted settings.
"""

import asyncio
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gaiascapes.events import GaiaEvent
from gaiascapes.score import ScoreCue
from gaiascapes_host import service
from gaiascapes_host.app import create_app


class FakeUsgs:
    def __init__(self, events=()):
        self.events = events

    def fetch(self):
        return self.events


class FakeGlm:
    def __init__(self, events=(), raw_count=0):
        self.events = tuple(events)
        self.last_raw_flash_count = raw_count
        self.last_granule_count = 2 if events else 0
        self.last_error = ""

    def fetch(self):
        return self.events

    def status(self):
        return {
            "granule_count": self.last_granule_count,
            "raw_flash_count": self.last_raw_flash_count,
        }


class FakeBirdsong:
    def __init__(self):
        self.indices = []

    def event_at(self, index):
        self.indices.append(index)
        return GaiaEvent(
            "wikimedia_commons",
            f"birdsong-{index}",
            "birdsong",
            time.time(),
            latitude=10.3,
            longitude=-84.8,
            strength=0.6,
            traits={
                "place": "Costa Rican Cloud Forest",
                "magnitude": 1.0,
                "media_url": "/birdsong-media/costa-rica.ogg",
                "title": "Forest birds",
                "creator": "A. Recordist",
                "license": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "source_url": "https://commons.wikimedia.org/wiki/File:Forest_birds.ogg",
                "commons_page_id": 42,
            },
        )


class FakeMtgLi:
    def __init__(self, events=()):
        self.events = tuple(events)
        self.consumer_key = ""
        self.consumer_secret = ""

    def set_credentials(self, consumer_key, consumer_secret):
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret

    def fetch(self):
        return self.events

    def status(self):
        return {"configured": bool(self.consumer_key and self.consumer_secret)}


class FakeGeoIpResolver:
    def resolve(self):
        return {
            "name": "Test City, Test Region",
            "latitude": 39.7392,
            "longitude": -104.9903,
            "timezone": "America/Denver",
            "provider": "test",
        }


class RecoveringMarine:
    def __init__(self):
        self.calls = 0

    def fetch(self):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(
                "Open-Meteo is temporarily limiting requests; Gaiascapes will retry automatically."
            )
        return (
            GaiaEvent(
                "open_meteo_marine", "recovered", "ocean_swell", time.time(),
                latitude=-27.68, longitude=-48.45, strength=0.5,
            ),
        )


def test_web_app_captures_and_reports_status(tmp_path):
    source = FakeUsgs(
        (
            GaiaEvent(
                "usgs",
                "one",
                "earthquake",
                2_000_000_000,
                strength=0.6,
                traits={"magnitude": 3.8, "depth_km": 4.0, "place": "Test Ridge"},
            ),
        )
    )
    app = create_app(tmp_path, auto_capture=False, usgs_client=source)

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        home = client.get("/")
        assert home.status_code == 200
        assert f"Gaiascape {app.version}" in home.text
        assert app.version in home.text
        assert "USGS Earthquake Hazards Program data" not in home.text
        assert 'id="settingsDialog"' in home.text
        assert home.text.count("preview-instrument-button") == 4
        assert len(re.findall(r'<option value="none"[^>]*>Off</option>', home.text)) == 5
        assert 'id="event1Instrument"' in home.text
        assert 'id="event2Instrument"' in home.text
        assert 'id="event3Instrument"' in home.text
        assert 'id="backgroundInstrument"' in home.text
        assert 'id="displayUnits"' in home.text
        for volume_id in (
            "event1Volume", "event2Volume", "event3Volume", "backgroundVolume", "announcementVolume"
        ):
            assert f'id="{volume_id}" type="range" min="0" max="100" step="1" value="100"' in home.text
        assert home.text.count('data-lightning-sample-rate type="range" min="1" max="11"') == 3
        assert 'id="event3LightningSampleRate" data-lightning-sample-rate type="range" min="1" max="11" step="1" value="1"' in home.text
        assert "The background remains continuous while its forecast location" not in home.text
        event_1_markup = home.text.split('id="event1Instrument"', 1)[1].split(
            "</select>", 1
        )[0]
        event_2_markup = home.text.split('id="event2Instrument"', 1)[1].split(
            "</select>", 1
        )[0]
        event_3_markup = home.text.split('id="event3Instrument"', 1)[1].split(
            "</select>", 1
        )[0]
        expected_event_choices = [
            "none", "earthquake", "seismic_bells", "natural_thunder", "tidal_bell"
        ]
        assert re.findall(r'<option value="([^"]+)"', event_1_markup) == expected_event_choices
        assert re.findall(r'<option value="([^"]+)"', event_2_markup) == expected_event_choices
        assert re.findall(r'<option value="([^"]+)"', event_3_markup) == expected_event_choices
        assert all(">Eruptions &amp; Quakes</option>" in markup for markup in
                   (event_1_markup, event_2_markup, event_3_markup))
        assert '<option value="none" selected' in event_3_markup
        assert "Lightning R2D2" not in home.text
        assert sum(markup.count(">Thunder</option>") for markup in
                   (event_1_markup, event_2_markup, event_3_markup)) == 3
        assert "440 Hz Test Tone" not in home.text
        sound_choice_order = [
            home.text.index(f'id="{control}"')
            for control in ("backgroundInstrument", "announcementVariant", "displayUnits", "event1Instrument")
        ]
        assert sound_choice_order == sorted(sound_choice_order)
        assert home.text.count("data-sound-picker") == 6
        assert home.text.count('id="displayUnits"') == 1
        for unit in ("metric", "imperial"):
            artwork = client.get(f"/static/units-{unit}.svg")
            assert artwork.status_code == 200
            assert f"{unit.title()} measurements" in artwork.text
        for sound in ("birdsong", "frog_calls", "ocean_swell", "storm_potential", "earthquake",
                      "natural_thunder", "seismic_bells", "tidal_bell", "none"):
            artwork = client.get(f"/static/sound-{sound}.svg")
            assert artwork.status_code == 200
            assert 'viewBox="0 0 512 512"' in artwork.text
        assert "Open-Meteo surf &amp; tides" in home.text
        assert 'id="sourceGlm"' in home.text
        assert "NOAA GOES GLM lightning" in home.text
        assert "<h3>Event History</h3>" in home.text
        assert "spatial soundscapes" not in home.text
        assert 'id="systemPulse"' not in home.text
        assert 'id="dashboardViewButton"' not in home.text
        assert 'id="mapViewButton"' not in home.text
        assert 'id="worldMap"' in home.text
        assert 'id="mapPulseLayer"' in home.text
        assert 'id="mapSystemLocationLayer"' in home.text
        assert "My location" in home.text
        assert home.text.count('href="/static/world-terrain-eckert_iv.png"') == 2
        terrain = client.get("/static/world-terrain-robinson.png")
        assert terrain.status_code == 200
        assert terrain.headers["content-type"] == "image/png"
        assert terrain.content.startswith(b"\x89PNG\r\n\x1a\n")
        assert 'role="tablist"' in home.text
        assert 'data-workspace-tab=' not in home.text
        assert 'data-settings-pane="history"' in home.text
        assert home.text.index('data-settings-pane="theme"') < home.text.index('data-settings-pane="history"')
        assert 'id="startButton"' not in home.text
        assert 'id="stopButton"' not in home.text
        assert 'id="hours"' not in home.text
        assert 'id="duration"' not in home.text
        assert 'class="cue-count" id="cueCount"' in home.text
        assert 'id="message" role="status"' in home.text
        assert 'id="captureButton"' not in home.text
        assert 'id="refreshButton"' not in home.text
        assert 'id="backgroundSoundsStatus"' in home.text
        assert 'data-status-card="background" data-sound="birdsong">' in home.text
        assert 'data-status-card="event_1" data-sound="earthquake" data-event-kind="earthquake">' in home.text
        assert 'data-status-card="event_2" data-sound="natural_thunder" data-event-kind="lightning_flash">' in home.text
        assert 'data-status-card="event_3" data-sound="none" data-event-kind="" hidden>' in home.text
        assert 'data-status-field="sound-title">Birdsong</span>' in home.text
        assert 'data-status-field="sound-title">Eruptions &amp; Quakes</span>' in home.text
        assert 'data-status-field="sound-title">Thunder</span>' in home.text
        assert home.text.count('data-status-field="background-location"') == 1
        assert home.text.count('data-status-field="background-characteristics"') == 1
        assert 'aria-label="Map application status"' in home.text
        assert "Open-Meteo Storm Outlook" in home.text
        assert '<option value="storm_potential" >Storm Outlook</option>' in home.text
        assert '<option value="birdsong" selected>Birdsong</option>' in home.text
        assert "Event Time" not in home.text
        assert "Event Sounds" not in home.text
        assert 'id="scStatus"' not in home.text
        assert 'id="oscStatus"' not in home.text
        assert 'id="liveMode"' not in home.text
        assert '/static/world-terrain-eckert_iv.png' in home.text
        assert "Created by Peace Hill Studios" in home.text
        assert f'/static/app.js?v={app.version}' in home.text
        assert f'/static/app.css?v={app.version}' in home.text
        script = client.get("/static/app.js").text
        assert "pill.textContent = `${severity.label} · M${magnitude.toFixed(1)}`" in script
        assert (
            "observation.textContent = `${Number(event.latitude).toFixed(2)}, "
            "${Number(event.longitude).toFixed(2)} @ ${when(event.timestamp)}`"
        ) in script
        assert (
            "`${Number(event.latitude).toFixed(2)}, "
            "${Number(event.longitude).toFixed(2)} @ ${when(event.timestamp)}`"
        ) in script
        assert "status.sources?.recovery" in script
        assert "syncRecoveryToasts({" in script
        assert "Click to dismiss" in script
        assert 'id="recoveryToasts"' in home.text
        assert 'lightning_flash: ["#79500a"' in script
        assert 'button.dataset.kind === "background" ? instrument : eventKindByVoice[instrument]' in script
        assert "cue.volume ?? 1" in script
        assert "baseScale * visualVolume" in script
        assert 'return uiText("Storm Outlook")' in script
        assert 'capeUnit: "ft²/s²"' in script
        assert 'showersUnit: "in"' in script
        assert 'gustUnit: "mph"' in script
        assert 'details.textContent = uiText("Wind gusts {value1} {value2}"' in script
        assert "details.textContent = `Showers" not in script
        assert 'label: uiText("Weak")' in script
        assert 'label: uiText("Modest")' in script
        assert 'label: uiText("Substantial")' in script
        assert 'label: uiText("Strong")' in script
        assert "storm-cape-pill" in script
        assert 'label: uiText("Minimal")' in script
        assert 'label: uiText("Small")' in script
        assert 'label: uiText("Moderate")' in script
        assert 'label: uiText("Large")' in script
        assert 'label: uiText("Very Large")' in script
        assert 'label: uiText("Extreme")' in script
        assert "swell-height-pill" in script
        assert "LIGHTNING_INTENSITY_HOLD_MS = 3000" in script
        assert 'label: uiText("Faint")' in script
        assert 'label: uiText("Intense")' in script
        assert "lightning-intensity-pill" in script
        assert "element.append(pill, observation)" in script
        assert "lightning-characteristics-details" not in script
        assert "flash_energy_j" in script
        assert "flash_radiance_mw_m2_sr" in script
        assert 'return compact ? uiText("MTG-LI · 12m delay")' in script
        assert "flash_duration_ms" in script
        assert 'areaUnit: "mi²"' in script
        assert 'durationUnit: "s"' in script
        assert 'return uiText("{value1} ft·lbf", {value1: footPounds.toExponential(1)})' in script
        assert 'return `${miles.toFixed(1)} mi`' in script
        assert "displayedLightningUnits !== selectedUnits" in script
        assert 'label: uiText("Micro")' in script
        assert 'label: uiText("Minor")' in script
        assert 'label: uiText("Light")' in script
        assert 'label: uiText("Major")' in script
        assert 'label: uiText("Great")' in script
        assert "earthquake-magnitude-pill" in script
        assert 'return uiText("Lightning R2D2")' in script
        assert 'return uiText("Thunder")' in script
        assert "updateSoundChoiceCards(status.live.instrument_slots)" in script
        stylesheet = client.get("/static/app.css").text
        assert ".storm-cape--weak" in stylesheet
        assert ".storm-cape--strong" in stylesheet
        assert ".swell-height--minimal" in stylesheet
        assert ".swell-height--extreme" in stylesheet
        assert ".lightning-intensity--faint" in stylesheet
        assert ".lightning-intensity--intense" in stylesheet
        assert ".map-cue--provider-eumetsat_mtg_li .map-cue-pulse" in stylesheet
        assert "text-transform: none" in stylesheet
        assert ".earthquake-magnitude--micro" in stylesheet
        assert ".earthquake-magnitude--great" in stylesheet
        assert ".status-card--background { --status-accent: #6ab5bd; }" in stylesheet
        assert ".status-card--event { --status-accent: #e5aa2b; }" in stylesheet
        assert '.status-card--event[data-event-kind="earthquake"] { --status-accent: #b98258; }' in stylesheet
        assert ".metrics small.forecast-characteristics," in stylesheet
        assert ".metrics small.lightning-characteristics," in stylesheet
        assert ".metrics small.earthquake-characteristics" in stylesheet
        assert "flex-direction: column; gap: 8px" in stylesheet
        assert "font-size: .76rem !important" in stylesheet
        assert ".recovery-toast-stack" in stylesheet
        assert ".recovery-toast--error" in stylesheet
        assert ".map-system-location-marker { fill: #53b86b;" in stylesheet
        assert "backgroundCharacteristics" in script
        assert "updateLastEventStatus" in script
        assert "updateLastEarthquakeStatus" in script
        assert 'return `${type} · M${magnitude} · ${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)}`' in script
        assert '!["lightning_glass", "natural_thunder"].includes(select.value)' in script
        assert "lightning_sample_rate: Number(lightningSampleSliders[0].value)" in script
        assert "activateAppView" not in script
        assert 'request("/api/settings/view"' not in script
        assert 'request("/api/performance/replay"' not in script
        assert "projectCoordinates" in script
        assert "inverseProjectCoordinates" in script
        assert "mapProjectionBoundary" in script
        assert 'class: "map-system-location-marker"' in script
        assert "mapContainsPoint" in script
        assert "mapMarkerTitle" in script
        assert 'event.kind === "earthquake"' in script
        assert "animateMapEvent" in script
        assert 'role === "background" ? "3.1" : "2.8"' in script
        assert "renderMapHistory(events)" in script
        assert 'byId("systemPulse")' not in script
        assert '"ArrowLeft", "ArrowRight", "Home", "End"' in script
        stylesheet = client.get("/static/app.css").text
        assert ".workspace { width: 57.5%; margin: 46px auto 0; }" in stylesheet
        assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in stylesheet
        assert "grid-template-columns: minmax(7.5rem, 1fr) 6rem" in stylesheet
        assert ".workspace { width: 100%; }" in stylesheet
        assert "50% { opacity: .62; transform: scale(var(--map-pulse-scale, 2.8)); }" in stylesheet
        app.state.config.enabled_sources = ["usgs"]
        capture = client.post("/api/capture", json={})
        events = client.get("/api/events")
        status = client.get("/api/status")

    assert capture.json()["inserted"] == 1
    assert events.json()["events"][0]["instrument"] == "earthquake"
    assert status.json()["history"]["event_count"] == 1
    assert (tmp_path / "config.json").exists()
    assert (tmp_path / "gaia_scape.sqlite3").exists()


def test_system_location_api_returns_normalized_location(tmp_path):
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        geoip_resolver=FakeGeoIpResolver(),
    )

    with TestClient(app) as client:
        response = client.get("/api/system-location")

    assert response.status_code == 200
    assert response.json()["location"] == {
        "name": "Test City, Test Region",
        "latitude": 39.7392,
        "longitude": -104.9903,
        "timezone": "America/Denver",
        "provider": "test",
    }


def test_selected_app_view_persists_across_restart(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    with TestClient(app) as client:
        response = client.put("/api/settings/view", json={"view": "map"})

    assert response.status_code == 200
    assert response.json() == {"view": "map"}
    assert '"app_view": "map"' in (tmp_path / "config.json").read_text(
        encoding="utf-8"
    )

    restarted_app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(restarted_app) as client:
        home = client.get("/")
        invalid = client.put("/api/settings/view", json={"view": "globe"})

    assert invalid.status_code == 422
    assert restarted_app.state.config.app_view == "map"
    assert 'data-initial-app-view=' not in home.text
    assert '<body data-app-view=' not in home.text
    assert 'id="mapViewButton"' not in home.text
    assert 'id="dashboardView"' not in home.text
    assert 'id="mapView" data-app-view="map" aria-label="Global event map">' in home.text


@pytest.mark.parametrize("view", ["dashboard", "map"])
def test_map_is_visible_for_legacy_view_preferences(tmp_path, view):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        client.put("/api/settings/view", json={"view": view})
        home = client.get("/").text
    assert 'id="mapView" data-app-view="map" aria-label="Global event map">' in home
    assert 'id="dashboardView"' not in home


def test_birdsong_download_progress_reaches_tile_status(tmp_path, monkeypatch):
    from gaiascapes_host import birdsong_cache
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture", osc_enabled=False).save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(birdsong_cache, "COMMONS_CATALOG", [
        {"recordings": [{"title": "Common Redpoll.mp3"}]},
    ])

    class DownloadClient:
        def event_at(self, index):
            entered.set()
            assert release.wait(5)

    download = threading.Thread(target=birdsong_cache.install_recordings,
                                args=(tmp_path, DownloadClient()))
    with TestClient(app) as client:
        assert client.get("/api/status").json()["sources"]["birdsong_download"] is None
        download.start()
        try:
            assert entered.wait(5)
            progress = client.get("/api/status").json()["sources"]["birdsong_download"]
            assert progress["state"] == "downloading"
            assert progress["current"] == progress["total"] == 1
            assert progress["completed"] == 0
            assert progress["title"] == "Common Redpoll.mp3"
            assert 'id="birdsongDownloadStatus"' in client.get("/").text
        finally:
            release.set()
            download.join(5)
        progress = client.get("/api/status").json()["sources"]["birdsong_download"]
        assert progress["state"] == "complete"
        assert progress["completed"] == 1


def test_new_installation_starts_playback(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(),
                     birdsong_client=FakeBirdsong())
    app.state.service.renderer.enabled = False

    with TestClient(app) as client:
        live = client.get("/api/status").json()["live"]
        assert live["mode"] == "continuous"
        assert live["running"] is True


def test_play_selects_continuous_for_capture_configuration(tmp_path):
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture").save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        assert app.state.config.live_mode == "capture"
        started = client.post("/api/live/start", json={})
        assert started.status_code == 200
        assert started.json()["running"] is True
        assert app.state.config.live_mode == "continuous"
        assert client.post("/api/live/stop", json={}).json()["running"] is False
    assert '"live_mode": "continuous"' in (tmp_path / "config.json").read_text()


def test_open_meteo_message_clears_after_provider_recovers(tmp_path):
    marine = RecoveringMarine()
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        marine_client=marine,
    )
    app.state.config.enabled_sources = ["open_meteo_marine"]

    with pytest.raises(RuntimeError, match="temporarily limiting requests"):
        asyncio.run(app.state.service.capture_once())
    failed_status = asyncio.run(app.state.service.status())
    recovered = asyncio.run(app.state.service.capture_once())
    recovered_status = asyncio.run(app.state.service.status())

    assert failed_status["capture"]["last_error"]
    assert recovered["received"] == 1
    assert recovered_status["capture"]["last_error"] == ""
    health = recovered_status["sources"]["health"]["open_meteo_marine"]
    assert health["state"] == "online"
    assert health["notify"] is True
    assert "recovered" in health["message"]


def test_provider_failure_backs_off_and_reports_offline_status(tmp_path, monkeypatch):
    class OfflineUsgs:
        def __init__(self):
            self.calls = 0

        def fetch(self):
            self.calls += 1
            raise OSError("network unavailable")

    source = OfflineUsgs()
    app = create_app(tmp_path, auto_capture=False, usgs_client=source)
    app.state.config.enabled_sources = ["usgs"]
    monkeypatch.setattr(service.random, "uniform", lambda _start, _end: 0.0)

    with pytest.raises(RuntimeError, match="network unavailable"):
        asyncio.run(app.state.service.capture_once(respect_backoff=True))
    skipped = asyncio.run(app.state.service.capture_once(respect_backoff=True))
    status = asyncio.run(app.state.service.status())

    health = status["sources"]["health"]["usgs"]
    assert source.calls == 1
    assert skipped["received"] == 0
    assert health["state"] == "offline"
    assert health["consecutive_failures"] == 1
    assert health["retry_seconds"] > 0
    assert health["using_fallback"] is False
    assert status["sources"]["recovery"]["state"] == "offline"
    assert "All enabled environmental data sources are offline" in (
        status["sources"]["recovery"]["message"]
    )


def test_provider_timeout_does_not_block_remaining_sources_or_overlap_retries(
    tmp_path, monkeypatch
):
    class BlockingUsgs:
        def __init__(self):
            self.calls = 0
            self.release = threading.Event()

        def fetch(self):
            self.calls += 1
            self.release.wait()
            return ()

    class AvailableMarine:
        def __init__(self):
            self.calls = 0

        def fetch(self):
            self.calls += 1
            return (
                GaiaEvent(
                    "open_meteo_marine", "swell", "ocean_swell", time.time()
                ),
            )

    usgs = BlockingUsgs()
    marine = AvailableMarine()
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=usgs,
        marine_client=marine,
    )
    app.state.config.enabled_sources = ["usgs", "open_meteo_marine"]
    monkeypatch.setattr(service, "SOURCE_FETCH_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(service.random, "uniform", lambda _start, _end: 0.0)

    async def capture_twice():
        first = await app.state.service.capture_once()
        first_status = await app.state.service.status()
        second = await app.state.service.capture_once()
        status = await app.state.service.status()
        usgs.release.set()
        await asyncio.sleep(0.01)
        return first, first_status, second, status

    first, first_status, second, status = asyncio.run(capture_twice())

    assert first["received"] == 1
    assert second["received"] == 1
    assert usgs.calls == 1
    assert marine.calls == 2
    health = status["sources"]["health"]
    assert health["usgs"]["state"] == "offline"
    assert "fetch exceeded" in (
        first_status["sources"]["health"]["usgs"]["last_error"]
    )
    assert "Previous provider fetch is still running" in health["usgs"]["last_error"]
    assert health["open_meteo_marine"]["state"] == "online"


def test_provider_retry_delay_grows_exponentially_with_a_bound(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    clock = [1000.0]
    monkeypatch.setattr(service.time, "time", lambda: clock[0])
    monkeypatch.setattr(service.random, "uniform", lambda _start, _end: 0.0)

    app.state.service._mark_source_failure("usgs", OSError("offline"))
    first_retry = app.state.service._source_recovery["usgs"].retry_at
    clock[0] += 1.0
    app.state.service._mark_source_failure("usgs", OSError("still offline"))
    second_retry = app.state.service._source_recovery["usgs"].retry_at

    assert first_retry == 1060.0
    assert second_retry == 1121.0


def test_recent_persisted_forecast_degrades_instead_of_going_offline(
    tmp_path, monkeypatch
):
    now = time.time()
    app = create_app(tmp_path, auto_capture=False, marine_client=RecoveringMarine())
    app.state.config.enabled_sources = ["open_meteo_marine"]
    app.state.service.store.add_events(
        (
            GaiaEvent(
                "open_meteo_marine", "cached", "ocean_swell", now,
                latitude=1, longitude=2, strength=0.4,
                traits={"place": "Cached Coast"},
            ),
        ),
        ingested_at=now,
    )
    app.state.service._source_recovery["open_meteo_marine"].last_data_at = now
    monkeypatch.setattr(service.random, "uniform", lambda _start, _end: 0.0)

    with pytest.raises(RuntimeError):
        asyncio.run(app.state.service.capture_once(respect_backoff=True))
    health = asyncio.run(app.state.service.status())["sources"]["health"]

    assert health["open_meteo_marine"]["state"] == "degraded"
    assert health["open_meteo_marine"]["using_fallback"] is True


def test_live_mode_persists_and_controls_continuous_task(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    with TestClient(app) as client:
        enabled = client.put("/api/live/mode", json={"mode": "continuous"})
        assert enabled.status_code == 200
        assert enabled.json()["mode"] == "continuous"
        assert enabled.json()["running"] is True
        paused = client.post("/api/live/stop", json={})
        assert paused.json()["running"] is False

    assert app.state.config.live_mode == "continuous"
    assert '"live_mode": "continuous"' in (tmp_path / "config.json").read_text(encoding="utf-8")


def test_continuous_cycle_overlays_independent_ambient_layers(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.config.event_instruments.update(background="ocean_swell", event_2="tidal_bell")
    app.state.service.playback.start()
    now = time.time()
    events = (
        GaiaEvent(
            "open_meteo_marine", "swell", "ocean_swell", now,
            latitude=54.54, longitude=-8.37, strength=0.5,
            traits={"place": "Bundoran", "swell_period_s": 11.0},
        ),
        GaiaEvent(
            "open_meteo_storm", "storm", "storm_potential", now,
            latitude=1.0, longitude=35.0, strength=0.6,
            traits={"place": "Rift Valley"},
        ),
        GaiaEvent(
            "open_meteo_marine", "tide", "tide_turn", now,
            latitude=39.6, longitude=-9.09, strength=0.4,
            traits={"place": "Nazaré", "tide_state": "high"},
        ),
    )
    app.state.service.store.add_events(events)
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(("cue", cue))
    )
    app.state.service.renderer.update_layer = (
        lambda cue, instrument=None: played.append(("layer", cue))
    )

    kinds = asyncio.run(app.state.service.play_next_ambient_layers())

    assert kinds == ("ocean_swell", "tide_turn")
    assert {cue.kind for _, cue in played} == set(kinds)
    assert [mode for mode, cue in played if cue.kind == "ocean_swell"] == ["layer"]
    assert [mode for mode, cue in played if cue.kind != "ocean_swell"] == ["cue"]
    ocean_cue = next(cue for _, cue in played if cue.kind == "ocean_swell")
    assert ocean_cue.duration == 33.0
    original_velocity = 20 + round(events[0].strength * 107.0)
    original_amplitude = 0.08 + ((original_velocity - 20) / 107.0 * 0.5)
    reduced_amplitude = 0.08 + ((ocean_cue.velocity - 20) / 107.0 * 0.5)
    assert abs(reduced_amplitude - (original_amplitude * 0.75)) < 0.003
    first_history = asyncio.run(app.state.service.recent_events(hours=1))
    assert {item["event_id"] for item in first_history} == {"swell", "tide"}

    played.clear()
    repeated_kinds = asyncio.run(app.state.service.play_next_ambient_layers())

    assert repeated_kinds == ("ocean_swell",)
    assert [cue.kind for _, cue in played] == ["ocean_swell"]
    repeated_history = asyncio.run(app.state.service.recent_events(hours=1))
    assert [item["event_id"] for item in repeated_history] == [
        item["event_id"] for item in first_history
    ]
    assert app.state.service._emitted_cues[-1]["history_updated"] is False


def test_continuous_ocean_rotation_waits_three_periods_at_each_location(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.config.event_instruments.update(background="ocean_swell")
    svc = app.state.service
    svc.playback.start()
    now = time.time()
    svc.store.add_events(tuple(
        GaiaEvent("open_meteo_marine", place, "ocean_swell", now,
                  traits={"place": place, "swell_period_s": period})
        for place, period in (("A", 5.0), ("B", 11.5), ("C", None))
    ))
    svc.renderer.update_layer = lambda *_args: True
    waits = []

    async def expire_wait(signal, timeout):
        signal.close()
        waits.append(timeout)
        if len(waits) == 3:
            await svc.playback.stop()
        raise asyncio.TimeoutError

    async def run_rotation():
        monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: 1000.0)
        monkeypatch.setattr(asyncio, "wait_for", expire_wait)
        await svc._continuous_loop()

    asyncio.run(run_rotation())

    expected = [15.0, 34.5, app.state.config.continuous_interval_seconds]
    assert waits == expected
    assert [cue["duration"] for cue in svc._emitted_cues] == expected


def test_ambient_rotation_ignores_unrelated_event_query_volume(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.config.event_instruments.update(background="ocean_swell", event_2="tidal_bell")
    app.state.service.playback.start()
    now = time.time()
    unrelated = tuple(
        GaiaEvent(
            "noaa_glm", f"flash-{index}", "lightning_flash", now - 1000 + index / 10,
        )
        for index in range(5001)
    )
    backgrounds = tuple(
        GaiaEvent(
            "open_meteo_marine", f"{slug}-swell", "ocean_swell", now,
            traits={"place": place, "swell_period_s": 10.0},
        )
        for slug, place in (
            ("punta", "Punta de Lobos, Chile"),
            ("raglan", "Raglan, New Zealand"),
            ("shonan", "Shōnan, Japan"),
        )
    )
    app.state.service.store.add_events((*unrelated, *backgrounds))
    played = []
    app.state.service.renderer.update_layer = (
        lambda cue, instrument=None: played.append(cue.event.traits["place"])
    )

    for _cycle in backgrounds:
        asyncio.run(app.state.service.play_next_ambient_layers())

    assert played == [
        "Punta de Lobos, Chile",
        "Raglan, New Zealand",
        "Shōnan, Japan",
    ]


def test_storm_background_replaces_ocean_with_persistent_rain_layer(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.playback.start()
    now = time.time()
    app.state.service.store.add_events(
        (
            GaiaEvent(
                "open_meteo_marine", "swell", "ocean_swell", now,
                traits={"place": "Bundoran", "swell_period_s": 11.0},
            ),
            GaiaEvent(
                "open_meteo_storm", "storm", "storm_potential", now,
                strength=0.8, traits={"place": "Rift Valley", "showers_mm": 12.0},
            ),
            GaiaEvent(
                "open_meteo_marine", "tide", "tide_turn", now,
                traits={"place": "Nazaré", "tide_state": "high"},
            ),
        )
    )
    app.state.service.apply_audio_settings(
        ["open_meteo_storm"],
        {
            "event_1": "earthquake",
            "event_2": "tidal_bell",
            "background": "storm_potential",
        },
    )
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(("cue", cue))
    )
    app.state.service.renderer.update_layer = (
        lambda cue, instrument=None: played.append(("layer", cue))
    )

    kinds = asyncio.run(app.state.service.play_next_ambient_layers())

    assert kinds == ("storm_potential", "tide_turn")
    assert [mode for mode, cue in played if cue.kind == "storm_potential"] == ["layer"]
    assert not any(cue.kind == "ocean_swell" for _, cue in played)

    played.clear()
    repeated_kinds = asyncio.run(app.state.service.play_next_ambient_layers())

    assert repeated_kinds == ("storm_potential",)
    assert [cue.kind for _, cue in played] == ["storm_potential"]


def test_birdsong_background_rotates_commons_media_without_osc(tmp_path):
    birdsong = FakeBirdsong()
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        birdsong_client=birdsong,
    )
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        [],
        {
            "event_1": "none",
            "event_2": "none",
            "event_3": "none",
            "background": "birdsong",
        },
    )
    app.state.service.renderer.update_layer = lambda *_args, **_kwargs: pytest.fail(
        "recorded birdsong should be rendered by the web media player"
    )

    kinds = asyncio.run(app.state.service.play_next_ambient_layers())

    assert kinds == ("birdsong",)
    assert birdsong.indices == [0]
    emitted = app.state.service._emitted_cues[-1]
    assert emitted["role"] == "background"
    assert emitted["instrument"] == "birdsong"
    assert emitted["event"]["traits"]["commons_page_id"] == 42


def test_event_history_returns_newest_records_with_small_limit(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    now = time.time()
    app.state.service.store.add_events(
        tuple(
            GaiaEvent("usgs", f"event-{index}", "earthquake", now + index)
            for index in range(5)
        )
    )

    history = asyncio.run(app.state.service.recent_events(hours=1, limit=2))

    assert [item["event_id"] for item in history] == ["event-4", "event-3"]


def test_event_history_publishes_background_only_when_visited_and_changed(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    now = time.time()
    amazon_old = GaiaEvent(
        "open_meteo_storm", "amazon-old", "storm_potential", now - 120,
        strength=0.2, traits={"place": "Amazon Basin", "cape_jkg": 700},
    )
    amazon_same = GaiaEvent(
        "open_meteo_storm", "amazon-same", "storm_potential", now - 60,
        strength=0.2, traits={"place": "Amazon Basin", "cape_jkg": 700},
    )
    amazon_new = GaiaEvent(
        "open_meteo_storm", "amazon-new", "storm_potential", now - 30,
        strength=0.6, traits={"place": "Amazon Basin", "cape_jkg": 1800},
    )
    caribbean = GaiaEvent(
        "open_meteo_storm", "caribbean", "storm_potential", now - 20,
        strength=0.4, traits={"place": "Caribbean", "cape_jkg": 1200},
    )
    swell = GaiaEvent(
        "open_meteo_marine", "bundoran-swell", "ocean_swell", now - 10,
        strength=0.5,
        traits={"place": "Bundoran", "swell_height_m": 3.0, "swell_period_s": 12.0},
    )
    swell_same = GaiaEvent(
        "open_meteo_marine", "bundoran-swell-same", "ocean_swell", now - 5,
        strength=0.5,
        traits={
            "place": "Bundoran", "swell_height_m": 3.0,
            "swell_period_s": 12.0, "sea_level_msl_m": 0.8,
        },
    )
    app.state.service.store.add_events(
        (
            amazon_old,
            amazon_same,
            amazon_new,
            caribbean,
            swell,
            swell_same,
            GaiaEvent(
                "open_meteo_marine", "nazare-high", "tide_turn", now - 100,
                traits={"place": "Nazaré", "tide_state": "high"},
            ),
            GaiaEvent(
                "open_meteo_marine", "nazare-low", "tide_turn", now - 20,
                traits={"place": "Nazaré", "tide_state": "low"},
            ),
            GaiaEvent("usgs", "quake-1", "earthquake", now - 90),
            GaiaEvent("usgs", "quake-2", "earthquake", now - 10),
        )
    )

    initial = asyncio.run(app.state.service.recent_events(hours=1, limit=100))
    assert {item["event_id"] for item in initial} == {
        "nazare-high", "nazare-low", "quake-1", "quake-2"
    }

    app.state.service._record_emitted_cue(
        ScoreCue(0, amazon_old, 60, 80), "storm_potential", publish_background=True
    )
    first_publish_time = next(
        iter(app.state.service._published_background_state.values())
    )["published_at"]
    app.state.service._record_emitted_cue(
        ScoreCue(0, amazon_same, 60, 80), "storm_potential", publish_background=True
    )

    unchanged = asyncio.run(app.state.service.recent_events(hours=1, limit=100))
    assert "amazon-old" in {item["event_id"] for item in unchanged}
    assert "amazon-same" not in {item["event_id"] for item in unchanged}
    assert next(iter(app.state.service._published_background_state.values()))[
        "published_at"
    ] == first_publish_time

    for event, instrument in (
        (amazon_new, "storm_potential"),
        (caribbean, "storm_potential"),
        (swell, "ocean_swell"),
    ):
        app.state.service._record_emitted_cue(
            ScoreCue(0, event, 60, 80), instrument, publish_background=True
        )
    app.state.service._record_emitted_cue(
        ScoreCue(0, swell_same, 60, 80), "ocean_swell", publish_background=True
    )
    app.state.service._record_emitted_cue(
        ScoreCue(
            0,
            GaiaEvent(
                "usgs", "later-quake", "earthquake", now,
                traits={"place": "Quake Ridge"},
            ),
            60,
            80,
        ),
        "earthquake",
    )
    app.state.service._record_emitted_cue(
        ScoreCue(
            0,
            GaiaEvent(
                "noaa_glm", "later-flash", "lightning_flash", now + 1,
                traits={"place": "Atlantic flash"},
            ),
            60,
            80,
        ),
        "lightning_glass",
    )

    history = asyncio.run(app.state.service.recent_events(hours=1, limit=100))

    assert {item["event_id"] for item in history} == {
        "amazon-new", "caribbean", "bundoran-swell",
        "nazare-high", "nazare-low", "quake-1", "quake-2",
    }
    amazon = next(item for item in history if item["event_id"] == "amazon-new")
    assert amazon["traits"]["cape_jkg"] == 1800
    assert "bundoran-swell-same" not in {item["event_id"] for item in history}
    status = asyncio.run(app.state.service.status())
    assert status["cues"]["latest_location"]["name"] == "Bundoran"
    assert status["cues"]["latest_background_location"]["name"] == "Bundoran"
    assert status["cues"]["latest_background_event"]["event_id"] == "bundoran-swell-same"
    assert status["cues"]["latest_event"]["event_id"] == "later-flash"
    assert status["cues"]["latest_lightning_event"]["event_id"] == "later-flash"
    assert status["cues"]["latest_earthquake_event"]["event_id"] == "later-quake"
    cues = asyncio.run(app.state.service.emitted_cues(after=0))["cues"]
    assert [cue["history_updated"] for cue in cues[:2]] == [True, False]

    swell_with_temperature = GaiaEvent(
        "open_meteo_marine", "bundoran-swell-temperature", "ocean_swell", now,
        strength=swell.strength,
        traits={**swell_same.traits, "sea_surface_temperature_c": 14.4},
    )
    app.state.service._record_emitted_cue(
        ScoreCue(0, swell_with_temperature, 60, 80), "ocean_swell", publish_background=True
    )
    history = asyncio.run(app.state.service.recent_events(hours=1, limit=100))
    latest_swell = next(item for item in history if item["kind"] == "ocean_swell")
    assert latest_swell["traits"]["sea_surface_temperature_c"] == 14.4


def test_status_retains_captured_earthquake_with_event_sounds_disabled(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    service = app.state.service
    assert service._emitted_cues.maxlen == 10000
    slots = {"background": "dolphin_calls", "event_1": "none", "event_2": "none", "event_3": "none"}
    service.apply_audio_settings(["usgs"], slots)
    service.playback.start()
    quake = GaiaEvent(
        "usgs", "retained-quake", "earthquake", 1234,
        latitude=12.3, longitude=45.6,
        traits={"place": "Retained Ridge", "magnitude": 4.2},
    )
    service.store.add_events((quake,))
    service.renderer.play = lambda *_args: pytest.fail("Disabled event must not reach the renderer")

    assert asyncio.run(service._play_live_event(quake)) == 0
    status = asyncio.run(service.status())

    assert status["live"]["instrument_slots"] == slots
    assert status["cues"]["latest_event"] is None
    assert status["cues"]["latest_earthquake_event"]["event_id"] == "retained-quake"


def test_event_history_includes_older_event_emitted_inside_window(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.playback.start()
    event = GaiaEvent(
        "usgs",
        "older-but-just-heard",
        "earthquake",
        time.time() - 10800,
        strength=0.6,
        traits={"place": "Test Ridge"},
    )
    app.state.service.store.add_events((event,))
    app.state.service.renderer.play = lambda cue, instrument=None: True

    asyncio.run(app.state.service._play_live_event(event))
    history = asyncio.run(app.state.service.recent_events(hours=1))

    assert [item["event_id"] for item in history] == ["older-but-just-heard"]
    assert history[0]["emitted_at"] is not None


def test_audio_settings_persist_and_update_live_renderer(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    monkeypatch.setattr(app.state.service.renderer, "set_volumes", lambda volumes: None)

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/audio",
            json={
                "enabled_sources": [],
                "instrument_slots": {
                    "event_1": "seismic_bells",
                    "event_2": "earthquake",
                    "event_3": "none",
                    "background": "storm_potential",
                },
                "units": "imperial",
                "instrument_volumes": {
                    "event_1": 0.8,
                    "event_2": 0.65,
                    "event_3": 0.35,
                    "background": 0.5,
                },
                "lightning_sample_rate": 7,
            },
        )
        capture = client.post("/api/capture", json={})
        home = client.get("/")

    assert response.status_code == 200
    assert response.json()["instrument_slots"] == {
        "event_1": "seismic_bells",
        "event_2": "earthquake",
        "event_3": "none",
        "background": "storm_potential",
    }
    assert 'data-status-field="sound-title">Storm Outlook</span>' in home.text
    assert response.json()["units"] == "imperial"
    assert response.json()["instrument_volumes"] == {
        "event_1": 0.8,
        "event_2": 0.65,
        "event_3": 0.35,
        "background": 0.5,
    }
    assert response.json()["lightning_sample_rate"] == 7
    assert app.state.service.glm.sonification_sample_stride == 7
    assert app.state.config.units == "imperial"
    assert app.state.config.instruments_for_event("earthquake") == (
        "seismic_bells", "earthquake"
    )
    assert app.state.service.renderer.instrument_mappings == {
        "earthquake": "none",
        "ocean_swell": "none",
        "tide_turn": "none",
        "storm_potential": "storm_potential",
        "birdsong": "none",
        "frog_calls": "none",
        "whale_song": "none",
        "dolphin_calls": "none",
        "bear_calls": "none",
        "feline_calls": "none",
        "canine_calls": "none",
        "elephant_calls": "none",
        "primate_calls": "none",
        "waterfall": "none",
    }
    assert app.state.service._voices_for_kind("storm_potential") == (
        ("storm_potential", 0.5),
    )
    assert capture.json()["disabled"] is True
    assert '"background": "storm_potential"' in (
        tmp_path / "config.json"
    ).read_text(encoding="utf-8")
    assert '"lightning_sample_rate": 7' in (
        tmp_path / "config.json"
    ).read_text(encoding="utf-8")
    assert '"units": "imperial"' in (
        tmp_path / "config.json"
    ).read_text(encoding="utf-8")
    assert '"event_3": 0.35' in (
        tmp_path / "config.json"
    ).read_text(encoding="utf-8")


def test_birdsong_source_setup_and_disable_preserve_instrument(tmp_path):
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture").save(tmp_path / "config.json")
    birdsong = FakeBirdsong()
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(),
                     birdsong_client=birdsong)
    with TestClient(app) as client:
        home = client.get("/").text
        sources = home.split('data-pane="sources"', 1)[1].split('</section>', 1)[0]
        instruments = home.split('data-pane="instruments"', 1)[1].split('</section>', 1)[0]
        for control in ("sourceBirdsong", "birdsongProvider", "xenoCantoApiKey"):
            assert f'id="{control}"' in sources
            assert f'id="{control}"' not in instruments
        assert 'aria-label="Birdsong"' in sources
        assert '/static/sound-birdsong.svg' in sources
        assert 'value="birdsong"' in instruments
        assert app.state.config.birdsong_enabled is True
        slots = {"event_1": "none", "event_2": "none", "event_3": "none",
                 "background": "birdsong"}
        payload = {"enabled_sources": [], "instrument_slots": slots,
                   "birdsong_enabled": False}
        result = client.put("/api/settings/audio", json=payload)
        assert result.status_code == 200
        assert result.json()["birdsong_enabled"] is False
        assert result.json()["instrument_slots"]["background"] == "birdsong"
        assert AppConfig.load(tmp_path / "config.json").birdsong_enabled is False
        app.state.service.playback.start()
        assert asyncio.run(app.state.service.play_next_ambient_layers()) == ()
        with pytest.raises(ValueError, match="Enable Birdsong in Sound Sources"):
            asyncio.run(app.state.service.preview_instrument("birdsong", "birdsong"))
        assert birdsong.indices == []
        payload["birdsong_enabled"] = True
        assert client.put("/api/settings/audio", json=payload).status_code == 200
        assert asyncio.run(app.state.service.play_next_ambient_layers()) == ("birdsong",)
        assert birdsong.indices == [0]


def test_xeno_canto_settings_hide_credentials_and_switch_provider(tmp_path):
    from gaiascapes_host.commons_birdsong import CommonsBirdsongClient
    from gaiascapes_host.xeno_canto import XenoCantoClient

    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        payload = {"enabled_sources": [], "instrument_slots": app.state.config.instrument_slots(),
                   "birdsong_provider": "xeno_canto"}
        assert client.put("/api/settings/audio", json=payload).status_code == 422
        payload["xeno_canto_api_key"] = "private-xc-key"
        result = client.put("/api/settings/audio", json=payload)
        assert result.status_code == 200
        assert result.json()["xeno_canto_credentials_configured"]
        assert isinstance(app.state.service.birdsong, XenoCantoClient)
        public = client.get("/api/config")
        assert "xeno_canto_api_key" not in public.json()
        for response in (result, public, client.get("/")):
            assert "private-xc-key" not in response.text
        payload.update(birdsong_provider="wikimedia_commons", xeno_canto_api_key="")
        assert client.put("/api/settings/audio", json=payload).status_code == 200
        assert isinstance(app.state.service.birdsong, CommonsBirdsongClient)
        assert app.state.config.xeno_canto_api_key == "private-xc-key"
    assert "private-xc-key" in (tmp_path / "config.json").read_text()


def test_eumetsat_credentials_enable_source_without_api_or_html_disclosure(tmp_path):
    event = GaiaEvent(
        "eumetsat_mtg_li", "mtg-one", "lightning_flash", time.time(),
        latitude=5.0, longitude=20.0, strength=0.7,
    )
    mtg_li = FakeMtgLi((event,))
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        mtg_li_client=mtg_li,
    )

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/audio",
            json={
                "enabled_sources": ["eumetsat_mtg_li"],
                "instrument_slots": app.state.config.instrument_slots(),
                "eumetsat_consumer_key": "private-key",
                "eumetsat_consumer_secret": "private-secret",
            },
        )
        capture = client.post("/api/capture")
        public_config = client.get("/api/config")
        home = client.get("/")

    assert response.status_code == 200
    assert response.json()["eumetsat_credentials_configured"] is True
    assert capture.json()["received"] == 1
    assert public_config.json()["eumetsat_credentials_configured"] is True
    assert "eumetsat_consumer_key" not in public_config.json()
    assert "eumetsat_consumer_secret" not in public_config.json()
    assert "private-key" not in home.text
    assert "private-secret" not in home.text
    assert 'id="sourceMtgLi"' in home.text
    assert 'placeholder="Saved — enter only to replace"' in home.text
    assert mtg_li.consumer_key == "private-key"
    assert mtg_li.consumer_secret == "private-secret"
    saved = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert '"eumetsat_consumer_key": "private-key"' in saved
    assert '"eumetsat_consumer_secret": "private-secret"' in saved


def test_forecast_location_editor_renders_and_persists_catalogs(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    ocean = [dict(location) for location in app.state.config.ocean_swell_locations]
    storm = [dict(location) for location in app.state.config.storm_outlook_locations]
    ocean[0] = {
        "name": "Custom Gulf of Maine",
        "latitude": 43.5,
        "longitude": -68.5,
    }

    with TestClient(app) as client:
        home = client.get("/")
        response = client.put(
            "/api/settings/locations",
            json={
                "ocean_swell_locations": ocean,
                "storm_outlook_locations": storm,
            },
        )

    assert 'data-settings-pane="locations"' in home.text
    assert 'id="forecastLocationMap"' in home.text
    assert 'id="forecastLocationList"' in home.text
    assert response.status_code == 200
    assert response.json()["ocean_swell_locations"][0]["name"] == "Custom Gulf of Maine"
    assert app.state.service.marine.locations[0][0].startswith("swell-1-")
    assert app.state.service.marine.locations[0][1:] == (
        "Custom Gulf of Maine", 43.5, -68.5,
    )
    saved = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert '"name": "Custom Gulf of Maine"' in saved


def test_forecast_location_settings_reject_incomplete_catalog(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    original = [dict(location) for location in app.state.config.ocean_swell_locations]

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/locations",
            json={
                "ocean_swell_locations": original[:-1],
                "storm_outlook_locations": app.state.config.storm_outlook_locations,
            },
        )

    assert response.status_code == 422
    assert app.state.config.ocean_swell_locations == original


def test_forecast_location_move_immediately_prunes_old_map_record(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.store.add_events(
        (
            GaiaEvent(
                "open_meteo_marine", "gold-coast-old", "ocean_swell", time.time(),
                latitude=-28.04, longitude=153.62,
                traits={"place": "Gold Coast, Australia"},
            ),
        )
    )
    ocean = [dict(location) for location in app.state.config.ocean_swell_locations]
    ocean[7]["latitude"] = -31.32
    ocean[7]["longitude"] = 115.29

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/locations",
            json={
                "ocean_swell_locations": ocean,
                "storm_outlook_locations": app.state.config.storm_outlook_locations,
            },
        )
        events = client.get("/api/events")

    assert response.status_code == 200
    assert response.json()["pruned"] == 1
    assert events.json()["events"] == []


def test_invalid_instrument_does_not_replace_live_mapping(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/audio",
            json={
                "enabled_sources": ["usgs"],
                "instrument_slots": {
                    "event_1": "not_a_synth",
                    "event_2": "tidal_bell",
                    "background": "ocean_swell",
                },
            },
        )

    assert response.status_code == 422
    assert app.state.config.event_instruments["event_1"] == "earthquake"
    assert app.state.service.renderer.instrument_mappings["earthquake"] == "none"


def test_audio_settings_allow_silencing_each_event_kind(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.renderer.active_layers.update(
        {"ocean_swell", "storm_potential"}
    )
    stopped = []

    def stop_layer(kind, release=3.0):
        stopped.append(kind)
        app.state.service.renderer.active_layers.discard(kind)
        return True

    app.state.service.renderer.stop_layer = stop_layer

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/audio",
            json={
                "enabled_sources": ["usgs"],
                "instrument_slots": {
                    "event_1": "none",
                    "event_2": "none",
                    "background": "none",
                },
            },
        )

    assert response.status_code == 200
    assert set(response.json()["instrument_slots"].values()) == {"none"}
    assert set(response.json()["event_instruments"].values()) == {"none"}
    assert set(app.state.service.renderer.instrument_mappings.values()) == {"none"}
    assert app.state.service.renderer.active_layers == set()
    assert {"ocean_swell", "storm_potential"}.issubset(stopped)


def test_instrument_preview_plays_and_adds_event_to_history(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument))
    )

    with TestClient(app) as client:
        initial_cues = client.get("/api/cues")
        response = client.post(
            "/api/instruments/preview", json={"instrument": "seismic_bells"}
        )
        emitted = client.get("/api/cues", params={"after": 0})
        history = client.get("/api/events")
        status = client.get("/api/status")

    assert initial_cues.json() == {"latest_sequence": 0, "cues": []}
    assert response.json() == {
        "played": True, "instrument": "seismic_bells", "kind": "earthquake"
    }
    assert played[0][0].kind == "earthquake"
    assert played[0][0].velocity == 116
    assert played[0][0].duration == 2.4
    assert played[0][0].event.traits["magnitude"] == 6.0
    assert played[0][1] == "seismic_bells"
    assert emitted.json()["latest_sequence"] == 1
    assert emitted.json()["cues"][0]["instrument"] == "seismic_bells"
    assert emitted.json()["cues"][0]["volume"] == 1.0
    assert emitted.json()["cues"][0]["role"] == "event"
    assert emitted.json()["cues"][0]["event"]["kind"] == "earthquake"
    assert emitted.json()["cues"][0]["event"]["traits"]["magnitude"] == 6.0
    assert history.json()["events"][0]["instrument"] == "seismic_bells"
    assert history.json()["events"][0]["provider"] == "preview"
    assert status.json()["history"]["event_count"] == 1
    assert status.json()["cues"]["latest_location"] == {
        "name": "Earthquake preview",
        "latitude": 18.0,
        "longitude": -35.0,
    }
    assert status.json()["cues"]["latest_background_location"] is None
    assert status.json()["cues"]["latest_event_sounds"] == ["seismic_bells"]


def test_earthquake_preview_plays_magnitude_five_earthquake_after_eruption(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    played = []

    def render(cue, instrument):
        played.append((cue, instrument, time.monotonic()))

    monkeypatch.setattr(app.state.service.renderer, "play", render)

    with TestClient(app) as client:
        response = client.post("/api/instruments/preview", json={
            "instrument": "earthquake", "volume": .4, "output_channel": "event_2",
        })
        assert response.json() == {
            "played": True, "instrument": "earthquake", "kind": "earthquake",
        }
        assert client.get("/api/status").json()["cues"]["latest_event_sounds"] == [
            "volcanic_eruption", "earthquake",
        ]
        assert len(client.get("/api/events").json()["events"]) == 1

    (eruption, eruption_voice, eruption_started), (quake, quake_voice, quake_started) = played
    assert (eruption_voice, quake_voice) == ("volcanic_eruption", "earthquake")
    assert (eruption.pitch, eruption.velocity, eruption.duration, eruption.pan) == (40, 100, 8.0, 0.0)
    assert quake_started - eruption_started >= eruption.duration
    assert quake.event.traits["magnitude"] == 5.0
    assert quake.event.strength == .75
    assert quake.duration == pytest.approx(5.55)
    for cue in (eruption, quake):
        assert cue.gain == pytest.approx(.16)
        assert cue.output_channel == "event_2"


def test_instrument_preview_uses_unsaved_slider_volume(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(cue) or True
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={
                "kind": "lightning_flash",
                "instrument": "lightning_glass",
                "volume": 0.25,
            },
        )
        emitted = client.get("/api/cues", params={"after": 0}).json()["cues"]

    assert response.status_code == 200
    assert played[0].velocity == 116
    assert played[0].gain == .25 ** 2
    assert emitted[0]["volume"] == 0.25


def test_440_hz_test_tone_preview_routes_as_an_event(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument)) or True
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"instrument": "test_tone", "volume": 0.5},
        )

    assert response.json() == {
        "played": True,
        "instrument": "test_tone",
        "kind": "earthquake",
    }
    assert played[0][1] == "test_tone"
    assert played[0][0].velocity == 116
    assert played[0][0].gain == .5 ** 2


def test_natural_thunder_preview_routes_to_lightning(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument)) or True
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"instrument": "natural_thunder", "volume": 0.4},
        )
        history = client.get("/api/events").json()["events"]

    assert response.json() == {
        "played": True,
        "instrument": "natural_thunder",
        "kind": "lightning_flash",
    }
    assert played[0][0].kind == "lightning_flash"
    assert played[0][1] == "natural_thunder"
    assert history == []


def test_event_history_identifies_seismic_bell_voice(tmp_path):
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture").save(tmp_path / "config.json")
    event = GaiaEvent(
        "usgs", "bell-event", "earthquake", time.time(), strength=0.7
    )
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs((event,)))

    with TestClient(app) as client:
        client.post("/api/capture", json={})
        client.put(
            "/api/settings/audio",
            json={
                "enabled_sources": ["usgs"],
                "instrument_slots": {
                    "event_1": "seismic_bells",
                    "event_2": "tidal_bell",
                    "background": "ocean_swell",
                },
            },
        )
        history = client.get("/api/events").json()["events"]

    assert history[0]["instrument"] == "seismic_bells"


def test_independent_event_slots_follow_the_selected_voice_source(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        ["usgs", "open_meteo_marine"],
        {
            "event_1": "tidal_bell",
            "event_2": "seismic_bells",
            "event_3": "earthquake",
            "background": "none",
        },
    )
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue.kind, instrument))
    )
    now = time.time()

    asyncio.run(
        app.state.service._play_live_event(
            GaiaEvent("usgs", "quake", "earthquake", now, strength=0.6)
        )
    )
    asyncio.run(
        app.state.service._play_live_event(
            GaiaEvent("open_meteo_marine", "tide", "tide_turn", now, strength=0.5)
        )
    )

    assert played == [
        ("earthquake", "seismic_bells"),
        ("earthquake", "earthquake"),
        ("tide_turn", "tidal_bell"),
    ]


def test_strong_live_earthquake_uses_seven_second_cue(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        ["usgs"],
        {
            "event_1": "earthquake",
            "event_2": "none",
            "event_3": "none",
            "background": "none",
        },
    )
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument)) or True
    )

    asyncio.run(
        app.state.service._play_live_event(
            GaiaEvent("usgs", "strong-quake", "earthquake", time.time(), strength=1.0)
        )
    )

    assert len(played) == 1
    assert played[0][0].duration == 7.0
    assert played[0][1] == "earthquake"


def test_matching_duplicate_slots_each_emit_a_cue(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        ["usgs"],
        {
            "event_1": "seismic_bells",
            "event_2": "seismic_bells",
            "background": "none",
        },
    )
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(instrument)
    )

    asyncio.run(
        app.state.service._play_live_event(
            GaiaEvent("usgs", "quake", "earthquake", time.time(), strength=0.6)
        )
    )

    assert played == ["seismic_bells", "seismic_bells"]
    assert app.state.service.continuous_played_count == 2
    status = asyncio.run(app.state.service.status())
    assert status["cues"]["latest_event_sounds"] == [
        "seismic_bells", "seismic_bells"
    ]


def test_replay_cue_count_reflects_independent_matching_slots(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.apply_audio_settings(
        ["usgs"],
        {
            "event_1": "seismic_bells",
            "event_2": "seismic_bells",
            "background": "none",
        },
    )
    now = time.time()
    app.state.service.store.add_events(
        (
            GaiaEvent("usgs", "quake", "earthquake", now - 1),
            GaiaEvent("open_meteo_marine", "tide", "tide_turn", now - 1),
        )
    )

    result = asyncio.run(
        app.state.service.replay(hours=0.05, performance_seconds=1)
    )

    assert result["event_count"] == 2
    assert result["cue_count"] == 2


def test_tidal_tone_preview_matches_live_and_replayed_turns(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    service = app.state.service
    app.state.config.event_instruments["event_2"] = "tidal_bell"
    app.state.config.instrument_volumes["event_2"] = 0.5
    rendered = []
    service.renderer.play = lambda cue, instrument: rendered.append((cue, instrument))

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"instrument": "tidal_bell", "volume": 0.5, "output_channel": "event_2"},
        )
        history = client.get("/api/events").json()["events"]
        count = client.get("/api/status").json()["history"]["event_count"]

    assert response.status_code == 200
    assert count == 1
    assert history[0]["kind"] == "tide_turn"
    assert history[0]["instrument"] == "tidal_bell"

    event = GaiaEvent(
        "open_meteo_marine", "low-tide", "tide_turn", time.time(),
        latitude=-45, longitude=165, strength=0.2, traits={"tide_state": "low"},
    )

    async def play_turn():
        service.playback.start()
        assert await service._play_live_event(event) == 1
        await service.player.start((ScoreCue(0, event, pitch=48, velocity=41, duration=0.5, pan=0.9),))
        await asyncio.wait_for(service.player._task, timeout=1)

    asyncio.run(play_turn())
    assert len(rendered) == 3
    for cue, instrument in rendered:
        assert instrument == "tidal_bell"
        assert (cue.pitch, cue.velocity, cue.duration, cue.pan) == (50, 116, 2.4, 0.0)
        assert (cue.gain, cue.output_channel) == (0.25, "event_2")
    assert all(cue.event is event for cue, _ in rendered[1:])


def test_lightning_glass_preview_stays_out_of_history_and_event_sounds(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.renderer.play = lambda cue, instrument=None: True

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"kind": "lightning_flash", "instrument": "lightning_glass"},
        )
        history = client.get("/api/events").json()["events"]
        status = client.get("/api/status").json()

    assert response.status_code == 200
    assert history == []
    assert status["history"]["event_count"] == 0
    assert status["cues"]["latest_event_sounds"] == []


def test_glm_capture_reports_raw_counts_and_sounds_each_satellite(
    tmp_path, caplog, monkeypatch
):
    now = time.time()
    flashes = (
        GaiaEvent(
            "noaa_glm", "east", "lightning_flash", now,
            latitude=0, longitude=-75, strength=0.8,
            traits={"satellite": "GOES-19", "magnitude": 6.0},
        ),
        GaiaEvent(
            "noaa_glm", "west", "lightning_flash", now,
            latitude=0, longitude=-140, strength=0.7,
            traits={"satellite": "GOES-18", "magnitude": 5.5},
        ),
    )
    glm = FakeGlm(flashes, raw_count=389)
    glm.last_selected_flash_count = 557
    app = create_app(
        tmp_path, auto_capture=False, usgs_client=FakeUsgs(), glm_client=glm
    )
    app.state.config.event_instruments.update(event_2="none", event_3="lightning_glass")
    app.state.service.playback.start()
    app.state.config.live_mode = "continuous"
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument)) or True
    )

    monkeypatch.setattr(service, "GLM_SONIFICATION_TIME_SCALE", 0.0)

    async def capture_and_finish_sonification():
        with caplog.at_level("INFO", logger="uvicorn.error"):
            result = await app.state.service.capture_glm_once()
            await app.state.service._glm_sonification_task
        return result, await app.state.service.status()

    result, status = asyncio.run(capture_and_finish_sonification())
    history = asyncio.run(app.state.service.recent_events(hours=1))

    assert result == {"received": 2, "raw_flashes": 389, "inserted": 2, "pruned": 0}
    assert [instrument for _cue, instrument in played] == [
        "lightning_glass", "lightning_glass"
    ]
    assert min(cue.pitch for cue, _instrument in played) >= 52
    assert max(cue.pitch for cue, _instrument in played) <= 61
    assert len({cue.pitch for cue, _instrument in played}) > 1
    assert status["glm"]["raw_flash_count"] == 389
    assert status["history"]["event_count"] == 0
    assert status["cues"]["latest_event_sounds"] == []
    assert history == ()
    assert (
        "NOAA GLM update: 2 granules, 389 raw flashes, 2 sampled, "
        "2 new (safety limit: 557 selected reduced to 2); 2 sonified"
    ) in caplog.text
    assert len(caplog.records) == 1
    assert "playback dispatched" in caplog.text


def test_mtg_capture_schedules_each_flash_once_on_delayed_timeline(
    tmp_path, monkeypatch
):
    now = time.time()
    flashes = tuple(
        GaiaEvent(
            "eumetsat_mtg_li",
            f"mtg-{index}",
            "lightning_flash",
            now + (index / 100),
            latitude=index,
            longitude=20 + index,
            strength=0.6 + (index / 10),
            traits={"product": "mtg-product-one", "flash_id": index},
        )
        for index in range(3)
    )
    mtg_li = FakeMtgLi(flashes)
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        mtg_li_client=mtg_li,
    )
    app.state.config.event_instruments.update(event_2="none", event_3="lightning_glass")
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        ["eumetsat_mtg_li"],
        app.state.config.instrument_slots(),
        eumetsat_consumer_key="key",
        eumetsat_consumer_secret="secret",
    )
    app.state.config.live_mode = "continuous"
    monkeypatch.setattr(service, "MTG_PRESENTATION_DELAY_SECONDS", 0.0)
    monkeypatch.setattr(service, "MTG_LATE_EVENT_TOLERANCE_SECONDS", 60.0)
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue.event.event_id, instrument))
        or True
    )

    async def capture_and_finish_timeline():
        result = await app.state.service.capture_once()
        duplicate_started = app.state.service._start_mtg_sonification(flashes)
        await asyncio.gather(*tuple(app.state.service._mtg_sonification_tasks))
        return result, duplicate_started, await app.state.service.status()

    result, duplicate_started, status = asyncio.run(capture_and_finish_timeline())

    assert result["received"] == 3
    assert [event_id for event_id, _instrument in played] == [
        "mtg-0", "mtg-1", "mtg-2"
    ]
    assert {instrument for _event_id, instrument in played} == {"lightning_glass"}
    assert duplicate_started is False
    assert status["mtg_li"]["presentation_mode"] == "delayed_once"
    assert status["mtg_li"]["last_scheduled_count"] == 3
    assert status["mtg_li"]["played_count"] == 3
    assert status["mtg_li"]["skipped_late_count"] == 0
    assert status["mtg_li"]["active_timeline_count"] == 0


def test_mtg_timeline_skips_late_flashes_instead_of_bursting(tmp_path, monkeypatch):
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        mtg_li_client=FakeMtgLi(),
    )
    app.state.service.playback.start()
    app.state.service.apply_audio_settings(
        ["eumetsat_mtg_li"],
        app.state.config.instrument_slots(),
        eumetsat_consumer_key="key",
        eumetsat_consumer_secret="secret",
    )
    app.state.config.live_mode = "continuous"
    monkeypatch.setattr(service, "MTG_PRESENTATION_DELAY_SECONDS", 0.0)
    monkeypatch.setattr(service, "MTG_LATE_EVENT_TOLERANCE_SECONDS", 0.0)
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(cue.event.event_id) or True
    )
    old_events = tuple(
        GaiaEvent(
            "eumetsat_mtg_li",
            f"late-{index}",
            "lightning_flash",
            time.time() - 30,
            traits={"product": "late-product"},
        )
        for index in range(2)
    )

    asyncio.run(app.state.service._run_mtg_sonification(old_events))

    assert played == []
    assert app.state.service.mtg_played_count == 0
    assert app.state.service.mtg_skipped_late_count == 2


def test_glm_sonification_can_play_a_hundred_hidden_notes(tmp_path, monkeypatch):
    app = create_app(
        tmp_path, auto_capture=False, usgs_client=FakeUsgs(), glm_client=FakeGlm()
    )
    app.state.config.event_instruments.update(event_2="none", event_3="lightning_glass")
    app.state.service.playback.start()
    app.state.config.live_mode = "continuous"
    app.state.config.instrument_volumes["event_3"] = 0.2
    monkeypatch.setattr(service, "GLM_SONIFICATION_TIME_SCALE", 0.0)
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append((cue, instrument)) or True
    )
    flashes = tuple(
        GaiaEvent(
            "noaa_glm", f"flash-{index}", "lightning_flash", time.time() + index / 10,
            latitude=(index % 80) - 40,
            longitude=(index * 17 % 360) - 180,
            strength=0.35 + ((index % 60) / 100),
            traits={"flash_id": index, "satellite": "GOES-19"},
        )
        for index in range(100)
    )

    asyncio.run(app.state.service._run_glm_sonification(flashes))
    status = asyncio.run(app.state.service.status())

    assert len(played) == 100
    assert len({cue.pitch for cue, _instrument in played}) >= 12
    assert {instrument for _cue, instrument in played} == {"lightning_glass"}
    assert {cue["volume"] for cue in app.state.service._emitted_cues} == {0.2}
    assert status["history"]["event_count"] == 0
    assert status["cues"]["latest_event_sounds"] == []


def test_glm_replays_last_flash_field_when_no_new_granule_arrives(
    tmp_path, caplog, monkeypatch
):
    now = time.time()
    flashes = (
        GaiaEvent(
            "noaa_glm", "repeat-east", "lightning_flash", now,
            latitude=12, longitude=-72, strength=0.7,
        ),
        GaiaEvent(
            "noaa_glm", "repeat-west", "lightning_flash", now + 0.2,
            latitude=28, longitude=-140, strength=0.8,
        ),
    )
    glm = FakeGlm(flashes, raw_count=2)
    app = create_app(
        tmp_path, auto_capture=False, usgs_client=FakeUsgs(), glm_client=glm
    )
    app.state.service.playback.start()
    app.state.config.live_mode = "continuous"
    monkeypatch.setattr(service, "GLM_SONIFICATION_TIME_SCALE", 0.0)
    played = []
    app.state.service.renderer.play = (
        lambda cue, instrument=None: played.append(cue.event.event_id) or True
    )

    async def capture_new_then_unchanged():
        await app.state.service.capture_glm_once()
        await app.state.service._glm_sonification_task
        glm.events = ()
        glm.last_raw_flash_count = 0
        glm.last_granule_count = 0
        with caplog.at_level("INFO", logger="uvicorn.error"):
            result = await app.state.service.capture_glm_once()
            await app.state.service._glm_sonification_task
        return result, await app.state.service.status()

    result, status = asyncio.run(capture_new_then_unchanged())

    assert result == {"received": 0, "raw_flashes": 0, "inserted": 0, "pruned": 0}
    assert played == ["repeat-east", "repeat-west", "repeat-east", "repeat-west"]
    assert status["glm"]["replaying_cached_field"] is True
    assert status["glm"]["cached_flash_count"] == 2
    assert (
        "replaying previous field; waiting for new granules; 2 sonified"
        in caplog.text
    )


def test_recent_glm_field_is_restored_from_persistent_history(tmp_path):
    now = time.time()
    first = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    first.state.service.store.add_events(
        (
            GaiaEvent(
                "noaa_glm", "persisted-a", "lightning_flash", now - 5,
                latitude=10, longitude=-60, strength=0.5,
            ),
            GaiaEvent(
                "noaa_glm", "persisted-b", "lightning_flash", now,
                latitude=11, longitude=-61, strength=0.6,
            ),
        ),
        ingested_at=now,
    )

    restarted = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    assert [
        event.event_id
        for event in restarted.state.service._last_glm_sonification_events
    ] == ["persisted-a", "persisted-b"]


def test_continuous_mode_stops_forecast_layers_after_fallback_expires(tmp_path):
    old = time.time() - service.FORECAST_FALLBACK_MAX_AGE_SECONDS - 1
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.config.event_instruments.update(background="ocean_swell", event_2="tidal_bell")
    app.state.service.store.add_events(
        (
            GaiaEvent(
                "open_meteo_marine", "stale-swell", "ocean_swell", old,
                latitude=1, longitude=2, strength=0.5,
                traits={"place": "Stale Coast"},
            ),
        )
    )
    app.state.service.renderer.active_layers.add("ocean_swell")
    stopped = []
    app.state.service.renderer.stop_layer = (
        lambda kind: stopped.append(kind) or True
    )

    selected = asyncio.run(app.state.service.play_next_ambient_layers())

    assert selected == ()
    assert "ocean_swell" in stopped


def test_background_preview_does_not_add_captured_event(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.renderer.play = lambda cue, instrument=None: True

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"kind": "ocean_swell", "instrument": "ocean_swell"},
        )
        emitted = client.get("/api/cues", params={"after": 0}).json()["cues"]
        count = client.get("/api/status").json()["history"]["event_count"]

    assert response.status_code == 200
    assert count == 0
    assert emitted[0]["role"] == "background"


def test_birdsong_preview_emits_cached_media_without_osc(tmp_path):
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture").save(tmp_path / "config.json")
    birdsong = FakeBirdsong()
    app = create_app(
        tmp_path,
        auto_capture=False,
        usgs_client=FakeUsgs(),
        birdsong_client=birdsong,
    )
    app.state.service.renderer.play = lambda *_args: pytest.fail(
        "birdsong preview should use the web media player"
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/instruments/preview",
            json={"kind": "birdsong", "instrument": "birdsong", "volume": 0.4},
        )
        emitted = client.get("/api/cues", params={"after": 0}).json()["cues"]
        count = client.get("/api/status").json()["history"]["event_count"]

    assert response.json() == {
        "played": True,
        "instrument": "birdsong",
        "kind": "birdsong",
    }
    assert birdsong.indices == [0]
    assert count == 0
    assert emitted[0]["role"] == "background"
    assert emitted[0]["duration"] == 8.0
    assert emitted[0]["volume"] == 0.4
    assert emitted[0]["event"]["traits"]["media_url"].endswith("costa-rica.ogg")


def test_cue_long_poll_releases_shutdown_connections_promptly(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    observed_timeouts = []

    async def expire_immediately(awaitable, timeout):
        awaitable.close()
        observed_timeouts.append(timeout)
        raise asyncio.TimeoutError

    monkeypatch.setattr(service.asyncio, "wait_for", expire_immediately)

    result = asyncio.run(app.state.service.emitted_cues(after=0))

    assert result == {"latest_sequence": 0, "cues": ()}
    assert observed_timeouts == [2.0]


def test_replay_validates_json_body(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    with TestClient(app) as client:
        response = client.post(
            "/api/performance/replay",
            content="[]",
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 400


def test_homebrew_supercollider_bundle_is_detected(tmp_path, monkeypatch):
    sclang = tmp_path / "SuperCollider.app/Contents/MacOS/sclang"
    scsynth = tmp_path / "SuperCollider.app/Contents/Resources/scsynth"
    for executable in (sclang, scsynth):
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("", encoding="utf-8")
        executable.chmod(0o755)
    monkeypatch.setattr(service.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        service,
        "_bundle_candidates",
        lambda name: (sclang,) if name == "sclang" else (scsynth,),
    )

    status = service.detect_supercollider()

    assert status["available"] is True
    assert Path(status["sclang"]).as_posix().endswith("SuperCollider.app/Contents/MacOS/sclang")
    assert Path(status["scsynth"]).as_posix().endswith("SuperCollider.app/Contents/Resources/scsynth")


@pytest.mark.parametrize("legacy_name", ["gaia_rhythms.sqlite3", "earth_rhythms.sqlite3"])
def test_app_migrates_legacy_database_filename(tmp_path, legacy_name):
    initial_app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    initial_app.state.service.store.add_events(
        (GaiaEvent("usgs", "saved", "earthquake", 100, strength=0.4),)
    )
    legacy_path = tmp_path / legacy_name
    initial_app.state.service.store.path.replace(legacy_path)

    migrated_app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())

    assert migrated_app.state.service.store.count() == 1
    assert (tmp_path / "gaia_scape.sqlite3").exists()
    assert not legacy_path.exists()


def test_map_projection_persists_and_rejects_unknown_models(tmp_path):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    assert app.state.config.map_projection == "eckert_iv"
    catalogs = {
        "ocean_swell_locations": app.state.config.ocean_swell_locations,
        "storm_outlook_locations": app.state.config.storm_outlook_locations,
    }
    with TestClient(app) as client:
        response = client.put("/api/settings/locations", json={
            **catalogs, "map_projection": "robinson",
        })
        assert response.status_code == 200
        assert response.json()["map_projection"] == "robinson"
        home = client.get("/").text
        assert '<option value="robinson" selected>' in home
        assert home.count("world-terrain-robinson.png") == 2
        assert "sea-cell preference" not in home
        terrain = client.get("/static/world-terrain-robinson.png")
        assert terrain.status_code == 200
        assert terrain.headers["content-type"] == "image/png"
        assert terrain.content.startswith(b"\x89PNG\r\n\x1a\n")
        saved = (tmp_path / "config.json").read_text()
        response = client.put("/api/settings/locations", json={
            **catalogs, "map_projection": "mercator",
        })
        assert response.status_code == 422
        assert (tmp_path / "config.json").read_text() == saved
        # Older clients that omit the new setting must preserve it.
        assert client.put("/api/settings/locations", json=catalogs).status_code == 200
        assert app.state.config.map_projection == "robinson"
    restarted = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    assert restarted.state.config.map_projection == "robinson"


@pytest.mark.parametrize("model", ["robinson", "eckert_iv"])
@pytest.mark.parametrize("center", [180, 90, -90])
def test_map_center_persists_and_validates_without_changing_locations(tmp_path, model, center):
    """Keep the display center independent of stored geographic coordinates."""
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    assert app.state.config.map_center_longitude == 0
    locations = list(app.state.config.ocean_swell_locations)
    with TestClient(app) as client:
        response = client.put("/api/settings/locations", json={
            "map_projection": model, "map_center_longitude": center,
        })
        assert response.status_code == 200
        assert response.json()["map_center_longitude"] == center
        assert app.state.config.ocean_swell_locations == locations
        home = client.get("/").text
        assert 'data-settings-pane="theme">Display</button>' in home
        display = home.split('data-pane="theme" hidden>')[1].split('</section>')[0]
        assert display.index('<h3>Theme</h3>') < display.index('<h3>Language</h3>') < display.index('<h3>Map</h3>')
        assert 'id="mapProjection"' in display
        assert 'id="mapCenterLongitude"' in display
        location_pane = home.split('data-pane="locations" hidden>')[1].split('</section>')[0]
        assert 'id="mapProjection"' not in location_pane
        assert re.findall(r'data-location-catalog="([^"]+)"', location_pane) == [
            "birdsong", "ocean_swell", "storm_outlook",
        ]
        assert f'<option value="{center}" selected>' in home
        assert home.count(f"world-terrain-{model}-{center}.png") == 2
        assert client.get(f"/static/world-terrain-{model}-{center}.png").status_code == 200
        saved = (tmp_path / "config.json").read_text()
        for value in [-180, 45, -45, "90", "180", True, None, 180.5]:
            response = client.put("/api/settings/locations", json={"map_center_longitude": value})
            assert response.status_code == 422
            assert (tmp_path / "config.json").read_text() == saved
        assert client.put("/api/settings/locations", json={}).status_code == 200
        assert app.state.config.map_center_longitude == center
    restarted = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    assert restarted.state.config.map_center_longitude == center
    with TestClient(restarted) as client:
        assert client.put("/api/settings/locations", json={"map_center_longitude": 0}).status_code == 200
        assert client.get("/").text.count(f"world-terrain-{model}.png") == 2


def test_birdsong_location_catalog_persists_and_replaces_live_client(tmp_path):
    from gaiascapes_host.config import AppConfig
    from gaiascapes_host.xeno_canto import XenoCantoClient

    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        assert client.put("/api/settings/audio", json={
            "enabled_sources": [], "instrument_slots": app.state.config.instrument_slots(),
            "birdsong_provider": "xeno_canto", "xeno_canto_api_key": "test-key",
        }).status_code == 200
        previous = app.state.service.birdsong
        birdsong = [dict(location) for location in app.state.config.birdsong_locations]
        birdsong[0] = {"name": "User woodland", "latitude": 40.0, "longitude": -105.0}
        payload = {"ocean_swell_locations": app.state.config.ocean_swell_locations,
                   "storm_outlook_locations": app.state.config.storm_outlook_locations,
                   "birdsong_locations": birdsong}
        result = client.put("/api/settings/locations", json=payload)
        assert result.status_code == 200
        assert result.json()["birdsong_locations"] == birdsong
        assert isinstance(app.state.service.birdsong, XenoCantoClient)
        assert app.state.service.birdsong is not previous
        assert app.state.service.birdsong.locations[0] == birdsong[0]
        assert AppConfig.load(tmp_path / "config.json").birdsong_locations == birdsong
        home = client.get("/").text
        assert "Forecast locations" not in home
        assert "Sound locations" in home
        assert 'data-location-catalog="birdsong"' in home
        assert "User woodland" in home
        for invalid in (birdsong[:-1], [birdsong[0]] * 19,
                        [{"name": "Invalid", "latitude": 91, "longitude": 0}] + birdsong[1:]):
            assert client.put("/api/settings/locations", json={**payload, "birdsong_locations": invalid}).status_code == 422
            assert app.state.config.birdsong_locations == birdsong
        del payload["birdsong_locations"]
        assert client.put("/api/settings/locations", json=payload).status_code == 200
        assert app.state.config.birdsong_locations == birdsong


def test_empty_birdsong_region_advances_rotation(tmp_path):
    from gaiascapes_host.xeno_canto import NoBirdsongRecordingsError

    class RegionalBirdsong(FakeBirdsong):
        def event_at(self, index):
            if index == 0:
                raise NoBirdsongRecordingsError("No recordings in first region")
            return super().event_at(index)

    birdsong = RegionalBirdsong()
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(), birdsong_client=birdsong)
    app.state.service.apply_audio_settings([], {
        "event_1": "none", "event_2": "none", "event_3": "none", "background": "birdsong",
    })
    app.state.service.playback.start()
    with pytest.raises(NoBirdsongRecordingsError):
        asyncio.run(app.state.service.play_next_ambient_layers())
    assert asyncio.run(app.state.service.play_next_ambient_layers()) == ("birdsong",)
    assert birdsong.indices == [1]


def test_birdsong_preview_discards_recording_when_region_changes(tmp_path):
    started = threading.Event()
    release = threading.Event()

    class WaitingBirdsong(FakeBirdsong):
        def event_at(self, index):
            started.set()
            assert release.wait(timeout=5)
            return super().event_at(index)

    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(),
                     birdsong_client=WaitingBirdsong())

    async def preview_then_move():
        preview = asyncio.create_task(app.state.service.preview_instrument("birdsong", "birdsong"))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            locations = [dict(location) for location in app.state.config.birdsong_locations]
            locations[0] = {"name": "Moved region", "latitude": 40.0, "longitude": -105.0}
            await app.state.service.update_settings({"birdsong_locations": locations}, tmp_path / "config.json")
        finally:
            release.set()
        with pytest.raises(ValueError, match="settings changed"):
            await preview

    asyncio.run(preview_then_move())
    assert not app.state.service._emitted_cues


def test_frog_calls_share_key_and_preserve_separate_regions(tmp_path):
    from gaiascapes_host.config import AppConfig

    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        payload = {"enabled_sources": [], "instrument_slots": {**app.state.config.instrument_slots(), "background": "frog_calls"},
                   "frog_calls_enabled": True}
        assert client.put("/api/settings/audio", json=payload).status_code == 422
        payload.update(xeno_canto_api_key="shared-first-key", birdsong_provider="xeno_canto")
        assert client.put("/api/settings/audio", json=payload).status_code == 200
        birds = app.state.service.birdsong
        frogs = app.state.service.frog_calls
        assert birds._api_key == frogs._api_key == "shared-first-key"
        assert birds.group == "birds" and frogs.group == "frogs"
        assert birds.media_dir != frogs.media_dir
        payload["xeno_canto_api_key"] = ""
        assert client.put("/api/settings/audio", json=payload).status_code == 200
        assert app.state.config.xeno_canto_api_key == "shared-first-key"
        payload["xeno_canto_api_key"] = "shared-replacement-key"
        response = client.put("/api/settings/audio", json=payload)
        assert response.status_code == 200
        assert app.state.service.birdsong is not birds
        assert app.state.service.frog_calls is not frogs
        assert app.state.service.birdsong._api_key == app.state.service.frog_calls._api_key == "shared-replacement-key"
        for result in (response, client.get("/api/config"), client.get("/")):
            assert "shared-replacement-key" not in result.text
            assert "shared-first-key" not in result.text
        home = client.get("/").text
        sources = home.split('data-pane="sources"', 1)[1].split('</section>', 1)[0]
        assert 'id="sourceFrogCalls"' in sources
        assert 'id="frogCallsApiKey"' in sources
        assert sources.index('aria-label="Frog Calls"') < sources.index('id="eventSourcesHeading"')
        assert 'value="frog_calls"' in home
        assert 'data-location-catalog="frog_calls"' not in home
        original_birds = [dict(location) for location in app.state.config.birdsong_locations]
        locations = [dict(location) for location in app.state.config.frog_calls_locations]
        assert len(locations) == len({(item["latitude"], item["longitude"]) for item in locations}) == 19
        assert any(item["latitude"] < 0 for item in locations)
        locations[0] = {"name": "Selected wetland", "latitude": 40.0, "longitude": -105.0}
        location_payload = {"frog_calls_locations": locations,
                            "ocean_swell_locations": app.state.config.ocean_swell_locations,
                            "storm_outlook_locations": app.state.config.storm_outlook_locations}
        assert client.put("/api/settings/locations", json=location_payload).status_code == 200
        assert app.state.service.frog_calls.locations[0] == locations[0]
        assert app.state.config.birdsong_locations == original_birds
        assert AppConfig.load(tmp_path / "config.json").frog_calls_locations == locations
        assert client.put("/api/settings/locations", json={**location_payload, "frog_calls_locations": locations[:-1]}).status_code == 422
        del location_payload["frog_calls_locations"]
        assert client.put("/api/settings/locations", json=location_payload).status_code == 200
        assert app.state.config.frog_calls_locations == locations


def test_frog_calls_preview_rotation_history_and_disable_without_osc(tmp_path):
    from gaiascapes_host.config import AppConfig

    class FakeFrogs(FakeBirdsong):
        def event_at(self, index):
            event = super().event_at(index)
            event.provider = "xeno_canto"
            event.kind = "frog_calls"
            event.traits.update(recording_id=str(index), title="Tree frog calls",
                                media_url="/frog-calls-media/test.wav")
            return event

    config = AppConfig(live_mode="capture", frog_calls_enabled=True, xeno_canto_api_key="test-key", enabled_sources=[], osc_enabled=False)
    config.event_instruments["background"] = "frog_calls"
    config.save(tmp_path / "config.json")
    frogs = FakeFrogs()
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(), frog_calls_client=frogs)
    app.state.service.renderer.play = lambda *_args, **_kwargs: pytest.fail("Frog Calls must use browser audio")
    app.state.service.renderer.update_layer = lambda *_args, **_kwargs: pytest.fail("Frog Calls must use browser audio")
    (tmp_path / "media/frog_calls/test.wav").write_bytes(b"test-media")
    with TestClient(app) as client:
        assert client.get("/frog-calls-media/test.wav").content == b"test-media"
        assert client.post("/api/instruments/preview", json={"kind": "frog_calls", "instrument": "frog_calls", "volume": 0.4}).status_code == 200
        assert app.state.service._emitted_cues[-1]["volume"] == 0.4
        app.state.service.playback.start()
        assert asyncio.run(app.state.service.play_next_ambient_layers()) == ("frog_calls",)
        cue = app.state.service._emitted_cues[-1]
        assert cue["role"] == "background"
        assert cue["event"]["kind"] == "frog_calls"
        events = asyncio.run(app.state.service.recent_events())
        assert any(event["kind"] == "frog_calls" for event in events)
        indices = list(frogs.indices)
        result = client.put("/api/settings/audio", json={"enabled_sources": [],
                            "instrument_slots": app.state.config.instrument_slots(), "frog_calls_enabled": False})
        assert result.status_code == 200
        assert result.json()["instrument_slots"]["background"] == "frog_calls"
        assert client.post("/api/instruments/preview", json={"kind": "frog_calls", "instrument": "frog_calls"}).status_code == 422
        assert asyncio.run(app.state.service.play_next_ambient_layers()) == ()
        assert frogs.indices == indices


@pytest.mark.parametrize("kind", ["whale_song", "dolphin_calls"])
def test_sanctsound_settings_preview_rotation_and_disable(tmp_path, kind):
    from gaiascapes_host.config import AppConfig
    from gaiascapes_host.sanctsound import default_regions

    class FakeMarineRecording(FakeBirdsong):
        def event_at(self, index):
            event = super().event_at(index)
            event.provider = "noaa_sanctsound"
            event.kind = kind
            event.traits.update(recording_id=str(index), title="Marine recording",
                                media_url=f'/{kind.replace("_", "-")}-media/test.wav')
            return event

    config = AppConfig(live_mode="capture", enabled_sources=[], osc_enabled=False)
    setattr(config, f"{kind}_enabled", False)
    config.save(tmp_path / "config.json")
    recording = FakeMarineRecording()
    app = create_app(tmp_path, auto_capture=False, **{f"{kind}_client": recording})
    svc = app.state.service
    svc.renderer.play = lambda *_a, **_kw: pytest.fail("Recordings must use browser audio")
    svc.renderer.update_layer = lambda *_a, **_kw: pytest.fail("Recordings must use browser audio")
    (tmp_path / "media" / kind / "test.wav").write_bytes(b"test-media")
    preview = {"kind": kind, "instrument": kind, "volume": .4}
    with TestClient(app) as client:
        home = client.get("/").text
        assert f'data-location-catalog="{kind}"' not in home
        assert f'value="{kind}"' in home
        assert client.post("/api/instruments/preview", json=preview).status_code == 422
        slots = {**config.instrument_slots(), "background": kind}
        payload = {"enabled_sources": [], "instrument_slots": slots, f"{kind}_enabled": True}
        assert client.put("/api/settings/audio", json=payload).status_code == 200
        assert not app.state.config.xeno_canto_api_key
        assert client.get(f'/{kind.replace("_", "-")}-media/test.wav').content == b"test-media"
        assert client.post("/api/instruments/preview", json=preview).status_code == 200
        assert svc._emitted_cues[-1]["volume"] == .4
        svc.playback.start()
        assert asyncio.run(svc.play_next_ambient_layers()) == (kind,)
        assert svc._emitted_cues[-1]["role"] == "background"
        assert any(event["kind"] == kind for event in asyncio.run(svc.recent_events()))
        locations = {"ocean_swell_locations": config.ocean_swell_locations,
                     "storm_outlook_locations": config.storm_outlook_locations,
                     f"{kind}_regions": [default_regions(kind)[-1]]}
        assert client.put("/api/settings/locations", json=locations).status_code == 200
        assert getattr(svc, kind) is not recording
        assert getattr(svc, kind).regions == locations[f"{kind}_regions"]
        assert svc._ambient_cursors[kind] == 0
        assert not svc._emitted_cues
        assert client.put("/api/settings/locations", json={**locations, f"{kind}_regions": []}).status_code == 422
        assert getattr(AppConfig.load(tmp_path / "config.json"), f"{kind}_regions") == locations[f"{kind}_regions"]
        assert client.put("/api/settings/audio", json={**payload, f"{kind}_enabled": False}).status_code == 200
        assert client.get("/api/status").json()["sources"][f"{kind}_enabled"] is False
        assert client.post("/api/instruments/preview", json=preview).status_code == 422
        assert asyncio.run(svc.play_next_ambient_layers()) == ()


@pytest.mark.parametrize("kind", ["frog_calls", "birdsong"])
@pytest.mark.parametrize("error_message", [
    "Xeno-canto found no suitable CC BY-SA frogs recordings within 100 km of Algonquin, Canada",
    "Xeno-canto is temporarily unavailable; retry in a minute",
])
def test_recording_preview_provider_errors_return_json(tmp_path, error_message, kind):
    from gaiascapes_host.config import AppConfig
    from gaiascapes_host.xeno_canto import NoRecordingsError

    class UnavailableRecordings:
        def event_at(self, index):
            raise NoRecordingsError(error_message)

    AppConfig(enabled_sources=[], osc_enabled=False, frog_calls_enabled=True,
              xeno_canto_api_key="test-only-key").save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False, **{f"{kind}_client": UnavailableRecordings()})
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/instruments/preview", json={
            "kind": kind, "instrument": kind, "volume": .4,
        })
        assert response.status_code == 503
        assert response.json() == {"detail": error_message}
        assert not app.state.service._emitted_cues


def test_frog_background_status_reports_loading_empty_region_and_recovery(tmp_path):
    from gaiascapes_host.config import AppConfig
    from gaiascapes_host.xeno_canto import NoRecordingsError

    entered = threading.Event()
    release = threading.Event()

    class RegionalFrogs(FakeBirdsong):
        def event_at(self, index):
            if index == 0:
                entered.set()
                assert release.wait(5)
                raise NoRecordingsError("No suitable frogs within 100 km of Test Wetland")
            event = super().event_at(index)
            event.kind = "frog_calls"
            event.provider = "xeno_canto"
            event.traits["media_url"] = "/frog-calls-media/test.mp3"
            return event

    config = AppConfig(enabled_sources=[], osc_enabled=False, frog_calls_enabled=True,
                       xeno_canto_api_key="test-only-key")
    config.event_instruments["background"] = "frog_calls"
    config.save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False, frog_calls_client=RegionalFrogs())
    svc = app.state.service
    svc.playback.start()

    async def scenario():
        pending = asyncio.create_task(svc.play_next_ambient_layers())
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            assert (await svc.status())["sources"]["recordings"]["frog_calls"]["state"] == "loading"
        finally:
            release.set()
        with pytest.raises(NoRecordingsError):
            await pending
        failure = (await svc.status())["sources"]["recordings"]["frog_calls"]
        assert failure["state"] == "unavailable"
        assert "Test Wetland" in failure["error"]
        assert svc._ambient_cursors["frog_calls"] == 1
        assert await svc.play_next_ambient_layers() == ("frog_calls",)
        assert (await svc.status())["sources"]["recordings"]["frog_calls"] == {"state": "ready", "error": ""}
        assert svc._emitted_cues[-1]["event"]["kind"] == "frog_calls"
        assert (await svc.status())["sources"]["recordings"]["birdsong"]["state"] == "idle"
        await svc.stop()

    asyncio.run(scenario())


def test_location_opt_out_persists_and_prevents_lookup(tmp_path):
    from gaiascapes_host.config import AppConfig

    class Location:
        calls = 0

        def resolve(self):
            self.calls += 1
            return {'latitude': 40, 'longitude': -105}

    location = Location()
    AppConfig(enabled_sources=[], osc_enabled=False).save(tmp_path / 'config.json')
    app = create_app(tmp_path, auto_capture=False, geoip_resolver=location)
    with TestClient(app) as client:
        assert client.get('/api/system-location').json()['location'] is not None
        payload = {'enabled_sources': [], 'instrument_slots': app.state.config.instrument_slots(),
                   'system_location_enabled': False}
        assert client.put('/api/settings/audio', json=payload).status_code == 200
        assert client.get('/api/system-location').json() == {'location': None}
        assert location.calls == 1
        assert client.get('/api/config').json()['system_location_enabled'] is False
        assert 'id="systemLocationEnabled" >' in client.get('/').text
    restored = AppConfig.load(tmp_path / 'config.json')
    assert restored.system_location_enabled is False
    assert (restored.http_host, restored.http_port, restored.osc_port) == ('0.0.0.0', 8769, 57130)


def test_eumetsat_failure_status_does_not_leak_sdk_secrets(tmp_path, monkeypatch):
    # Keep the injected SDK double in this process; real clients use isolated workers.
    monkeypatch.setattr('gaiascapes_host.polling.supports_isolation', lambda client: False)
    import sys
    from types import SimpleNamespace
    from gaiascapes_host.config import AppConfig

    def failing_token(_credentials):
        raise RuntimeError('demo-private-secret')

    monkeypatch.setitem(sys.modules, 'eumdac', SimpleNamespace(AccessToken=failing_token))
    AppConfig(enabled_sources=['eumetsat_mtg_li'], osc_enabled=False,
              eumetsat_consumer_key='demo-key', eumetsat_consumer_secret='demo-private-secret').save(tmp_path / 'config.json')
    with TestClient(create_app(tmp_path, auto_capture=False)) as client:
        capture = client.post('/api/capture')
        status = client.get('/api/status')
        assert status.status_code == 200
        assert 'demo-private-secret' not in capture.text + status.text
        assert 'EUMETSAT request failed' in status.text


@pytest.mark.parametrize('kind', ['birdsong', 'frog_calls', 'whale_song', 'dolphin_calls'])
def test_recording_rotation_waits_for_player_and_rejects_stale_signals(tmp_path, kind, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, birdsong_client=FakeBirdsong())
    svc = app.state.service
    svc.playback.start()
    svc.config.event_instruments['background'] = kind
    setattr(svc.config, f'{kind}_enabled', True)
    svc.config.xeno_canto_api_key = 'test-key'

    class Recordings(FakeBirdsong):
        def event_at(self, index):
            event = super().event_at(index)
            event.kind = kind
            return event

    recordings = Recordings()
    monkeypatch.setattr(svc.renderer, "set_volumes", lambda volumes: None)
    setattr(svc, kind, recordings)

    async def scenario():
        assert await svc.play_next_ambient_layers() == (kind,)
        cue = svc._emitted_cues[-1]
        sequence = cue['sequence']
        assert cue['recording_rotation'] is True
        assert await svc.play_next_ambient_layers() == ()
        assert recordings.indices == [0]
        # A reloaded player receives the held recording rather than silence.
        assert (await svc.emitted_cues())['cues'] == ({**cue, 'playback_position': 0.0},)
        assert not svc.advance_recording(sequence + 1)
        # Preview completion must not release the continuous recording.
        await svc.preview_instrument(kind, kind)
        assert not svc.advance_recording(svc._cue_sequence)
        await svc.update_settings({"instrument_volumes": {
            **svc.config.instrument_volumes, "background": 0,
        }}, tmp_path / "config.json")
        assert (await svc.emitted_cues())["cues"][0]["volume"] == 0
        assert svc.advance_recording(sequence)
        assert not svc.advance_recording(sequence)
        assert await svc.play_next_ambient_layers() == (kind,)
        assert recordings.indices == [0, 0, 1]
        muted_cue = svc._emitted_cues[-1]
        assert muted_cue["volume"] == 0
        assert svc.advance_recording(muted_cue["sequence"])
        await svc.update_settings({"instrument_volumes": {
            **svc.config.instrument_volumes, "background": .3,
        }}, tmp_path / "config.json")
        assert await svc.play_next_ambient_layers() == (kind,)
        assert svc._emitted_cues[-1]["volume"] == .3
        assert not svc.advance_recording(sequence)
        await svc.stop_continuous()
        assert svc._recording_sequences == {}

    asyncio.run(scenario())
    with TestClient(app) as client:
        for value in (None, -1, '1', True):
            assert client.post('/api/recordings/advance', json={'sequence': value}).status_code == 422
        assert client.post('/api/recordings/advance', json={'sequence': 1}).json() == {'advanced': False}


def test_birdsong_mute_does_not_mute_earthquake_or_tide(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False, birdsong_client=FakeBirdsong())
    svc = app.state.service
    svc.playback.start()
    rendered = []

    def render(cue, instrument):
        rendered.append((cue.kind, instrument, cue.velocity))
        return True

    monkeypatch.setattr(svc.renderer, "play", render)
    monkeypatch.setattr(svc.renderer, "stop_layer", lambda *args: False)
    monkeypatch.setattr(svc.renderer, "set_volumes", lambda volumes: None)

    async def scenario():
        await svc.update_settings({
            "event_instruments": {"background": "birdsong", "event_1": "earthquake",
                                  "event_2": "tidal_bell", "event_3": "none"},
            "birdsong_enabled": True,
            "instrument_volumes": {"background": 1, "event_1": 1, "event_2": 1, "event_3": 1},
        }, tmp_path / "config.json")
        await svc.play_next_ambient_layers()
        held_sequence = svc._recording_sequences["birdsong"]
        for volume in (1, 0, .19):
            await svc.update_settings({"instrument_volumes": {
                **svc.config.instrument_volumes, "background": volume,
            }}, tmp_path / "config.json")
            # An unfinished recording must not block either event renderer.
            assert svc._recording_sequences["birdsong"] == held_sequence
            for kind in ("earthquake", "tide_turn"):
                event = GaiaEvent("test", kind, kind, time.time(), strength=.6)
                await asyncio.wait_for(svc._play_live_event(event), timeout=1)
                assert svc._emitted_cues[-1]["volume"] == 1
        assert rendered[:2] == rendered[2:4] == rendered[4:]
        assert [entry[:2] for entry in rendered[:2]] == [
            ("earthquake", "earthquake"), ("tide_turn", "tidal_bell"),
        ]

    asyncio.run(scenario())


def test_saved_volumes_and_duplicate_instruments_keep_independent_channels(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False)
    svc = app.state.service
    svc.playback.start()
    rendered, saved = [], []
    monkeypatch.setattr(svc.renderer, "play", lambda cue, instrument: rendered.append(cue))
    monkeypatch.setattr(svc.renderer, "set_volumes", lambda volumes: saved.append(volumes))
    monkeypatch.setattr(svc.renderer, "stop_layer", lambda *args: False)

    async def scenario():
        await svc.update_settings({
            "event_instruments": {"background": "none", "event_1": "earthquake",
                                  "event_2": "earthquake", "event_3": "none"},
            "instrument_volumes": {"background": 1, "event_1": .1, "event_2": .9, "event_3": 0},
        }, tmp_path / "config.json")
        event = GaiaEvent("test", "quake", "earthquake", time.time(), strength=.6)
        await svc._play_live_event(event)
        assert [cue.output_channel for cue in rendered] == ["event_1", "event_2"]
        assert [cue.gain for cue in rendered] == pytest.approx([.01, .81])
        await svc.update_settings({"instrument_volumes": {
            **svc.config.instrument_volumes, "event_1": 0,
        }}, tmp_path / "config.json")
        assert saved[-1]["event_1"] == 0
        assert saved[-1]["event_2"] == .9
        await svc.preview_instrument("seismic_bells", volume=.1, output_channel="event_1")
        assert rendered[-1].gain == pytest.approx(.01)
        assert rendered[-1].output_channel == "event_1"
        await svc.player.start((ScoreCue(0, event, 60, 100),))
        await svc.player._task
        assert rendered[-1].output_channel == "event_2"
        assert rendered[-1].gain == pytest.approx(.81)

    asyncio.run(scenario())


def test_earthquake_choice_uses_both_voices_consistently_in_live_playback_and_replay(tmp_path, monkeypatch):
    usgs = FakeUsgs()
    app = create_app(tmp_path, auto_capture=False, usgs_client=usgs)
    svc = app.state.service
    svc.config.enabled_sources = ["usgs"]
    svc.config.event_instruments["event_1"] = "earthquake"
    svc.playback.start()
    rendered = []
    monkeypatch.setattr(svc.renderer, "play", lambda cue, voice: rendered.append((cue, voice)))

    async def scenario():
        for event_id in ("quake-0", "quake"):
            usgs.events = (GaiaEvent(
                "usgs", event_id, "earthquake", time.time(), strength=.75,
                traits={"magnitude": 5.0, "depth_km": 12.0},
            ),)
            await svc.capture_once(source="usgs")

        assert [voice for _, voice in rendered] == ["volcanic_eruption", "earthquake"]
        assert [cue.duration for cue, _ in rendered] == pytest.approx([8.0, 5.55])
        assert all(cue.output_channel == "event_1" for cue, _ in rendered)

        replay = await svc.replay(hours=.05, performance_seconds=1)
        await svc.player._task
        assert replay["cue_count"] == 2
        assert [(cue.event_id, voice) for cue, voice in rendered[2:]] == [
            (cue.event_id, voice) for cue, voice in rendered[:2]
        ]

    asyncio.run(scenario())


def test_volcanic_eruption_voice_sounds_the_same_for_different_earthquakes(tmp_path, monkeypatch):
    usgs = FakeUsgs()
    app = create_app(tmp_path, auto_capture=False, usgs_client=usgs)
    svc = app.state.service
    svc.config.enabled_sources = ["usgs"]
    svc.config.event_instruments["event_1"] = "earthquake"
    svc.playback.start()
    rendered = []
    monkeypatch.setattr(svc.renderer, "play", lambda cue, instrument: rendered.append((cue, instrument)))

    async def scenario():
        for index, (strength, longitude, magnitude, depth) in enumerate((
            (.2, -120, 2.5, 8),
            (.9, 55, 7.1, 150),
        )):
            event = GaiaEvent(
                "usgs", f"quake-{index}", "earthquake", time.time(), longitude=longitude,
                strength=strength, traits={"magnitude": magnitude, "depth_km": depth},
            )
            usgs.events = (event,)
            await svc.capture_once(source="usgs")
            cue, instrument = rendered[-1]
            assert cue.event == event
            assert instrument == "volcanic_eruption"
            assert cue.output_channel == "event_1"

        assert [(cue.pitch, cue.velocity, cue.duration, cue.pan) for cue, _ in rendered] == [
            (40, 100, 8.0, 0.0),
        ] * 2

    asyncio.run(scenario())


@pytest.mark.parametrize("channel", ["invalid", None, [], {}])
def test_preview_rejects_invalid_output_channel(tmp_path, channel):
    app = create_app(tmp_path, auto_capture=False)
    with TestClient(app) as client:
        response = client.post("/api/instruments/preview", json={
            "instrument": "earthquake", "output_channel": channel,
        })
    assert response.status_code == 422


@pytest.mark.parametrize("rendered", [True, False])
def test_sonification_console_reports_only_emitted_previews(tmp_path, caplog, rendered):
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    app.state.service.renderer.play = lambda *args: rendered
    with caplog.at_level("INFO", logger="uvicorn.error"):
        asyncio.run(app.state.service.preview_instrument("seismic_bells"))
    reports = [record.message for record in caplog.records if "sonification:" in record.message]
    assert len(reports) == int(rendered)
    if rendered:
        assert "preview sonification: earthquake, Earthquake preview" in reports[0]
        assert "instrument=seismic_bells, channel=preview" in reports[0]
        assert "location=18.0000,-35.0000" in reports[0]


def test_glm_console_omits_paused_playback(tmp_path, caplog):
    flash = GaiaEvent("noaa_glm", "paused", "lightning_flash", time.time(), 0, -75, 0.8)
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(),
                     glm_client=FakeGlm((flash,), raw_count=20))
    with caplog.at_level("INFO", logger="uvicorn.error"):
        asyncio.run(app.state.service.capture_glm_once())
    assert not caplog.records


@pytest.mark.parametrize("rendered", [True, False])
def test_glm_console_reports_actual_playback_only(tmp_path, caplog, rendered):
    flash = GaiaEvent("noaa_glm", "test", "lightning_flash", time.time(), 0, -75, 0.8)
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(),
                     glm_client=FakeGlm((flash,), raw_count=20))
    svc = app.state.service
    svc.playback.start()
    svc.config.live_mode = "continuous"
    svc.renderer.play = lambda *args: rendered

    async def run():
        await svc.capture_glm_once()
        await svc._glm_sonification_task

    with caplog.at_level("INFO", logger="uvicorn.error"):
        asyncio.run(run())
    assert len(caplog.records) == int(rendered)
    if rendered:
        assert "1 sonified, playback dispatched" in caplog.text


@pytest.mark.parametrize('kind', ['birdsong', 'frog_calls', 'whale_song', 'dolphin_calls'])
def test_recording_progress_expires_stalled_players_but_preserves_long_playback(tmp_path, monkeypatch, kind):
    app = create_app(tmp_path, auto_capture=False)
    svc = app.state.service
    svc.playback.start()
    svc.config.event_instruments['background'] = kind
    setattr(svc.config, f'{kind}_enabled', True)
    svc.config.xeno_canto_api_key = 'test-key'
    now = [1000.0]
    monkeypatch.setattr(service.time, 'monotonic', lambda: now[0])
    event = GaiaEvent('test', 'recording', kind, time.time(), strength=.6)
    svc._record_emitted_cue(ScoreCue(0, event, 60, 100, 24.5, 0), kind, publish_background=True)
    sequence = svc._recording_sequences[kind]
    for index in range(20):
        now[0] += 60
        assert svc.recording_progress(sequence, index * 60)
        svc._expire_recordings()
        assert svc._recording_sequences[kind] == sequence
    now[0] += 60
    assert svc.recording_progress(sequence, 19 * 60)  # Frozen position cannot extend the hold.
    assert not svc.recording_progress(sequence + 1, 99999)
    now[0] += 31
    svc._expire_recordings()
    assert kind not in svc._recording_sequences
    assert not svc.recording_progress(sequence, 99999)
    # A player which never started also expires.
    svc._record_emitted_cue(ScoreCue(0, event, 60, 100, 24.5, 0), kind, publish_background=True)
    now[0] += 91
    svc._expire_recordings()
    assert not svc._recording_sequences


def test_recording_progress_api_validates_input(tmp_path):
    with TestClient(create_app(tmp_path, auto_capture=False)) as client:
        for position in (None, -1, '1', True, [], {}):
            assert client.post('/api/recordings/progress', json={
                'sequence': 1, 'position': position,
            }).status_code == 422
        assert client.post('/api/recordings/progress', json={
            'sequence': 1, 'position': 0,
        }).json() == {'accepted': False}
        assert client.post('/api/recordings/advance', json={
            'sequence': 1, 'reason': [],
        }).status_code == 422


@pytest.mark.parametrize('kind', ['birdsong', 'frog_calls', 'whale_song', 'dolphin_calls'])
def test_recording_retrieval_failure_does_not_pin_rotation(tmp_path, kind):
    app = create_app(tmp_path, auto_capture=False)
    svc = app.state.service
    svc.playback.start()
    svc.config.event_instruments['background'] = kind
    setattr(svc.config, f'{kind}_enabled', True)
    svc.config.xeno_canto_api_key = 'test-key'
    indices = []

    class Recordings:
        def event_at(self, index):
            indices.append(index)
            if index == 0:
                raise RuntimeError('unreadable recording')
            return GaiaEvent('test', 'good-recording', kind, time.time(), strength=.6)

    setattr(svc, kind, Recordings())

    async def run():
        with pytest.raises(RuntimeError, match='unreadable recording'):
            await svc.play_next_ambient_layers()
        assert await svc.play_next_ambient_layers() == (kind,)
        sequence = svc._recording_sequences[kind]
        assert svc.advance_recording(sequence, 'load_failed')
        assert not svc.advance_recording(sequence, 'load_failed')
        assert await svc.play_next_ambient_layers() == (kind,)
        assert indices == [0, 1, 2]

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["birdsong", "frog_calls", "whale_song", "dolphin_calls"])
def test_decode_failure_repairs_cache_once_then_quarantines(tmp_path, kind):
    app = create_app(tmp_path, auto_capture=False, birdsong_client=FakeBirdsong())
    svc = app.state.service
    svc.playback.start()
    svc.config.event_instruments['background'] = kind
    setattr(svc.config, f'{kind}_enabled', True)
    svc.config.xeno_canto_api_key = 'test-key'
    client = FakeBirdsong()
    setattr(svc, kind, client)
    client.media_dir = tmp_path / 'media' / kind
    audio = client.media_dir / 'broken.mp3'
    audio.write_bytes(b'corrupt')
    event = GaiaEvent('test', 'broken', kind, time.time(), strength=.5,
                      traits={'media_url': '/birdsong-media/broken.mp3'})
    for attempt in range(2):
        svc._record_emitted_cue(ScoreCue(0, event, 60, 100, 24.5, 0), kind, publish_background=True)
        seq = svc._recording_sequences[kind]
        assert svc.advance_recording(seq, 'decode_failed')
        if attempt == 0:
            assert not audio.exists()
            assert audio.with_suffix('.mp3.invalid').read_bytes() == b'corrupt'
            assert not svc._quarantined_recordings
            audio.write_bytes(b'still invalid')
    assert event.traits['media_url'] in svc._quarantined_recordings
    assert audio.exists()
    client.event_at = lambda index: event
    with pytest.raises(RuntimeError, match='quarantined'):
        asyncio.run(svc._fetch_recording(client, 0))


def test_mtg_transport_failure_retries_only_unplayed_flash(tmp_path, monkeypatch):
    app = create_app(tmp_path, auto_capture=False)
    svc = app.state.service
    svc.playback.start()
    svc.config.live_mode = 'continuous'
    svc.config.enabled_sources = ['eumetsat_mtg_li']
    now = time.time()
    monkeypatch.setattr(service, 'MTG_PRESENTATION_DELAY_SECONDS', 0)
    flashes = tuple(GaiaEvent('eumetsat_mtg_li', str(i), 'lightning_flash', now, strength=.5) for i in range(3))
    attempts, played = [], []

    async def play(event, **kwargs):
        attempts.append(event.event_id)
        if event.event_id == '1' and attempts.count('1') == 1:
            raise OSError('temporary renderer failure')
        played.append(event.event_id)
        return 1

    svc._play_live_event = play
    asyncio.run(svc._run_mtg_sonification(flashes))
    assert attempts == ['0', '1', '1', '2']
    assert played == ['0', '1', '2']
    assert svc.mtg_played_count == 3


def test_mtg_retry_does_not_repeat_successful_voice(tmp_path, monkeypatch):
    svc = create_app(tmp_path, auto_capture=False).state.service
    svc.playback.start()
    svc.config.live_mode = 'continuous'
    svc.config.enabled_sources = ['eumetsat_mtg_li']
    svc.config.event_instruments.update(event_1='lightning_glass', event_2='none', event_3='lightning_glass')
    monkeypatch.setattr(service, 'MTG_PRESENTATION_DELAY_SECONDS', 0)
    calls = []

    def render(cue, instrument):
        calls.append(cue.output_channel)
        if cue.output_channel == 'event_3' and calls.count('event_3') == 1:
            raise OSError('temporary channel failure')
        return True

    svc.renderer.play = render
    event = GaiaEvent('eumetsat_mtg_li', 'flash', 'lightning_flash', time.time(), strength=.5)
    asyncio.run(svc._run_mtg_sonification((event,)))
    assert calls == ['event_1', 'event_3', 'event_3']
    assert svc.mtg_played_count == 1


def test_recording_watchdog_runs_while_retrieval_is_blocked(tmp_path):
    svc = create_app(tmp_path, auto_capture=False, birdsong_client=FakeBirdsong()).state.service
    svc.playback.start()
    svc.config.event_instruments['background'] = 'birdsong'
    svc.config.birdsong_enabled = True
    event = FakeBirdsong().event_at(0)
    svc._record_emitted_cue(ScoreCue(0, event, 60, 100, 24.5, 0), 'birdsong', publish_background=True)
    svc._recording_progress['birdsong'] = (0, time.monotonic() - 1)
    started, release = threading.Event(), threading.Event()

    class BlockingRecording:
        def event_at(self, index):
            started.set()
            release.wait(3)
            return event

    async def run():
        retrieval = asyncio.create_task(svc._fetch_recording(BlockingRecording(), 0))
        assert await asyncio.to_thread(started.wait, 1)
        watchdog = asyncio.create_task(svc._watch_recordings())
        try:
            await asyncio.sleep(.01)
            assert not svc._recording_sequences
            assert not retrieval.done()
        finally:
            release.set()
            watchdog.cancel()
            await asyncio.gather(watchdog, return_exceptions=True)
            await retrieval

    asyncio.run(run())


def test_commons_birdsong_saves_and_plays_with_all_background_sources_enabled(tmp_path):
    from gaiascapes_host.config import AppConfig

    AppConfig(live_mode="capture").save(tmp_path / "config.json")
    birds = FakeBirdsong()
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs(), birdsong_client=birds)
    with TestClient(app) as client:
        config = app.state.config
        payload = {
            'instrument_slots': config.instrument_slots(),
            'birdsong_provider': 'wikimedia_commons',
            'xeno_canto_api_key': '',
            **{f'{kind}_enabled': True for kind in (
                'birdsong', 'frog_calls', 'whale_song', 'dolphin_calls',
                'feline_calls', 'canine_calls', 'elephant_calls', 'primate_calls',
            )},
        }
        response = client.put('/api/settings/audio', json=payload)
        assert response.status_code == 200, response.text
        assert response.json()['xeno_canto_credentials_configured'] is False
        preview = client.post('/api/instruments/preview', json={'instrument': 'birdsong', 'kind': 'birdsong'})
        assert preview.status_code == 200, preview.text
        assert birds.indices == [0]
        cue = app.state.service._emitted_cues[-1]
        assert cue['event']['provider'] == 'wikimedia_commons'
        assert cue['event']['traits']['media_url'].startswith('/birdsong-media/')
        frog_preview = client.post('/api/instruments/preview', json={'instrument': 'frog_calls', 'kind': 'frog_calls'})
        assert frog_preview.status_code == 422
        assert 'Frog Calls requires a Xeno-canto API key' in frog_preview.text
        payload['instrument_slots'] = {**config.instrument_slots(), 'background': 'frog_calls'}
        rejected = client.put('/api/settings/audio', json=payload)
        assert rejected.status_code == 422
        assert config.instrument_slots()['background'] == 'birdsong'
    restored = AppConfig.load(tmp_path / 'config.json')
    assert restored.birdsong_provider == 'wikimedia_commons'
    assert restored.frog_calls_enabled is True
    assert restored.instrument_slots()['background'] == 'birdsong'


@pytest.mark.parametrize("animation", ["paint", "murmuration"])
def test_display_settings_persist_and_restore_without_browser_storage(tmp_path, animation):
    """Restore all saved appearance choices from the installation after restart."""
    import json

    selected = {
        "language_mode": "english",
        "theme": "ocean", "background_animation": animation,
        "background_murmuration_palette": "wildflower",
        "background_palette": "random", "background_paint_shape": "spiral",
        "background_events": "both", "weather_overlay": "off",
    }
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(app) as client:
        assert app.state.service.config.background_events == "background"
        home = client.get("/").text
        options = re.search(r'<select id="backgroundEvents"[^>]*>(.*?)</select>', home, re.S)
        assert options is not None
        assert re.findall(r'<option value="([^"]+)">(.*?)</option>', options.group(1)) == [
            ("background", "Background"), ("events", "Events"), ("both", "Background &amp; Events"),
        ]
        assert '<option value="spiral">Spiral</option>' in home
        display = home.split('data-pane="theme" hidden>')[1].split('</section>')[0]
        assert display.index('id="mapCenterLongitude"') < display.index('id="weatherOverlay"')
        assert '<option value="rotate" selected>Rotate</option>' in display
        response = client.put("/api/settings/display", json=selected)
        assert response.status_code == 200
        assert response.json() == selected
        config_path = tmp_path / "config.json"
        saved = config_path.read_text()
        config = json.loads(saved)
        assert {name: config[name] for name in selected} == selected
        for name in selected:
            for invalid in ("invalid", None, [], True):
                assert client.put("/api/settings/display", json={name: invalid}).status_code == 422
                assert config_path.read_text() == saved
        # Partial/older clients preserve omitted display preferences.
        assert client.put("/api/settings/display", json={}).json() == selected
    restarted = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    with TestClient(restarted) as client:
        home = client.get("/").text
        assert '<html lang="en" data-theme="ocean">' in home
        assert '<option value="off" selected>Off</option>' in home
        match = re.search(r'<script id="displaySettingsData" type="application/json">(.*?)</script>', home)
        assert match is not None
        assert json.loads(match.group(1)) == selected
        assert client.put("/api/settings/display", json={}).json() == selected


def test_weather_overlay_modes_and_weather_data(tmp_path, monkeypatch):
    """Persist each overlay and keep observed lightning separate from map history."""
    app = create_app(tmp_path, auto_capture=False, usgs_client=FakeUsgs())
    now = time.time()
    app.state.service.store.add_events((
        GaiaEvent("test", "recent-flash", "lightning_flash", now - 30, 12, 34),
        GaiaEvent("test", "older-flash", "lightning_flash", now - 1000, 56, 78),
        GaiaEvent("test", "recent-quake", "earthquake", now - 10, 23, 45),
    ))
    monkeypatch.setattr("gaiascapes_host.app.fetch_gfs_map", lambda kind: (kind.encode(), 100))
    vectors = {"time": 100, "width": 1, "height": 1, "east": [2], "north": [-3]}
    monkeypatch.setattr("gaiascapes_host.app.fetch_gfs_wind", lambda: vectors)
    with TestClient(app) as client:
        for mode in ("radar", "satellite", "rain_thunder", "wind", "temperature", "rotate", "off"):
            assert client.put("/api/settings/display", json={"weather_overlay": mode}).json()["weather_overlay"] == mode
            assert f'<option value="{mode}" selected>' in client.get("/").text
        assert client.get("/api/weather/lightning").json() == {
            "flashes": [{"latitude": 12, "longitude": 34, "timestamp": now - 30}],
        }
        assert all(event["kind"] != "lightning_flash" for event in client.get("/api/events").json()["events"])
        for kind in ("wind", "temperature"):
            response = client.get(f"/api/weather/model/{kind}")
            assert response.content == kind.encode()
            assert response.headers["X-Weather-Time"] == "100"
        assert client.get("/api/weather/model/unknown").status_code == 404
        wind = client.get("/api/weather/wind-vectors")
        assert wind.json() == vectors
        assert wind.headers["Cache-Control"] == "private, max-age=300"
