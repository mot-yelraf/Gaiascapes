"""Tests for provider-independent public-IP location resolution.

The tests use local response doubles so location behavior remains deterministic
and never contacts an external geolocation service.
"""

import json
from urllib.error import HTTPError


from gaiascapes_host.geoip import GeoIpLocationResolver


PRIMARY = "http://ip-api.com/json/?fields=status,city,regionName,country,lat,lon,timezone"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_geoip_uses_https_fallback_and_caches_success():
    calls = []
    responses = [
        {"status": "fail", "lat": 0, "lon": 0},
        {"latitude": "outside", "longitude": 0},
        {
            "success": True,
            "lat": 39.7392,
            "lon": -104.9903,
            "city": "Denver",
            "region": "Colorado",
            "country": "United States",
            "timezone": {"id": "America/Denver"},
        },
    ]

    def opener(request, *, timeout):
        calls.append((request.full_url, timeout))
        return FakeResponse(responses.pop(0))

    resolver = GeoIpLocationResolver(timeout_seconds=1.25, opener=opener)
    first = resolver.resolve()
    second = resolver.resolve()

    assert first == second == {
        "name": "Denver, Colorado, United States",
        "latitude": 39.7392,
        "longitude": -104.9903,
        "timezone": "America/Denver",
        "provider": "ipwho.is",
    }
    assert calls == [
        (PRIMARY, 1.25),
        ("https://ipapi.co/json/", 1.25),
        ("https://ipwho.is/", 1.25),
    ]


def test_geoip_rejects_failed_and_out_of_range_responses():
    responses = [
        {"success": False, "latitude": 40, "longitude": -105},
        {"lat": 95, "lon": -105},
        {},
    ]

    def opener(_request, *, timeout):
        assert timeout == 2.5
        return FakeResponse(responses.pop(0))

    assert GeoIpLocationResolver(opener=opener).resolve() is None


def test_geoip_uses_primary_silver_city_result():
    def opener(request, *, timeout):
        assert request.full_url == PRIMARY
        return FakeResponse({
            "status": "success", "city": "Silver City", "regionName": "New Mexico", "region": "NM",
            "country": "United States", "lat": 32.79, "lon": -108.2749, "timezone": "America/Denver",
        })

    assert GeoIpLocationResolver(opener=opener).resolve() == {
        "name": "Silver City, New Mexico, United States", "latitude": 32.79,
        "longitude": -108.2749, "timezone": "America/Denver", "provider": "ip-api.com",
    }


def test_geoip_respects_primary_provider_backoff():
    calls = []

    def opener(request, *, timeout):
        calls.append(request.full_url)
        if request.full_url == PRIMARY:
            raise HTTPError(PRIMARY, 429, "rate limited", {"X-Ttl": "45"}, None)
        return FakeResponse({})

    resolver = GeoIpLocationResolver(opener=opener)
    assert resolver.resolve() is None
    assert resolver.resolve() is None
    assert calls == [PRIMARY, "https://ipapi.co/json/", "https://ipwho.is/",
                     "https://ipapi.co/json/", "https://ipwho.is/"]
