"""Verify Random background selection across recording and forecast sources.

The tests use bundled recordings, synthetic forecasts, and isolated settings.
"""

import asyncio
import re
import time

from fastapi.testclient import TestClient

from gaiascapes.events import GaiaEvent
from gaiascapes_host.announcements import RECORDED_KINDS
from gaiascapes_host.app import create_app
from gaiascapes_host.config import AppConfig
from gaiascapes_host.xeno_canto import NoRecordingsError


def random_config(*enabled_recordings, sources=()):
    config = AppConfig(system_location_enabled=False, enabled_sources=list(sources))
    config.event_instruments["background"] = "random"
    for kind in RECORDED_KINDS:
        setattr(config, f"{kind}_enabled", kind in enabled_recordings)
    return config


def test_random_settings_and_preview(tmp_path):
    config = random_config("waterfall")
    config.event_instruments["background"] = "none"
    config.live_mode = "capture"
    config.save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False)

    with TestClient(app) as client:
        page = client.get("/").text
        menu = page.split('id="backgroundInstrument"', 1)[1].split("</select>", 1)[0]
        options = re.findall(r'<option value="([^"]+)"', menu)
        assert options[0] == "none"
        assert options[-1] == "random"
        assert client.get("/static/sound-random.svg").status_code == 200
        response = client.put("/api/settings/audio", json={
            "enabled_sources": [],
            "instrument_slots": {**config.instrument_slots(), "background": "random"},
        })
        assert response.status_code == 200, response.text
        assert AppConfig.load(tmp_path / "config.json").instrument_slots()["background"] == "random"
        result = client.post("/api/instruments/preview", json={"kind": "random", "instrument": "random"})
        assert result.json() == {"played": True, "kind": "waterfall", "instrument": "waterfall"}
        live = client.get("/api/status").json()["live"]
        assert live["background_instrument"] == "random"
        assert live["active_background_instrument"] == "none"


def test_random_holds_recordings_and_forecasts_until_they_end(tmp_path, monkeypatch):
    config = random_config("waterfall", "frog_calls", sources=("open_meteo_marine",))
    config.save(tmp_path / "config.json")
    service = create_app(tmp_path, auto_capture=False).state.service
    now = time.time()
    service.store.add_events((
        GaiaEvent("open_meteo_marine", "swell", "ocean_swell", now, strength=0.5,
                  traits={"place": "Test Coast", "swell_period_s": 10}),
        GaiaEvent("open_meteo_storm", "storm", "storm_potential", now, strength=0.5,
                  traits={"place": "Disabled Site"}),
    ))
    renders = []
    monkeypatch.setattr(service.renderer, "update_layer", lambda cue, instrument: renders.append(cue.kind))
    releases = []
    monkeypatch.setattr(service.renderer, "stop_layer", releases.append)
    monkeypatch.setattr("gaiascapes_host.service.random.shuffle", lambda kinds: kinds.sort())

    async def exercise():
        service.playback.start()
        assert await service.play_next_ambient_layers() == ("ocean_swell",)
        assert await service.play_next_ambient_layers() == ()
        assert renders == ["ocean_swell"]
        service._random_forecast_ends_at = asyncio.get_running_loop().time() - 1
        assert await service.play_next_ambient_layers() == ("waterfall",)
        assert releases == ["ocean_swell"]
        assert await service.play_next_ambient_layers() == ()
        sequence = (await service.emitted_cues())["cues"][0]["sequence"]
        assert service.advance_recording(sequence)
        assert await service.play_next_ambient_layers() == ("ocean_swell",)
        assert (await service.status())["live"]["active_background_instrument"] == "ocean_swell"
        assert AppConfig.load(tmp_path / "config.json").instrument_slots()["background"] == "random"

    asyncio.run(exercise())


def test_next_sound_starts_random_and_skips_forecasts_and_recordings(tmp_path, monkeypatch):
    config = random_config("waterfall", sources=("open_meteo_marine",))
    config.live_mode = "capture"
    config.save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False)
    service = app.state.service
    service.store.add_events((GaiaEvent(
        "open_meteo_marine", "swell", "ocean_swell", time.time(), strength=0.5,
        traits={"place": "Test Coast", "swell_period_s": 20},
    ),))
    monkeypatch.setattr(service.renderer, "update_layer", lambda cue, instrument: True)
    monkeypatch.setattr(service.renderer, "stop_layer", lambda *args: True)
    monkeypatch.setattr("gaiascapes_host.service.random.shuffle", lambda kinds: kinds.sort())

    with TestClient(app) as client:
        cursor = 0
        for expected in ("ocean_swell", "waterfall", "ocean_swell"):
            response = client.post("/api/recordings/next-image?play=true")
            assert response.status_code == 200, response.text
            payload = client.get(f"/api/cues?after={cursor}").json()
            assert [cue["event"]["kind"] for cue in payload["cues"]] == [expected]
            cursor = payload["latest_sequence"]
        live = client.get("/api/status").json()["live"]
        assert live["running"]
        assert live["background_instrument"] == "random"
        assert client.get("/api/cues").json()["cues"] == []
        assert live["previous_recording_available"]
        previous = client.post("/api/recordings/previous-image?play=true")
        assert previous.json()["event"]["kind"] == "waterfall"
        replay = client.get(f"/api/cues?after={cursor}").json()["cues"][0]
        assert replay["event"]["kind"] == "waterfall"


def test_recent_recordings_are_bounded_and_can_be_replayed(tmp_path):
    config = random_config("waterfall")
    config.live_mode = "capture"
    config.save(tmp_path / "config.json")
    app = create_app(tmp_path, auto_capture=False)

    with TestClient(app) as client:
        cursor = 0
        heard = []

        def next_cue():
            nonlocal cursor
            payload = client.get(f"/api/cues?after={cursor}").json()
            cursor = payload["latest_sequence"]
            return payload["cues"][0]["event"]["traits"]["media_url"]

        for _ in range(6):
            assert client.post("/api/recordings/next-image?play=true").status_code == 200
            heard.append(next_cue())

        def recent():
            live = client.get("/api/status").json()["live"]
            return [recording["media_url"] for recording in live["recent_recordings"]]

        assert recent() == heard[:0:-1]
        for expected in (heard[-2], heard[-3]):
            assert client.post("/api/recordings/previous-image?play=true").status_code == 200
            assert next_cue() == expected
        assert recent() == heard[:0:-1]
        invalid = client.post("/api/recordings/recent/play", json={"media_url": heard[0]})
        assert invalid.status_code == 422
        selected = client.post("/api/recordings/recent/play", json={"media_url": heard[1]})
        assert selected.status_code == 200, selected.text
        assert next_cue() == heard[1]
        assert not client.get("/api/status").json()["live"]["previous_recording_available"]


def test_random_skips_unavailable_recording_and_preserves_fixed_selection(tmp_path, monkeypatch):
    config = random_config("birdsong", "waterfall")
    config.save(tmp_path / "config.json")
    service = create_app(tmp_path, auto_capture=False).state.service

    fetch = service._fetch_recording

    async def fetch_recording(client, index):
        if client is service.birdsong:
            raise NoRecordingsError("No recording here")
        return await fetch(client, index)

    monkeypatch.setattr(service, "_fetch_recording", fetch_recording)
    monkeypatch.setattr("gaiascapes_host.service.random.shuffle", lambda kinds: kinds.sort())

    async def exercise():
        service.playback.start()
        assert await service.play_next_ambient_layers() == ("waterfall",)
        assert (await service.status())["sources"]["recordings"]["birdsong"]["state"] == "unavailable"
        await service.update_settings({
            "event_instruments": {**config.instrument_slots(), "background": "none"},
        }, tmp_path / "config.json")
        assert (await service.emitted_cues())["cues"] == ()
        assert await service.play_next_ambient_layers() == ()

    asyncio.run(exercise())
