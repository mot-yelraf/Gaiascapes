"""Tests for configuration validation and migration.

The cases protect defaults, legacy instrument mappings, independent volume
controls, source migration, units, and lightning sampling bounds.
"""

import json

import pytest


from gaiascapes_host.config import (
    AppConfig,
    _legacy_frog_locations,
    default_frog_locations,
    event_mappings_for_slots,
    validate_forecast_locations,
    volume_mappings_for_slots,
)


@pytest.mark.parametrize("saved_mode", [None, "capture", "continuous"])
def test_playback_default_preserves_saved_mode(tmp_path, saved_mode):
    path = tmp_path / "config.json"
    if saved_mode is not None:
        path.write_text(json.dumps({"live_mode": saved_mode}), encoding="utf-8")

    config = AppConfig.load(path)

    assert config.live_mode == (saved_mode or "continuous")


def test_legacy_instrument_mappings_migrate_to_three_roles(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "event_instruments": {
                    "earthquake": "tectonic_drone",
                    "ocean_swell": "ocean_swell",
                    "tide_turn": "ocean_swell",
                    "storm_potential": "storm_potential",
                }
            }
        ),
        encoding="utf-8",
    )

    config = AppConfig.load(path)

    assert config.instrument_slots() == {
        "event_1": "earthquake",
        "event_2": "tidal_bell",
        "event_3": "lightning_glass",
        "background": "ocean_swell",
    }
    assert config.event_instruments == {
        "event_1": "earthquake",
        "event_2": "tidal_bell",
        "event_3": "lightning_glass",
        "background": "ocean_swell",
    }


def test_event_slots_route_voices_by_their_environmental_source():
    config = AppConfig(
        event_instruments={
            "event_1": "tidal_bell",
            "event_2": "seismic_bells",
            "event_3": "earthquake",
            "background": "storm_potential",
        }
    )
    config.validate()

    assert config.instruments_for_event("earthquake") == (
        "seismic_bells", "earthquake"
    )
    assert config.instruments_for_event("tide_turn") == ("tidal_bell",)


def test_lightning_glass_routes_only_lightning_flashes():
    config = AppConfig(
        event_instruments={
            "event_1": "earthquake",
            "event_2": "tidal_bell",
            "event_3": "lightning_glass",
            "background": "storm_potential",
        }
    )
    config.validate()

    assert config.instruments_for_event("lightning_flash") == ("lightning_glass",)


def test_test_tone_routes_with_earthquake_events():
    config = AppConfig(
        event_instruments={
            "event_1": "test_tone",
            "event_2": "none",
            "event_3": "none",
            "background": "none",
        }
    )
    config.validate()

    assert config.instruments_for_event("earthquake") == ("test_tone",)


def test_natural_thunder_routes_only_lightning_flashes():
    config = AppConfig(
        event_instruments={
            "event_1": "earthquake",
            "event_2": "tidal_bell",
            "event_3": "natural_thunder",
            "background": "storm_potential",
        }
    )
    config.validate()

    assert config.instruments_for_event("lightning_flash") == ("natural_thunder",)


def test_duplicate_event_slots_are_preserved():
    config = AppConfig(
        event_instruments={
            "event_1": "seismic_bells",
            "event_2": "seismic_bells",
            "event_3": "seismic_bells",
            "background": "none",
        }
    )
    config.validate()

    assert config.instruments_for_event("earthquake") == (
        "seismic_bells", "seismic_bells", "seismic_bells"
    )


def test_none_is_available_for_every_instrument_role():
    mappings = event_mappings_for_slots(
        {"event_1": "none", "event_2": "none", "background": "none"}
    )

    assert set(mappings.values()) == {"none"}


def test_saved_eruption_slot_loads_as_eruptions_and_quakes(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "event_instruments": {
            "event_1": "seismic_bells", "event_2": "volcanic_eruption",
            "event_3": "none", "background": "birdsong",
        },
        "instrument_volumes": {"event_2": 0.4},
    }), encoding="utf-8")

    config = AppConfig.load(path)

    assert config.instrument_slots() == {
        "event_1": "seismic_bells", "event_2": "earthquake",
        "event_3": "none", "background": "birdsong",
    }
    assert config.volume_slots()["event_2"] == 0.4
    config.save(path)
    assert json.loads(path.read_text(encoding="utf-8"))["event_instruments"]["event_2"] == "earthquake"


def test_units_are_validated_and_normalized():
    config = AppConfig(units=" Imperial ")
    config.validate()

    assert config.units == "imperial"

    config.units = "nautical"
    with pytest.raises(ValueError, match="Units must be metric or imperial"):
        config.validate()


def test_app_view_is_validated_and_normalized():
    config = AppConfig(app_view=" Map ")
    config.validate()

    assert config.app_view == "map"

    config.app_view = "globe"
    with pytest.raises(ValueError, match="App view must be dashboard or map"):
        config.validate()


def test_original_continuous_interval_migrates_to_23_seconds(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"continuous_interval_seconds": 12.0}), encoding="utf-8"
    )

    config = AppConfig.load(path)

    assert config.continuous_interval_seconds == 23.0


def test_existing_config_enables_glm_once_during_revision_migration(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"enabled_sources": ["usgs"]}), encoding="utf-8")

    config = AppConfig.load(path)
    config.save(path)
    reloaded = AppConfig.load(path)

    assert config.config_revision == 8
    assert config.enabled_sources == ["usgs", "noaa_glm"]
    assert reloaded.enabled_sources == ["usgs", "noaa_glm"]


@pytest.mark.parametrize("port", [8768, 8879])
def test_saved_http_port_survives_default_change(tmp_path, monkeypatch, port):
    monkeypatch.delenv("GAIA_SCAPE_HTTP_PORT", raising=False)
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"http_port": port}), encoding="utf-8")

    config = AppConfig.load(path)
    config.save(path)

    assert config.http_port == port
    assert json.loads(path.read_text(encoding="utf-8"))["http_port"] == port


def test_environment_port_overrides_are_not_persisted(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "http_host": "0.0.0.0",
                "http_port": 8768,
                "osc_host": "127.0.0.1",
                "osc_port": 57130,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GAIA_SCAPE_HTTP_HOST", "127.0.0.1")
    monkeypatch.setenv("GAIA_SCAPE_HTTP_PORT", "8878")
    monkeypatch.setenv("GAIA_SCAPE_OSC_HOST", "127.0.0.2")
    monkeypatch.setenv("GAIA_SCAPE_OSC_PORT", "57999")

    config = AppConfig.load(path)
    assert (config.http_host, config.http_port) == ("127.0.0.1", 8878)
    assert (config.osc_host, config.osc_port) == ("127.0.0.2", 57999)

    config.app_view = "map"
    config.save(path)
    persisted = json.loads(path.read_text(encoding="utf-8"))

    assert (persisted["http_host"], persisted["http_port"]) == ("0.0.0.0", 8768)
    assert (persisted["osc_host"], persisted["osc_port"]) == ("127.0.0.1", 57130)
    assert persisted["app_view"] == "map"


def test_forecast_location_catalogs_default_to_nineteen_and_persist(tmp_path):
    path = tmp_path / "config.json"
    config = AppConfig()
    config.ocean_swell_locations[0] = {
        "name": "Custom Atlantic",
        "latitude": 42.5,
        "longitude": -67.25,
    }
    config.save(path)

    reloaded = AppConfig.load(path)

    assert len(reloaded.ocean_swell_locations) == 19
    assert len(reloaded.storm_outlook_locations) == 19
    assert reloaded.ocean_swell_locations[0]["name"] == "Custom Atlantic"


def test_forecast_locations_require_nineteen_distinct_world_coordinates():
    locations = [
        {"name": f"Point {index}", "latitude": index - 9, "longitude": index * 5}
        for index in range(19)
    ]
    assert len(validate_forecast_locations(locations, "Test")) == 19

    with pytest.raises(ValueError, match="exactly 19"):
        validate_forecast_locations(locations[:-1], "Test")
    locations[1]["latitude"] = locations[0]["latitude"]
    locations[1]["longitude"] = locations[0]["longitude"]
    with pytest.raises(ValueError, match="distinct coordinates"):
        validate_forecast_locations(locations, "Test")


def test_glm_can_be_disabled_after_configuration_migration(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"config_revision": 2, "enabled_sources": ["usgs"]}),
        encoding="utf-8",
    )

    config = AppConfig.load(path)

    assert config.enabled_sources == ["usgs"]


def test_eumetsat_source_requires_both_credentials():
    config = AppConfig(
        enabled_sources=["eumetsat_mtg_li"],
        eumetsat_consumer_key="consumer-key",
    )

    with pytest.raises(ValueError, match="Consumer Key and Consumer Secret"):
        config.validate()

    config.eumetsat_consumer_secret = "consumer-secret"
    config.validate()

    assert config.enabled_sources == ["eumetsat_mtg_li"]
    assert config.eumetsat_consumer_key == "consumer-key"
    assert config.eumetsat_consumer_secret == "consumer-secret"


def test_volume_slots_are_independent_and_zero_silences_only_that_slot():
    config = AppConfig(
        event_instruments={
            "event_1": "seismic_bells",
            "event_2": "seismic_bells",
            "event_3": "seismic_bells",
            "background": "ocean_swell",
        },
        instrument_volumes={
            "event_1": 0.8,
            "event_2": 0.0,
            "event_3": 0.3,
            "background": 0.6,
        },
    )
    config.validate()

    assert config.voices_for_event("earthquake") == (
        ("seismic_bells", 0.8), ("seismic_bells", 0.3)
    )
    assert config.volume_slots()["background"] == 0.6


def test_volume_slots_reject_out_of_range_values():
    with pytest.raises(ValueError, match="Event 1 volume must be 0..1"):
        volume_mappings_for_slots({"event_1": 1.2})


def test_unset_volumes_default_to_full_volume(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "instrument_volumes": {"event_2": 0, "event_3": 0.45},
        "announcement_volume": 0.7,
    }), encoding="utf-8")

    config = AppConfig.load(path)

    assert config.volume_slots() == {"background": 1, "event_1": 1, "event_2": 0, "event_3": 0.45}
    assert config.announcement_volume == 0.7


def test_lightning_sample_rate_defaults_to_one_and_is_bounded():
    config = AppConfig()
    config.validate()
    assert config.lightning_sample_rate == 1

    config.lightning_sample_rate = 99
    config.validate()
    assert config.lightning_sample_rate == 11


def test_default_data_directory_is_independent_of_working_directory(monkeypatch, tmp_path):
    from pathlib import Path
    from gaiascapes_host.config import resolve_data_dir

    monkeypatch.delenv('GAIA_SCAPE_DATA_DIR', raising=False)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    assert resolve_data_dir() == tmp_path / 'Gaiascapes' / 'data'
    monkeypatch.setenv('GAIA_SCAPE_DATA_DIR', str(tmp_path / 'custom' / 'data'))
    assert resolve_data_dir() == tmp_path / 'custom' / 'data'


def test_credential_fields_are_omitted_from_repr():
    config = AppConfig(eumetsat_consumer_key='demo-key',
                       eumetsat_consumer_secret='demo-secret',
                       xeno_canto_api_key='demo-bird-key')
    assert all(value not in repr(config) for value in ('demo-key', 'demo-secret', 'demo-bird-key'))


def test_system_location_setting_requires_a_boolean():
    with pytest.raises(ValueError, match='System location'):
        AppConfig(system_location_enabled='false').validate()


def test_legacy_frog_defaults_migrate_once_without_changing_custom_locations(tmp_path):
    path = tmp_path / "config.json"
    locations = _legacy_frog_locations()
    custom = {"name": "My wetland", "latitude": 40.1, "longitude": -75.2}
    locations[6] = custom
    locations[0] = {"name": "My location: Denver", "latitude": 39.7, "longitude": -105.0}
    path.write_text(json.dumps({"config_revision": 6, "frog_calls_locations": locations}))
    original = path.read_bytes()
    config = AppConfig.load(path)
    expected = default_frog_locations()
    expected[6] = custom
    assert config.frog_calls_locations == expected
    assert path.read_bytes() == original  # Loading does not write runtime settings.
    config.save(path)
    assert AppConfig.load(path).frog_calls_locations == expected
    config.frog_calls_locations[0] = locations[0]
    config.save(path)
    assert AppConfig.load(path).frog_calls_locations[0] == locations[0]


def test_frog_migration_preserves_custom_coordinates_that_match_a_replacement(tmp_path):
    path = tmp_path / "config.json"
    locations = _legacy_frog_locations()
    locations[1] = dict(default_frog_locations()[0], name="My Canadian wetland")
    path.write_text(json.dumps({"config_revision": 6, "frog_calls_locations": locations}))
    config = AppConfig.load(path)
    assert config.frog_calls_locations[:2] == locations[:2]
    assert len(config.frog_calls_locations) == 19


def test_all_legacy_frog_defaults_migrate_to_verified_regions(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"frog_calls_locations": _legacy_frog_locations()}))
    assert AppConfig.load(path).frog_calls_locations == default_frog_locations()

def test_legacy_complete_marine_catalogs_expand_without_changing_custom_selections(tmp_path):
    """Existing default users get nineteen sites; intentional subsets stay intact."""
    from gaiascapes_host.sanctsound import default_regions

    path = tmp_path / "config.json"
    original = {
        "config_revision": 7,
        "whale_song_regions": ["ci02", "ci04", "hi01", "hi03", "hi05", "oc02"],
        "dolphin_calls_regions": ["ci01", "ci04", "fk03", "gr01", "hi03", "hi04", "mb02", "oc02", "pm01", "pm05", "sb03"],
    }
    path.write_text(json.dumps(original))
    config = AppConfig.load(path)
    assert config.whale_song_regions == default_regions("whale_song")
    assert config.dolphin_calls_regions == default_regions("dolphin_calls")
    assert json.loads(path.read_text()) == original
    original.update(whale_song_regions=["hi01"], dolphin_calls_regions=["fk03", "hi04"])
    path.write_text(json.dumps(original))
    config = AppConfig.load(path)
    assert config.whale_song_regions == ["hi01"]
    assert config.dolphin_calls_regions == ["fk03", "hi04"]


def test_saved_whale_sites_are_preserved_when_catalog_clips_change(tmp_path):
    path = tmp_path / "config.json"
    selected = ["hi01", "gr01", "oc03", "ci04"]
    original = {"config_revision": 8, "whale_song_regions": selected, "dolphin_calls_regions": ["gr01"]}
    path.write_text(json.dumps(original))

    config = AppConfig.load(path)

    assert config.config_revision == 8
    assert config.whale_song_regions == selected
    assert config.dolphin_calls_regions == ["gr01"]
    assert json.loads(path.read_text()) == original


def test_new_sound_defaults_and_saved_choices_are_preserved(tmp_path):
    config = AppConfig.load(tmp_path / 'config.json')
    assert config.enabled_sources == ['usgs', 'open_meteo_marine', 'open_meteo_storm', 'noaa_glm']
    assert all(getattr(config, f'{kind}_enabled') for kind in (
        'birdsong', 'frog_calls', 'whale_song', 'dolphin_calls',
        'bear_calls', 'feline_calls', 'canine_calls', 'elephant_calls', 'primate_calls',
    ))
    assert config.birdsong_provider == 'wikimedia_commons'
    assert config.announcements_enabled is False
    assert config.units == 'metric'
    assert config.system_location_enabled is True
    assert config.instrument_slots() == {
        'background': 'birdsong', 'event_1': 'earthquake',
        'event_2': 'natural_thunder', 'event_3': 'none',
    }
    config.event_instruments['background'] = 'ocean_swell'
    config.frog_calls_enabled = False
    config.units = 'imperial'
    config.save(tmp_path / 'config.json')
    restored = AppConfig.load(tmp_path / 'config.json')
    assert restored.instrument_slots()['background'] == 'ocean_swell'
    assert restored.frog_calls_enabled is False
    assert restored.units == 'imperial'


@pytest.mark.parametrize('background,provider,enabled,requires_key', [
    ('birdsong', 'wikimedia_commons', True, False),
    ('birdsong', 'xeno_canto', True, True),
    ('birdsong', 'xeno_canto', False, False),
    ('frog_calls', 'wikimedia_commons', True, True),
    ('frog_calls', 'wikimedia_commons', False, False),
    ('ocean_swell', 'xeno_canto', True, False),
])
def test_xeno_key_is_required_only_for_selected_enabled_background(background, provider, enabled, requires_key):
    config = AppConfig(birdsong_provider=provider, birdsong_enabled=enabled, frog_calls_enabled=enabled)
    config.event_instruments['background'] = background
    if requires_key:
        with pytest.raises(ValueError, match='Xeno-canto'):
            config.validate()
    else:
        config.validate()
