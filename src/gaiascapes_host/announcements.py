"""Offline spoken announcements for Gaiascapes background sounds.

The built-in say command is preferred on Macs; eSpeak NG remains the cross-platform
fallback. Bounded WAV clips are rendered beneath the selected installation's
data directory without requiring a running audio server.
"""

from collections import OrderedDict
import hashlib
import math
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import wave

from .localization import DisplayLocale, compass_direction_name, recording_names
from .mammals import MAMMAL_KINDS
from .macos_say import macos_say_available, render_macos_say, render_say, say_quark_paths


ANNOUNCEMENT_VOICES = {
    "en-us": "English — United States", "en-gb": "English — United Kingdom",
    "en-gb-scotland": "English — Scotland", "en-029": "English — Caribbean",
    "es": "Español — España", "es-419": "Español — Latinoamérica",
    "fr-fr": "Français — France", "fr-be": "Français — Belgique",
    "fr-ch": "Français — Suisse", "de": "Deutsch — Deutschland",
    "uk": "Українська — Україна", "pt": "Português — Portugal",
    "pt-br": "Português — Brasil", "fr-ca": "Français — Canada",
    "ar": "العربية", "hi": "हिन्दी", "it": "Italiano", "ja": "日本語",
    "nl": "Nederlands", "pl": "Polski", "cmn": "普通话",
    "id": "Bahasa Indonesia",
}
INTERFACE_VOICE = "interface"
_INTERFACE_VOICES = {
    "en": "en-us", "ar": "ar", "de": "de", "es": "es-419", "fr": "fr-ca",
    "hi": "hi", "it": "it", "ja": "ja", "nl": "nl", "pl": "pl",
    "pt": "pt-br", "uk": "uk", "zh": "cmn",
    "id": "id", "jv": "id", "su": "id",
}

ANNOUNCEMENT_SYNTHESIZERS = ("auto", "macos-say", "say", "espeak-ng")
ANNOUNCEMENT_VARIANTS = {"default": "", "male": "m2", "female": "f2"}
RECORDED_KINDS = ("birdsong", "frog_calls", "whale_song", "dolphin_calls", *MAMMAL_KINDS, "waterfall")
FORECAST_KINDS = {"ocean_swell", "storm_potential"}
INSTALL_MESSAGE = "Install eSpeak NG on the Gaiascapes host to enable announcements."


def interface_voice(language: str, region: str) -> str:
    """Select the interface language's voice, honoring supported dialects."""
    dialect = region.lower()
    if dialect == "es-es":
        return "es"
    if dialect == "pt-pt":
        return "pt"
    return dialect if dialect in ANNOUNCEMENT_VOICES else _INTERFACE_VOICES[language]


def native_announcement_backend(synthesizer: str) -> str | None:
    """Identify the available macOS engine selected for announcements."""
    if synthesizer in {"auto", "macos-say"} and macos_say_available():
        return "macOS say"
    if synthesizer == "say" and say_quark_paths():
        return "Say quark"
    return None


def announcement_install_message(synthesizer: str = "auto") -> str:
    """Explain how to enable the selected speech engine on this host."""
    if synthesizer == "say":
        return ('Say announcements require SuperCollider and the Say quark on this Mac. '
                'Rerun install.sh from the updated source checkout, or evaluate '
                'Quarks.install("https://github.com/adcxyz/say") in SuperCollider. '
                'Restart Gaiascapes and select Automatic or Say quark (macOS). '
                'eSpeak NG is optional when Say can render the selected voice.')
    if synthesizer == "macos-say" or (synthesizer == "auto" and platform.system() == "Darwin"):
        return "The built-in say command is unavailable on this host. " + INSTALL_MESSAGE
    return INSTALL_MESSAGE


def _recording_names_from_event(event: dict) -> tuple[str, str]:
    """Extract the named species and location, omitting coordinates."""
    if event.get("kind") not in RECORDED_KINDS:
        return "", ""
    traits = event.get("traits", {})
    title = str(traits.get("title") or "").removeprefix("File:").split(" · ")[0]
    # Commons catalog titles start with a binomial followed by the common name.
    title = re.sub(r"^[A-Z][a-z]+ [a-z]+\s+-\s+", "", title)
    title = re.sub(r"\s+XC\d+.*$|\.(?:mp3|ogg|wav|flac)$", "", title, flags=re.I)
    title = re.sub(r"\s+(?:vocalizations?|song|calls?|whistles?|clicks?)(?:\s+.*)?$", "", title, flags=re.I)
    species = str(traits.get("common_name") or title or traits.get("scientific_name") or "").strip()
    place = str(traits.get("place") or traits.get("region_name") or "").strip()
    if event["kind"] == "whale_song":
        # SanctSound names append a two-letter, two-digit hydrophone code.
        region, _, site = place.rpartition(" · ")
        if re.fullmatch(r"[A-Z]{2}[0-9]{2}", site, flags=re.I):
            place = region
    coordinates = re.sub(r"\b(?:latitude|longitude|lat|lon|long)\b", "", place, flags=re.I)
    if ((re.search(r"\d", place)
         and not re.search(r"[^\W\d_]", re.sub(r"[NSEWnsew]", "", coordinates)))
            or place.lower() in {"unknown", "unknown location", "unspecified"}):
        place = ""
    return ("", place) if event["kind"] == "waterfall" else (species, place)


def _spoken_text(species: str, place: str) -> str:
    text = ". ".join(part for part in (species[:160], place[:220]) if part)
    return " ".join(text.replace("[[", "").replace("]]", "").split())


def recording_announcement(event: dict) -> str:
    """Return the original catalog names for a recording announcement."""
    return _spoken_text(*_recording_names_from_event(event))


def localized_recording_announcement(event: dict, language: str) -> tuple[str, bool]:
    """Return localized catalog names and whether original wording was used."""
    species, place = _recording_names_from_event(event)
    if language == "en":
        return _spoken_text(species, place), False
    catalog = recording_names(language)
    known_species = catalog.get("species", {}).get(species.casefold())
    # Localize the region in catalog names that still include a site code.
    place_name, separator, site = place.partition(" · ")
    known_place = catalog.get("places", {}).get(place_name.casefold())
    display_place = known_place + separator + site if known_place else place
    fallback = bool((species and not known_species) or (place and not known_place))
    return _spoken_text(known_species or species, display_place), fallback


def forecast_announcement(event: dict, locale: DisplayLocale, units: str) -> str:
    """Speak available forecast measurements without turning missing data into zeroes."""
    traits = event.get("traits", {})
    tr = locale.translate
    imperial = units == "imperial"
    missing = traits.get("missing_forecast_fields", ())
    kind = event.get("kind")
    if kind not in FORECAST_KINDS:
        return ""
    sentences = []
    place = str(traits.get("place") or "").strip()
    if place:
        names = recording_names(locale.language).get("places", {})
        sentences.append(names.get(place.casefold(), place)[:140].rstrip(".") + ".")

    def number(key: str) -> float | None:
        value = traits.get(key)
        if key not in missing and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return value
        return None

    if kind == "ocean_swell":
        height = number("swell_height_m")
        wave_height = number("wave_height_m") if height is None else None
        period = number("swell_period_s")
        direction = number("swell_direction_deg")
        temperature = number("sea_surface_temperature_c")
        if height is not None:
            height_message = "Swell height: {height} feet." if imperial else "Swell height: {height} meters."
            sentences.append(tr(height_message, height=f"{height * 3.28084 if imperial else height:.1f}"))
        elif wave_height is not None:
            height_message = "Wave height: {height} feet." if imperial else "Wave height: {height} meters."
            sentences.append(tr(height_message, height=f"{wave_height * 3.28084 if imperial else wave_height:.1f}"))
        if period is not None:
            sentences.append(tr("Period: {period} seconds.", period=f"{period:g}"))
        if direction is not None:
            sentences.append(tr(
                "Direction: {direction}.", direction=tr(compass_direction_name(direction))
            ))
        if temperature is not None:
            message = (
                "Sea temperature: {temperature} degrees Fahrenheit." if imperial
                else "Sea temperature: {temperature} degrees Celsius."
            )
            displayed_temperature = temperature * 9 / 5 + 32 if imperial else temperature
            sentences.append(tr(message, temperature=f"{displayed_temperature:.1f}"))
    else:
        cape = number("cape_jkg")
        gust = number("wind_gust_kmh")
        if cape is not None:
            sentences.append(tr("Atmospheric instability: {cape} joules per kilogram.", cape=round(cape)))
        if gust is not None:
            gust_message = "Peak wind gusts: {wind} miles per hour." if imperial else "Peak wind gusts: {wind} kilometers per hour."
            sentences.append(tr(gust_message, wind=round(gust * 0.621371 if imperial else gust)))
    return " ".join(sentences)


def espeak_executable() -> str | None:
    """Find eSpeak NG on PATH or in its standard desktop install locations."""
    found = shutil.which("espeak-ng")
    if found:
        return found
    candidates = [Path("/opt/homebrew/bin/espeak-ng"), Path("/usr/local/bin/espeak-ng")]
    if os.name == "nt":
        candidates = [Path(os.environ.get(name, "C:/Program Files")) / "eSpeak NG/espeak-ng.exe"
                      for name in ("ProgramFiles", "ProgramFiles(x86)")]
    return next((str(path) for path in candidates if path.is_file()), None)


class AnnouncementRenderer:
    """Serialize optional speech generation with a bounded in-memory clip cache."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir) / "announcements"
        self._cache = OrderedDict()
        self._lock = threading.Lock()
        self.last_backend = ""
        self.last_fallback = ""

    def render(self, text: str, voice: str, variant: str = "default", synthesizer: str = "auto") -> bytes:
        """Render one short label as WAV, raising an operator-readable failure."""
        if (voice not in ANNOUNCEMENT_VOICES or variant not in ANNOUNCEMENT_VARIANTS
                or synthesizer not in ANNOUNCEMENT_SYNTHESIZERS
                or not text or len(text) > 400):
            raise ValueError("Invalid announcement text, dialect, or variant")
        executable = espeak_executable()
        native_backend = native_announcement_backend(synthesizer)
        if not executable and not native_backend:
            raise RuntimeError(announcement_install_message(synthesizer))
        suffix = ANNOUNCEMENT_VARIANTS[variant]
        espeak_dialect = "fr-fr" if voice == "fr-ca" else voice
        espeak_voice = f"{espeak_dialect}+{suffix}" if suffix else espeak_dialect
        key = hashlib.sha256(f"{synthesizer}\0{native_backend}\0{voice}\0{variant}\0{text}".encode()).hexdigest()
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                clip, self.last_backend, self.last_fallback = self._cache[key]
                return clip
            self.last_backend = "eSpeak NG"
            self.last_fallback = ""
            self.data_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="speech-", dir=self.data_dir) as temporary:
                output = Path(temporary) / "announcement.wav"
                if native_backend:
                    render_native = render_macos_say if native_backend == "macOS say" else render_say
                    try:
                        render_native(text, voice, variant, Path(temporary), output)
                        # Validate native output before deciding whether to fall back.
                        with wave.open(str(output), "rb") as audio:
                            if audio.getnframes() < 1 or audio.getnchannels() != 1 or output.stat().st_size > 4_000_000:
                                raise ValueError("Invalid native speech audio")
                        self.last_backend = native_backend
                    except (OSError, RuntimeError, subprocess.SubprocessError, wave.Error, EOFError, ValueError) as exc:
                        if not executable:
                            raise RuntimeError(f'{native_backend} could not render the announcement: {exc}. '
                                               'Choose an installed macOS voice matching the dialect and variant.') from exc
                        self.last_fallback = "Say voice unavailable or rendering failed; using eSpeak NG."
                elif synthesizer == "say":
                    self.last_fallback = "Say quark unavailable on this installation; using eSpeak NG."
                elif synthesizer == "macos-say" or (synthesizer == "auto" and platform.system() == "Darwin"):
                    self.last_fallback = "Say voice unavailable or rendering failed; using eSpeak NG."
                if self.last_backend == "eSpeak NG":
                    if voice == "fr-ca":
                        self.last_fallback = "Canadian French voice unavailable; using French pronunciation."
                    if not executable:
                        raise RuntimeError("Say could not render this voice. " + INSTALL_MESSAGE)
                    try:
                        result = subprocess.run(
                            [executable, "-v", espeak_voice, "-s", "155", "-w", str(output), "--stdin"],
                            input=text.encode("utf-8"), capture_output=True, timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        raise RuntimeError(f"eSpeak NG could not render the announcement: {exc}") from exc
                    if result.returncode:
                        raise RuntimeError(f"eSpeak NG could not use dialect {voice}: "
                                           + result.stderr.decode("utf-8", errors="replace")[:300])
                try:
                    if output.stat().st_size > 4_000_000:
                        raise ValueError("Announcement audio exceeds the size limit")
                    with wave.open(str(output), "rb") as audio:
                        if audio.getnframes() < 1 or audio.getnchannels() != 1:
                            raise ValueError("Invalid announcement audio")
                    clip = output.read_bytes()
                except (OSError, EOFError, wave.Error, ValueError) as exc:
                    raise RuntimeError(f"eSpeak NG produced invalid audio: {exc}") from exc
            self._cache[key] = (clip, self.last_backend, self.last_fallback)
            if len(self._cache) > 32:
                self._cache.popitem(last=False)
            return clip
