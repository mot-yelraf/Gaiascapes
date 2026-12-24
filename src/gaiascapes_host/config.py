"""Runtime configuration and installed-data path handling.

Configuration loading migrates older installations, validates user settings,
applies supported environment overrides, and saves state beside runtime data.
"""

from __future__ import annotations

import json
import math
import os
import platform
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .announcements import (
    ANNOUNCEMENT_SYNTHESIZERS, ANNOUNCEMENT_VARIANTS, ANNOUNCEMENT_VOICES, INTERFACE_VOICE,
)
from .mammals import MAMMAL_KINDS
from .sanctsound import MARINE_KINDS, default_regions, validate_regions
from .open_meteo import STORM_LOCATIONS, SURF_LOCATIONS
from .user_recordings import load_user_recordings


DEFAULT_USGS_URL = (
    "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"
)
NEARBY_BIRDSONG_PROVIDERS = frozenset({"wikimedia_commons_nearby", "xeno_canto_nearby"})
XENO_CANTO_BIRDSONG_PROVIDERS = frozenset({"xeno_canto", "xeno_canto_nearby"})
DISPLAY_CHOICES = {
    "language_mode": ("system", "english"),
    "theme": ("earth", "wind", "fire", "ocean"),
    "background_animation": ("burst", "paint", "murmuration"),
    "background_palette": ("natural", "aurora", "wildflower", "pastel", "random"),
    "background_murmuration_palette": ("natural", "aurora", "wildflower", "pastel", "random"),
    "background_paint_shape": ("bloom", "watercolor", "ribbon", "spiral", "random"),
    "background_events": ("background", "events", "both"),
    "weather_overlay": ("off", "radar", "satellite", "rain_thunder", "wind", "temperature", "rotate"),
}
SUPPORTED_SOURCES = (
    "usgs",
    "open_meteo_marine",
    "open_meteo_storm",
    "noaa_glm",
    "eumetsat_mtg_li",
    "kma_lightning",
)
EVENT_VOICE_OPTIONS = (
    "earthquake",
    "tidal_bell",
    "seismic_bells",
    "lightning_glass",
    "natural_thunder",
    "test_tone",
    "none",
)
FIXED_RECORDING_KINDS = (*MAMMAL_KINDS, "waterfall")
BACKGROUND_INSTRUMENT_OPTIONS = (
    "ocean_swell", "storm_potential", "birdsong", "frog_calls", "whale_song", "dolphin_calls", *FIXED_RECORDING_KINDS, "random", "none"
)
EVENT_INSTRUMENT_OPTIONS = {
    **{kind: (kind, "none") for kind in FIXED_RECORDING_KINDS},
    "earthquake": ("earthquake", "seismic_bells", "test_tone", "volcanic_eruption", "none"),
    "ocean_swell": ("ocean_swell", "none"),
    "tide_turn": ("tidal_bell", "none"),
    "lightning_flash": ("lightning_glass", "natural_thunder", "none"),
    "storm_potential": ("storm_potential", "none"),
    "birdsong": ("birdsong", "none"),
    "frog_calls": ("frog_calls", "none"),
    "whale_song": ("whale_song", "none"),
    "dolphin_calls": ("dolphin_calls", "none"),
}
EVENT_KIND_BY_VOICE = {
    "earthquake": "earthquake",
    "seismic_bells": "earthquake",
    "tidal_bell": "tide_turn",
    "lightning_glass": "lightning_flash",
    "natural_thunder": "lightning_flash",
    "test_tone": "earthquake",
}
DEFAULT_INSTRUMENT_SLOTS = {
    "event_1": "earthquake",
    "event_2": "natural_thunder",
    "event_3": "none",
    "background": "birdsong",
}
DEFAULT_INSTRUMENT_VOLUMES = {
    "event_1": 1.0,
    "event_2": 1.0,
    "event_3": 1.0,
    "background": 1.0,
}
SUPPORTED_INSTRUMENTS = tuple(
    dict.fromkeys(instrument for values in EVENT_INSTRUMENT_OPTIONS.values() for instrument in values)
)
FORECAST_LOCATION_COUNT = 19


def default_forecast_locations(locations) -> list[dict]:
    """Return a JSON-safe editable copy of a provider location catalog."""
    return [
        {"name": place, "latitude": latitude, "longitude": longitude}
        for _slug, place, latitude, longitude in locations
    ]


def default_birdsong_locations() -> list[dict]:
    """Return the nineteen editable Birdsong region centers."""
    return [
        {"name": name, "latitude": latitude, "longitude": longitude}
        for name, latitude, longitude in (
            ('Boreal Canada', 53.0, -106.0),
            ('Costa Rican Cloud Forest', 10.3, -84.8),
            ('Ecuadorian Andes', -0.7, -78.6),
            ('Brazilian Atlantic Forest', -24.0, -47.5),
            ('Northwestern Argentina', -25.2, -65.8),
            ('Eastern Poland', 52.7, 23.8),
            ('Danube Delta, Romania', 45.1, 29.3),
            ('Scottish Highlands', 57.0, -3.4),
            ('Northern Morocco', 35.0, -5.4),
            ('Central Kenya', -0.9, 36.7),
            ('Okavango Delta, Botswana', -19.3, 22.9),
            ('Eastern Madagascar', -18.8, 48.4),
            ('Western Ghats, India', 11.7, 76.1),
            ('Borneo, Malaysia', 5.0, 117.7),
            ('Central Japan', 36.2, 138.2),
            ('Sundarbans, Bangladesh', 22.0, 89.5),
            ('South African Bushveld', -25.7, 28.2),
            ('Eastern Australia', -27.9, 153.2),
            ('North Island, New Zealand', -38.5, 175.4),
        )
    ]


def locations_with_system_location(locations: list[dict], location: dict | None) -> list[dict]:
    """Place the host first while preserving nineteen distinct sampling points."""
    catalog = [dict(item) for item in locations]
    if location is None:
        return catalog
    first = {
        "name": ("My location: " + str(location.get("name") or "Approximate host location"))[:80],
        "latitude": location["latitude"],
        "longitude": location["longitude"],
    }
    coordinate = (round(float(first["latitude"]), 4), round(float(first["longitude"]), 4))
    # If the host matches another slot, swap that slot with the old first
    # location rather than introduce a duplicate or shrink the catalog.
    for index, item in enumerate(catalog[1:], start=1):
        if (round(item["latitude"], 4), round(item["longitude"], 4)) == coordinate:
            catalog[index] = catalog[0]
            break
    catalog[0] = first
    return validate_forecast_locations(catalog, "Sound locations")


def _legacy_frog_locations() -> list[dict]:
    """Return the original region centers for one-time configuration migration."""
    return [
        {"name": name, "latitude": latitude, "longitude": longitude}
        for name, latitude, longitude in (
            ("Algonquin, Canada", 45.8, -78.4),
            ("Everglades, United States", 25.3, -80.9),
            ("Veracruz, Mexico", 19.5, -96.9),
            ("Sarapiqui, Costa Rica", 10.4, -84.0),
            ("Mindo, Ecuador", -0.05, -78.77),
            ("Atlantic Forest, Brazil", -24.0, -47.5),
            ("Misiones, Argentina", -26.0, -54.5),
            ("Camargue, France", 43.5, 4.5),
            ("Norfolk Broads, United Kingdom", 52.7, 1.5),
            ("Biebrza, Poland", 53.5, 22.8),
            ("Doñana, Spain", 37.0, -6.4),
            ("Rif Mountains, Morocco", 35.0, -5.3),
            ("Kakamega, Kenya", 0.3, 34.9),
            ("KwaZulu-Natal, South Africa", -28.4, 32.3),
            ("Andasibe, Madagascar", -18.9, 48.4),
            ("Western Ghats, India", 11.7, 76.1),
            ("Sabah, Malaysia", 5.0, 117.7),
            ("Okinawa, Japan", 26.7, 128.2),
            ("Wet Tropics, Australia", -17.0, 145.6),
        )
    ]


def default_frog_locations() -> list[dict]:
    """Return nineteen regions verified against the Xeno-canto playback filters."""
    return [
        {"name": name, "latitude": latitude, "longitude": longitude}
        for name, latitude, longitude in (
            ("Montmorency Forest, Canada", 47.3205, -71.1411),
            ("Everglades, United States", 25.3, -80.9),
            ("Veracruz, Mexico", 19.5, -96.9),
            ("Sarapiqui, Costa Rica", 10.4, -84.0),
            ("Mindo, Ecuador", -0.05, -78.77),
            ("Atlantic Forest, Brazil", -24.0, -47.5),
            ("Riachuelo, Argentina", -27.5824, -58.7597),
            ("Camargue, France", 43.5, 4.5),
            ("Rainham Marshes, United Kingdom", 51.4946, 0.1946),
            ("Biebrza, Poland", 53.5, 22.8),
            ("Doñana, Spain", 37.0, -6.4),
            ("Lake Dayet Srij, Morocco", 31.0813, -4.0407),
            ("Lambwe, Kenya", -0.6066, 34.3303),
            ("Skukuza, South Africa", -24.9953, 31.5928),
            ("Linnei, Taiwan", 23.7263, 120.6225),
            ("Western Ghats, India", 11.7, 76.1),
            ("Sabah, Malaysia", 5.0, 117.7),
            ("Okinawa, Japan", 26.7, 128.2),
            ("Wet Tropics, Australia", -17.0, 145.6),
        )
    ]


@dataclass
class AppConfig:
    """Validated runtime settings stored alongside application data."""

    config_revision: int = 8
    http_host: str = "0.0.0.0"
    http_port: int = 8769
    usgs_url: str = DEFAULT_USGS_URL
    poll_seconds: int = 60
    retention_days: int = 7
    replay_hours: float = 2.0
    performance_seconds: float = 120.0
    live_mode: str = "continuous"
    app_view: str = "dashboard"
    sound_location_order: str = "sequential"
    language_mode: str = "system"
    theme: str = "earth"
    background_animation: str = "murmuration"
    background_palette: str = "natural"
    background_murmuration_palette: str = "aurora"
    background_paint_shape: str = "bloom"
    background_events: str = "background"
    map_projection: str = "eckert_iv"
    map_center_longitude: int = 0
    weather_overlay: str = "rotate"
    system_location_enabled: bool = True
    system_location_override: dict | None = None
    continuous_interval_seconds: float = 23.0
    osc_host: str = "127.0.0.1"
    osc_port: int = 57130
    osc_enabled: bool = True
    units: str = "metric"
    announcements_enabled: bool = False
    announcement_synthesizer: str = field(
        default_factory=lambda: "macos-say" if platform.system() == "Darwin" else "auto",
    )
    announcement_voice: str = INTERFACE_VOICE
    announcement_variant: str = "female"
    announcement_volume: float = 1.0
    enabled_sources: list[str] = field(
        default_factory=lambda: ["usgs", "open_meteo_marine", "open_meteo_storm", "noaa_glm"]
    )
    event_instruments: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_INSTRUMENT_SLOTS)
    )
    instrument_volumes: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_INSTRUMENT_VOLUMES)
    )
    lightning_sample_rate: int = 1
    kma_api_key: str = field(default="", repr=False)
    eumetsat_consumer_key: str = field(default="", repr=False)
    eumetsat_consumer_secret: str = field(default="", repr=False)
    whale_song_enabled: bool = True
    dolphin_calls_enabled: bool = True
    whale_song_regions: list[str] = field(default_factory=lambda: default_regions("whale_song"))
    dolphin_calls_regions: list[str] = field(default_factory=lambda: default_regions("dolphin_calls"))
    feline_calls_enabled: bool = True
    canine_calls_enabled: bool = True
    elephant_calls_enabled: bool = True
    bear_calls_enabled: bool = True
    primate_calls_enabled: bool = True
    waterfall_enabled: bool = True
    frog_calls_enabled: bool = True
    frog_calls_locations: list[dict] = field(default_factory=default_frog_locations)
    birdsong_enabled: bool = True
    birdsong_provider: str = "wikimedia_commons"
    birdsong_nearby_location: dict | None = None
    xeno_canto_api_key: str = field(default="", repr=False)
    birdsong_locations: list[dict] = field(default_factory=default_birdsong_locations)
    ocean_swell_locations: list[dict] = field(
        default_factory=lambda: default_forecast_locations(SURF_LOCATIONS)
    )
    storm_outlook_locations: list[dict] = field(
        default_factory=lambda: default_forecast_locations(STORM_LOCATIONS)
    )

    def manual_system_location(self) -> dict | None:
        """Return the configured host coordinates in the location API format."""
        if self.system_location_override is None:
            return None
        latitude = self.system_location_override["latitude"]
        longitude = self.system_location_override["longitude"]
        return {"name": f"{latitude:.4f}, {longitude:.4f}", "latitude": latitude,
                "longitude": longitude, "provider": "manual"}

    def nearby_birdsong_center(self) -> dict | None:
        """Resolve a pinned center or the approximate host location."""
        return self.birdsong_nearby_location or self.nearby_birdsong_host()

    def nearby_birdsong_host(self) -> dict | None:
        """Return the manual host center or the existing GeoIP sampling center."""
        manual = self.manual_system_location()
        if manual is not None:
            return {key: manual[key] for key in ("name", "latitude", "longitude")}
        if self.system_location_enabled and self.birdsong_locations:
            first = self.birdsong_locations[0]
            if first["name"].startswith("My location: "):
                return first
        return None

    @classmethod
    def load(cls, path: Path) -> "AppConfig":
        """Load recognized settings, tolerating absent and future fields."""
        config = cls()
        if path.exists():
            document = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(document, dict):
                raise ValueError("Configuration must be a JSON object")
            recognized = {item.name for item in fields(cls)}
            for key, value in document.items():
                if key in recognized:
                    setattr(config, key, value)
            if int(document.get("config_revision", 0)) < 2:
                if "noaa_glm" not in config.enabled_sources:
                    config.enabled_sources.append("noaa_glm")
            if int(document.get("config_revision", 0)) < 6:
                config.config_revision = 6
            if int(document.get("config_revision", 0)) < 7:
                config._migrate_frog_locations()
                config.config_revision = 7
            if int(document.get("config_revision", 0)) < 8:
                config._migrate_marine_regions()
                config.config_revision = 8
            config._migrate_legacy_instruments()
            # v0.26.236.36 lengthened the original, non-user-facing default.
            if document.get("continuous_interval_seconds") in {12, 12.0}:
                config.continuous_interval_seconds = 23.0
        config._user_recording_kinds = {entry["kind"] for entry in load_user_recordings(path.parent)}
        config.apply_environment()
        config.validate()
        return config

    def _migrate_marine_regions(self) -> None:
        """Expand old complete marine defaults while preserving custom subsets."""
        legacy = {
            "whale_song": ["ci02", "ci04", "hi01", "hi03", "hi05", "oc02"],
            "dolphin_calls": ["ci01", "ci04", "fk03", "gr01", "hi03", "hi04", "mb02", "oc02", "pm01", "pm05", "sb03"],
        }
        for kind, regions in legacy.items():
            if getattr(self, f"{kind}_regions") == regions:
                setattr(self, f"{kind}_regions", default_regions(kind))

    def _migrate_frog_locations(self) -> None:
        """Replace untouched legacy frog centers while preserving custom entries."""
        if not isinstance(self.frog_calls_locations, list):
            return
        legacy = _legacy_frog_locations()
        defaults = default_frog_locations()
        for index, location in enumerate(self.frog_calls_locations):
            replacement = None
            for old, new in zip(legacy, defaults):
                if location == old:
                    replacement = new
                    break
            # Earlier startup logic automatically inserted an unverified host.
            if (index == 0 and isinstance(location, dict)
                    and str(location.get("name", "")).startswith("My location: ")):
                replacement = defaults[0]
            if replacement is not None and not any(
                other_index != index and isinstance(other, dict)
                and (other.get("latitude"), other.get("longitude"))
                == (replacement["latitude"], replacement["longitude"])
                for other_index, other in enumerate(self.frog_calls_locations)
            ):
                self.frog_calls_locations[index] = dict(replacement)

    def apply_environment(self) -> None:
        """Apply process-only overrides without making them persistent settings."""
        persisted_values = getattr(self, "_persisted_environment_values", {})
        if value := os.environ.get("GAIA_SCAPE_HTTP_HOST"):
            persisted_values.setdefault("http_host", self.http_host)
            self.http_host = value
        if value := os.environ.get("GAIA_SCAPE_HTTP_PORT"):
            persisted_values.setdefault("http_port", self.http_port)
            self.http_port = int(value)
        if value := os.environ.get("GAIA_SCAPE_OSC_HOST"):
            persisted_values.setdefault("osc_host", self.osc_host)
            self.osc_host = value
        if value := os.environ.get("GAIA_SCAPE_OSC_PORT"):
            persisted_values.setdefault("osc_port", self.osc_port)
            self.osc_port = int(value)
        self._persisted_environment_values = persisted_values

    def validate(self) -> None:
        """Normalize values and reject unsafe ranges."""
        self.http_host = str(self.http_host).strip() or "0.0.0.0"
        self.config_revision = max(8, int(self.config_revision))
        self.osc_host = str(self.osc_host).strip() or "127.0.0.1"
        self.usgs_url = str(self.usgs_url).strip()
        if not self.usgs_url.startswith("https://"):
            raise ValueError("USGS URL must use HTTPS")
        if not isinstance(self.system_location_enabled, bool):
            raise ValueError("System location enabled must be true or false")
        if self.system_location_override is not None:
            if not isinstance(self.system_location_override, dict):
                raise ValueError("Host location must include latitude and longitude")
            location = _validate_sound_location({**self.system_location_override, "name": "Host"}, "Host location")
            self.system_location_override = {key: location[key] for key in ("latitude", "longitude")}
        self.http_port = _port(self.http_port, "HTTP")
        self.osc_port = _port(self.osc_port, "OSC")
        self.poll_seconds = max(60, int(self.poll_seconds))
        self.retention_days = max(1, min(365, int(self.retention_days)))
        self.replay_hours = max(0.05, min(24.0, float(self.replay_hours)))
        self.performance_seconds = max(1.0, min(3600.0, float(self.performance_seconds)))
        self.live_mode = str(self.live_mode).strip().lower()
        if self.live_mode not in {"capture", "continuous"}:
            raise ValueError("Live mode must be capture or continuous")
        self.app_view = str(self.app_view).strip().lower()
        if self.app_view not in {"dashboard", "map"}:
            raise ValueError("App view must be dashboard or map")
        if self.sound_location_order not in {"sequential", "random"}:
            raise ValueError("Sound location order must be sequential or random")
        for name, choices in DISPLAY_CHOICES.items():
            if getattr(self, name) not in choices:
                raise ValueError(f"Unsupported display setting: {name}")
        self.map_projection = str(self.map_projection).strip().lower()
        if self.map_projection not in {"robinson", "eckert_iv"}:
            raise ValueError("Projection model must be Robinson or Eckert IV")
        if type(self.map_center_longitude) is not int or self.map_center_longitude not in {0, 90, -90, 180}:
            raise ValueError("Map center longitude must be 0, 90, -90, or 180")
        self.continuous_interval_seconds = max(
            5.0, min(300.0, float(self.continuous_interval_seconds))
        )
        self.osc_enabled = bool(self.osc_enabled)
        if type(self.announcements_enabled) is not bool:
            raise ValueError("Announcement enabled setting must be a boolean")
        if self.announcement_synthesizer not in ANNOUNCEMENT_SYNTHESIZERS:
            raise ValueError("Unsupported announcement synthesizer")
        if self.announcement_voice != INTERFACE_VOICE and self.announcement_voice not in ANNOUNCEMENT_VOICES:
            raise ValueError("Unsupported announcement dialect")
        if self.announcement_variant not in ANNOUNCEMENT_VARIANTS:
            raise ValueError("Unsupported announcement voice variant")
        self.announcement_volume = float(self.announcement_volume)
        if not math.isfinite(self.announcement_volume) or not 0 <= self.announcement_volume <= 1:
            raise ValueError("Announcement volume must be between 0 and 1")
        self.units = str(self.units).strip().lower()
        if self.units not in {"metric", "imperial"}:
            raise ValueError("Units must be metric or imperial")
        if not isinstance(self.enabled_sources, list):
            raise ValueError("Enabled sources must be a list")
        self.enabled_sources = [
            source for source in SUPPORTED_SOURCES if source in self.enabled_sources
        ]
        if not isinstance(self.event_instruments, dict):
            raise ValueError("Event instrument mappings must be an object")
        self.event_instruments = event_mappings_for_slots(self.event_instruments)
        self.instrument_volumes = volume_mappings_for_slots(self.instrument_volumes)
        self.lightning_sample_rate = max(
            1, min(11, int(self.lightning_sample_rate))
        )
        self.kma_api_key = _credential(self.kma_api_key, "KMA API key")
        if "kma_lightning" in self.enabled_sources and not self.kma_api_key:
            raise ValueError("KMA lightning requires an API key")
        self.eumetsat_consumer_key = _credential(
            self.eumetsat_consumer_key, "EUMETSAT Consumer Key"
        )
        self.eumetsat_consumer_secret = _credential(
            self.eumetsat_consumer_secret, "EUMETSAT Consumer Secret"
        )
        for kind in MARINE_KINDS:
            if not isinstance(getattr(self, f"{kind}_enabled"), bool):
                raise ValueError(f"{kind} enabled must be a boolean")
            setattr(self, f"{kind}_regions", validate_regions(getattr(self, f"{kind}_regions"), kind))
        for kind in FIXED_RECORDING_KINDS:
            if type(getattr(self, f"{kind}_enabled")) is not bool:
                raise ValueError(f"{kind} enabled setting must be a boolean")
        if not isinstance(self.frog_calls_enabled, bool):
            raise ValueError("Frog Calls enabled must be a boolean")
        if not isinstance(self.birdsong_enabled, bool):
            raise ValueError("Birdsong enabled must be a boolean")
        self.xeno_canto_api_key = _credential(self.xeno_canto_api_key, "Xeno-canto API key")
        if self.birdsong_provider not in {"wikimedia_commons", "xeno_canto", *NEARBY_BIRDSONG_PROVIDERS}:
            raise ValueError("Unsupported birdsong provider")
        background = self.event_instruments["background"]
        if not self.xeno_canto_api_key and background not in getattr(self, "_user_recording_kinds", ()):
            if background == "frog_calls" and self.frog_calls_enabled:
                raise ValueError("Frog Calls requires a Xeno-canto API key")
            if (background == "birdsong" and self.birdsong_enabled
                    and self.birdsong_provider in XENO_CANTO_BIRDSONG_PROVIDERS):
                raise ValueError("Xeno-canto Birdsong requires an API key")
        if "eumetsat_mtg_li" in self.enabled_sources and not (
            self.eumetsat_consumer_key and self.eumetsat_consumer_secret
        ):
            raise ValueError(
                "EUMETSAT MTG Lightning requires a Consumer Key and Consumer Secret"
            )
        self.frog_calls_locations = validate_forecast_locations(
            self.frog_calls_locations, "Frog Calls"
        )
        self.birdsong_locations = validate_forecast_locations(
            self.birdsong_locations, "Birdsong"
        )
        if self.birdsong_nearby_location is not None:
            self.birdsong_nearby_location = _validate_sound_location(
                self.birdsong_nearby_location, "Nearby Birdsong location"
            )
        self.ocean_swell_locations = validate_forecast_locations(
            self.ocean_swell_locations, "Ocean Swells"
        )
        self.storm_outlook_locations = validate_forecast_locations(
            self.storm_outlook_locations, "Storm Outlook"
        )

    def instrument_slots(self) -> dict[str, str]:
        """Return the user-facing event and background musical roles."""
        return dict(self.event_instruments)

    def volume_slots(self) -> dict[str, float]:
        """Return independent gain settings for each musical role."""
        return dict(self.instrument_volumes)

    def voices_for_event(self, kind: str) -> tuple[tuple[str, float], ...]:
        """Return matching event-slot instruments with their independent gains."""
        return tuple(
            (instrument, self.instrument_volumes[slot])
            for slot in ("event_1", "event_2", "event_3")
            if (instrument := self.event_instruments[slot]) != "none"
            and EVENT_KIND_BY_VOICE[instrument] == kind
            and self.instrument_volumes[slot] > 0
        )

    def instruments_for_event(self, kind: str) -> tuple[str, ...]:
        """Return each independently selected voice triggered by an event kind."""
        return tuple(instrument for instrument, _gain in self.voices_for_event(kind))

    def background_mappings(self, *, selection: str | None = None) -> dict[str, str]:
        """Return renderer mappings for the configured or resolved background."""
        background = self.event_instruments["background"] if selection is None else selection
        return {
            "earthquake": "none",
            "tide_turn": "none",
            "ocean_swell": "ocean_swell" if background == "ocean_swell" else "none",
            "storm_potential": (
                "storm_potential" if background == "storm_potential" else "none"
            ),
            "birdsong": "birdsong" if background == "birdsong" and self.birdsong_enabled else "none",
            "frog_calls": "frog_calls" if background == "frog_calls" and self.frog_calls_enabled else "none",
            **{kind: kind if background == kind and getattr(self, f"{kind}_enabled") else "none"
               for kind in (*MARINE_KINDS, *FIXED_RECORDING_KINDS)},
        }

    def _migrate_legacy_instruments(self) -> None:
        """Translate older configurations into the current musical roles."""
        if not isinstance(self.event_instruments, dict):
            return
        mappings = dict(self.event_instruments)
        if {"event_1", "event_2", "background"}.issubset(mappings):
            mappings.setdefault("event_3", "lightning_glass")
            self.event_instruments = mappings
            return
        event_1 = mappings.get("earthquake", "earthquake")
        event_2 = mappings.get("tide_turn", "tidal_bell")
        if event_1 not in EVENT_VOICE_OPTIONS:
            event_1 = "earthquake"
        if event_2 not in EVENT_VOICE_OPTIONS:
            event_2 = "tidal_bell"
        ocean_selected = mappings.get("ocean_swell") == "ocean_swell"
        storm_selected = mappings.get("storm_potential") == "storm_potential"
        if ocean_selected:
            background = "ocean_swell"
        elif storm_selected:
            background = "storm_potential"
        else:
            background = "none"
        self.event_instruments = {
            "event_1": event_1,
            "event_2": event_2,
            "event_3": "lightning_glass",
            "background": background,
        }

    def save(self, path: Path) -> None:
        """Atomically save the current configuration."""
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        document = asdict(self)
        document.update(getattr(self, "_persisted_environment_values", {}))
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def resolve_data_dir() -> Path:
    """Resolve writable state without depending on the source checkout."""
    override = os.environ.get("GAIA_SCAPE_DATA_DIR")
    return Path(override).expanduser().resolve() if override else Path.home() / "Gaiascapes" / "data"


def _credential(value: object, label: str) -> str:
    """Normalize a locally stored provider credential without logging it."""
    credential = str(value or "").strip()
    if len(credential) > 512 or any(ord(character) < 32 for character in credential):
        raise ValueError(f"{label} is invalid")
    return credential


def event_mappings_for_slots(slots: object) -> dict[str, str]:
    """Validate and preserve independent musical-role selections."""
    if not isinstance(slots, dict):
        raise ValueError("Instrument slots must be an object")
    selections = {}
    for number, default in enumerate(("", "", "none"), start=1):
        slot = f"event_{number}"
        instrument = str(slots.get(slot, default))
        if instrument == "volcanic_eruption":
            instrument = "earthquake"
        if instrument not in EVENT_VOICE_OPTIONS:
            raise ValueError(f"Unsupported Event {number} instrument: {instrument}")
        selections[slot] = instrument
    background = str(slots.get("background", ""))
    if background not in BACKGROUND_INSTRUMENT_OPTIONS:
        raise ValueError(f"Unsupported Background instrument: {background}")
    return {**selections, "background": background}


def event_kind_for_voice(instrument: str) -> str:
    """Resolve the environmental trigger represented by an event voice."""
    try:
        return EVENT_KIND_BY_VOICE[str(instrument)]
    except KeyError as exc:
        raise ValueError(f"Unsupported event instrument: {instrument}") from exc


def volume_mappings_for_slots(volumes: object) -> dict[str, float]:
    """Validate 0..1 gain controls for every independent musical role."""
    if not isinstance(volumes, dict):
        raise ValueError("Instrument volumes must be an object")
    normalized = {}
    for slot, default in DEFAULT_INSTRUMENT_VOLUMES.items():
        try:
            value = float(volumes.get(slot, default))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid {slot.replace('_', ' ')} volume") from exc
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"{slot.replace('_', ' ').title()} volume must be 0..1")
        normalized[slot] = value
    return normalized


def validate_forecast_locations(locations: object, label: str) -> list[dict]:
    """Validate one complete editable forecast sampling catalog."""
    if not isinstance(locations, list) or len(locations) != FORECAST_LOCATION_COUNT:
        raise ValueError(f"{label} must contain exactly {FORECAST_LOCATION_COUNT} locations")
    normalized = []
    coordinates = set()
    for index, location in enumerate(locations, start=1):
        location = _validate_sound_location(location, f"{label} location {index}")
        coordinate = (round(location["latitude"], 4), round(location["longitude"], 4))
        if coordinate in coordinates:
            raise ValueError(f"{label} locations must use distinct coordinates")
        coordinates.add(coordinate)
        normalized.append(location)
    return normalized


def _validate_sound_location(location: object, label: str) -> dict:
    if not isinstance(location, dict):
        raise ValueError(f"{label} must be an object")
    name = str(location.get("name", "")).strip()
    if not name or len(name) > 80:
        raise ValueError(f"{label} must have a name up to 80 characters")
    try:
        latitude = float(location.get("latitude"))
        longitude = float(location.get("longitude"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} has invalid coordinates") from exc
    if not -90.0 <= latitude <= 90.0 or not -180.0 <= longitude <= 180.0:
        raise ValueError(f"{label} is outside world coordinates")
    return {"name": name, "latitude": latitude, "longitude": longitude}


def _port(value: object, label: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError(f"{label} port must be between 1 and 65535")
    return port
