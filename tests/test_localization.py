"""Verify the display and speech settings across independent viewers.

The tests use isolated configuration and a stand-in for the speech renderer.
"""

import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from gaiascapes_host.announcements import AnnouncementRenderer
from gaiascapes_host.app import create_app
from gaiascapes_host.localization import CATALOG_LOCALES, compass_direction_name, resolve_display_locale


@pytest.mark.parametrize(("degrees", "name"), [
    (0, "north"), (11.249, "north"), (11.25, "north-northeast"),
    (67.5, "east-northeast"), (290, "west-northwest"), (348.749, "north-northwest"),
    (348.75, "north"), (360, "north"), (-70, "west-northwest"),
])
def test_compass_bearing_uses_nearest_sector(degrees, name):
    assert compass_direction_name(degrees) == name


def test_bundled_locales_and_regional_fallbacks(tmp_path):
    """Render every language with per-viewer negotiation and Arabic direction."""
    with TestClient(create_app(tmp_path, auto_capture=False)) as client:
        for language, tag in CATALOG_LOCALES.items():
            response = client.get("/", headers={"Accept-Language": tag})
            html = response.text
            assert response.headers["Content-Language"] == (tag if language != "en" else "en")
            assert response.headers["Vary"] == "Accept-Language"
            assert ('dir="rtl"' in html) == (language == "ar")
            assert 'id="languageMode"' in html
            assert 'value="system" selected' in html
            if language != "en":
                locale = resolve_display_locale("system", tag)
                assert f'<h3>{locale.translate("Language")}</h3>' in html
                assert locale.translate("Language") != "Language"

        canada = client.get("/", headers={"Accept-Language": "ja;q=0.3, fr-FR;q=0.9"})
        assert canada.headers["Content-Language"] == "fr-CA"
        data = re.search(r'<script id="localeData" type="application/json">(.*?)</script>', canada.text)
        assert json.loads(data[1])["region"] == "fr-FR"

        for preference in ("ko-KR, ja;q=0.8", "zh-TW", "zh-Hant-HK", "es;q=0"):
            response = client.get("/", headers={"Accept-Language": preference})
            assert response.headers["Content-Language"] == "en"

        assert client.put("/api/settings/display", json={"language_mode": "english"}).status_code == 200
        english = client.get("/", headers={"Accept-Language": "fr-CA"})
        assert english.headers["Content-Language"] == "en"
        assert 'value="english" lang="en" selected' in english.text


def test_map_place_overlays_and_catalog_placeholders():
    """Keep locale assets in sync with the base map and interpolation tokens."""
    package = Path(__file__).parents[1] / "src/gaiascapes_host"
    assets = package / "static" / "map-magnifier"
    places = json.loads((assets / "places.json").read_text(encoding="utf-8"))
    place_names = {name for name, _, _ in places}
    paris = next(i for i, (name, lat, _) in enumerate(places) if name == "Paris" and lat > 48)
    placeholder = re.compile(r"\{\w+\}")
    for language in CATALOG_LOCALES.keys() - {"en"}:
        names = json.loads((assets / "place-labels" / f"{language}.json").read_text(encoding="utf-8"))
        assert names
        if language in {"jv", "su"}:
            assert names.keys() <= place_names
        else:
            assert all(0 <= int(i) < len(places) for i in names)
        if language == "ja":
            assert names[str(paris)] == "パリ"
        if language == "id":
            singapore = next(i for i, (name, _, _) in enumerate(places) if name == "Singapore")
            assert names[str(singapore)] == "Singapura"
        if language == "jv":
            assert names["Yogyakarta"] == "Ngayogyakarta"
        if language == "su":
            assert names["Medan"] == "Médan"
        catalog = json.loads((package / "locales" / f"{language}.json").read_text(encoding="utf-8"))
        for source, translation in catalog.items():
            assert sorted(placeholder.findall(source)) == sorted(placeholder.findall(translation))


def test_follow_interface_announcement_with_original_name_fallback(tmp_path, monkeypatch):
    """Pair the localized wording and voice while retaining catalog fallback."""
    app = create_app(tmp_path, auto_capture=False)
    app.state.config.announcements_enabled = True
    app.state.service._emitted_cues.append({"sequence": 1, "event": {
        "kind": "whale_song", "traits": {"common_name": "Humpback whale", "place": "A local recording site"},
    }})
    calls = []

    def render(self, text, voice, variant, synthesizer):
        calls.append((text, voice))
        return b"audio"

    monkeypatch.setattr(AnnouncementRenderer, "render", render)
    with TestClient(app) as client:
        response = client.get("/api/announcements/1", headers={"Accept-Language": "fr-CA"})
        assert response.status_code == 200
        assert response.headers["X-Announcement-Original-Names"] == "true"
        assert calls[-1] == ("Baleine à bosse. A local recording site", "fr-ca")
        assert 'id="announcementCaption"' not in client.get("/").text

        client.put("/api/settings/display", json={"language_mode": "english"})
        assert client.get("/api/announcements/1", headers={"Accept-Language": "fr-CA"}).status_code == 200
        assert calls[-1] == ("Humpback whale. A local recording site", "en-us")


@pytest.mark.parametrize(("language", "species", "fallback"), [
    ("id", "Harimau", None), ("jv", "Macan", "id"), ("su", "Lodaya", "id"),
])
def test_indonesian_and_regional_announcements(tmp_path, monkeypatch, language, species, fallback):
    """Use the regional species name and report an Indonesian voice fallback."""
    app = create_app(tmp_path, auto_capture=False)
    app.state.config.announcements_enabled = True
    app.state.service._emitted_cues.append({"sequence": 1, "event": {
        "kind": "feline_calls", "traits": {"common_name": "Tiger"},
    }})

    def render(self, text, voice, variant, synthesizer):
        assert (text, voice) == (species, "id")
        return b"audio"

    monkeypatch.setattr(AnnouncementRenderer, "render", render)
    with TestClient(app) as client:
        response = client.get("/api/announcements/1", headers={"Accept-Language": f"{language}-ID"})
        assert response.status_code == 200
        assert response.headers.get("X-Announcement-Voice-Fallback") == fallback
