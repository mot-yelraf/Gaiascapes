"""Resolve the viewing locale and load bundled interface messages.

Language negotiation happens at the HTTP boundary so each viewer can use
their own language on the same Gaiascapes installation.
"""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re


CATALOG_LOCALES = {
    "en": "en-US", "ar": "ar", "de": "de-DE", "es": "es-419", "fr": "fr-CA",
    "hi": "hi-IN", "it": "it-IT", "ja": "ja-JP", "nl": "nl-NL", "pl": "pl-PL",
    "pt": "pt-BR", "uk": "uk-UA", "zh": "zh-Hans-CN",
    "id": "id-ID", "jv": "jv-ID", "su": "su-ID",
}
_PREFERENCE = re.compile(
    r"([a-z]{2,8}(?:-[a-z0-9]{1,8})*)(?:\s*;\s*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?))?",
    re.IGNORECASE | re.ASCII,
)
_PLACEHOLDER = re.compile(r"\{([a-zA-Z0-9_]+)\}")
_CATALOG_DIRECTORY = Path(__file__).resolve().parent / "locales"
_COMPASS_POINTS = {
    "N": "north", "NNE": "north-northeast", "NE": "northeast", "ENE": "east-northeast",
    "E": "east", "ESE": "east-southeast", "SE": "southeast", "SSE": "south-southeast",
    "S": "south", "SSW": "south-southwest", "SW": "southwest", "WSW": "west-southwest",
    "W": "west", "WNW": "west-northwest", "NW": "northwest", "NNW": "north-northwest",
}
_COMPASS_NAMES = tuple(_COMPASS_POINTS.values())


def compass_direction_name(degrees: float) -> str:
    """Return the English name of the nearest 16-point compass bearing."""
    sector_width = 360 / len(_COMPASS_NAMES)
    sector = int((degrees % 360) / sector_width + 0.5)
    return _COMPASS_NAMES[sector % len(_COMPASS_NAMES)]


@lru_cache(maxsize=len(CATALOG_LOCALES))
def _messages(language: str) -> dict[str, str]:
    if language == "en":
        return {}
    return json.loads((_CATALOG_DIRECTORY / f"{language}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=len(CATALOG_LOCALES))
def recording_names(language: str) -> dict[str, dict[str, str]]:
    """Load known species and place names for the current display language."""
    if language == "en":
        return {}
    path = _CATALOG_DIRECTORY / "recordings" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class DisplayLocale:
    """A viewer's interface language and regional formatting preference."""

    language: str = "en"
    region: str = "en-US"

    @property
    def tag(self) -> str:
        """Return the language tag of the bundled interface wording."""
        return CATALOG_LOCALES[self.language] if self.language != "en" else "en"

    @property
    def direction(self) -> str:
        """Return the reading direction for the interface."""
        return "rtl" if self.language == "ar" else "ltr"

    @property
    def messages(self) -> dict[str, str]:
        """Return the messages shared by the template and browser scripts."""
        return _messages(self.language)

    @property
    def client_data(self) -> dict:
        """Supply browser translations, curated places, and compass points."""
        return {"language": self.language, "region": self.region, "messages": self.messages,
                "places": recording_names(self.language).get("places", {}),
                "compassPoints": list(_COMPASS_POINTS)}

    def translate(self, message: str, **values: object) -> str:
        """Translate an English message, optionally substituting named values."""
        translated = self.messages.get(message, message)
        return _PLACEHOLDER.sub(lambda match: str(values.get(match[1], match[0])), translated) if values else translated


def resolve_display_locale(mode: str, accept_language: str) -> DisplayLocale:
    """Honor the viewer's highest-priority preference or use English."""
    if mode != "system":
        return DisplayLocale()
    preferences = []
    for item in accept_language.split(","):
        match = _PREFERENCE.fullmatch(item.strip())
        if match and (quality := float(match[2] or 1)) > 0:
            preferences.append((quality, match[1]))
    if not preferences:
        return DisplayLocale()
    _, tag = max(preferences, key=lambda preference: preference[0])
    language, *subtags = tag.lower().split("-")
    if language not in CATALOG_LOCALES:
        return DisplayLocale("en", tag if subtags else "en-US")
    if language == "zh" and ("hant" in subtags or (
        "hans" not in subtags and any(region in subtags for region in ("tw", "hk", "mo"))
    )):
        return DisplayLocale("en", tag)
    return DisplayLocale(language, tag if subtags else CATALOG_LOCALES[language])
