"""Exercise the bundled Waterfall background and its persisted source setting.

The tests serve local assets and advance rotation without a renderer or
requests to Freesound and Wikipedia.
"""

import asyncio
import hashlib

from fastapi.testclient import TestClient

from gaiascapes_host.app import create_app
from gaiascapes_host.config import AppConfig


def test_waterfall_tile_setting_preview_and_media(tmp_path):
    AppConfig(system_location_enabled=False, enabled_sources=[], osc_enabled=False).save(
        tmp_path / "config.json"
    )
    app = create_app(tmp_path, auto_capture=False)
    with TestClient(app) as client:
        page = client.get("/").text
        assert page.index('id="sourceWaterfall"') < page.index('id="sourceStorm"')
        assert '<option value="waterfall"' in page
        assert client.get("/api/settings/recording-counts").json()["waterfall"] == 27
        assert client.get("/static/sound-waterfall.svg").status_code == 200
        slots = {"event_1": "none", "event_2": "none", "event_3": "none", "background": "waterfall"}
        settings = client.put("/api/settings/audio", json={"instrument_slots": slots})
        assert settings.status_code == 200, settings.text
        assert AppConfig.load(tmp_path / "config.json").instrument_slots()["background"] == "waterfall"
        preview = {"kind": "waterfall", "instrument": "waterfall"}
        response = client.post("/api/instruments/preview", json=preview)
        assert response.status_code == 200, response.text
        cue = client.get("/api/cues?after=0").json()["cues"][-1]
        assert cue["role"] == "background"
        assert cue["event"]["kind"] == "waterfall"
        traits = cue["event"]["traits"]
        assert traits["creator"] == "digifishmusic"
        assert traits["wikipedia_title"] == "Malanda Falls"
        media = client.get(traits["media_url"])
        assert media.status_code == 200
        assert media.headers["content-type"].startswith("audio/")
        assert client.put("/api/settings/audio", json={"waterfall_enabled": False}).status_code == 200
        assert AppConfig.load(tmp_path / "config.json").waterfall_enabled is False
        assert client.post("/api/instruments/preview", json=preview).status_code == 422


def test_waterfall_assets_and_recording_rotation(tmp_path):
    config = AppConfig(system_location_enabled=False, enabled_sources=[], osc_enabled=False)
    config.event_instruments["background"] = "waterfall"
    config.sound_location_order = "sequential"
    config.save(tmp_path / "config.json")
    service = create_app(tmp_path, auto_capture=False).state.service
    recordings = service.waterfall.recordings
    assert len({recording["id"] for recording in recordings}) == 27
    assert len({(recording["latitude"], recording["longitude"]) for recording in recordings}) == 27
    for index, recording in enumerate(recordings):
        event = service.waterfall.event_at(index)
        assert event.traits["source_url"] == recording["source_url"]
        assert event.traits["license_url"] == recording["license_url"]
        assert recording["license"] in {"CC0 1.0", "CC BY 4.0", "CC BY 3.0"}
        media = service.waterfall.media_dir / recording["file"]
        assert hashlib.sha256(media.read_bytes()).hexdigest() == recording["sha256"]

    async def exercise():
        service.playback.start()
        assert await service.play_next_ambient_layers() == ("waterfall",)
        first = service._recording_sequences["waterfall"]
        assert await service.play_next_ambient_layers() == ()
        assert service.advance_recording(first)
        assert await service.play_next_ambient_layers() == ("waterfall",)
        latest = service._recording_payloads["waterfall"]
        assert latest["event"]["traits"]["recording_id"] == recordings[1]["id"]

    asyncio.run(exercise())
