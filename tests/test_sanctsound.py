"""Checks for verified SanctSound selection and bounded media caching.

All downloads use in-memory WAV fixtures; these tests never contact NOAA or
use installed runtime state.
"""

import base64
import hashlib
import io
import struct
import wave

import pytest

from gaiascapes_host import sanctsound
from gaiascapes_host.config import AppConfig


@pytest.fixture
def archive(monkeypatch):
    payload = wav_payload(11 * 8000)
    clips = tuple(dict(clip, size=len(payload), md5=base64.b64encode(
        hashlib.md5(payload, usedforsecurity=False).digest()).decode()) for clip in sanctsound.CATALOG)
    monkeypatch.setattr(sanctsound, "CATALOG", clips)
    return payload


def wav_payload(frames):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 8000, frames, "NONE", "not compressed"))
        wav.writeframes(b"\0\0" * frames)
    return data.getvalue()


@pytest.mark.parametrize("kind", sanctsound.MARINE_KINDS)
def test_selected_site_rotation_cache_and_attribution(tmp_path, archive, kind):
    requests = []
    def opener(request, timeout):
        requests.append(request.full_url)
        assert request.full_url.startswith(sanctsound.ARCHIVE_URL)
        return io.BytesIO(archive)
    site = sanctsound.default_regions(kind)[0]
    client = sanctsound.SanctSoundClient(tmp_path, kind, [site], opener)
    first = client.event_at(0)
    second = client.event_at(0)
    assert len(requests) == 1
    assert first.provider == "noaa_sanctsound"
    assert first.kind == kind
    assert first.traits["region_id"] == site
    assert first.traits["location_kind"] == "hydrophone"
    assert first.traits["citation"] and first.traits["creator"]
    assert first.traits["source_url"].endswith("-metadata.json")
    assert first.event_id != second.event_id
    assert (client.media_dir / requests[0].rsplit("/", 1)[-1]).read_bytes() == archive
    for index in range(5):
        assert client.event_at(index).traits["region_id"] == site


def test_rotation_visits_sites_before_alternate_clips(tmp_path, archive):
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", ["ci02", "hi01"],
                                       lambda *_args, **_kwargs: io.BytesIO(archive))
    events = [client.event_at(index) for index in range(4)]
    assert [event.traits["region_id"] for event in events] == ["ci02", "hi01", "ci02", "hi01"]
    assert events[0].traits["recording_id"] != events[2].traits["recording_id"]
    assert events[1].traits["recording_id"] == events[3].traits["recording_id"]


@pytest.mark.parametrize("payload", [b"", b"<html>Unavailable</html>", b"RIFF0000WAVEbad", b"x" * 1000])
def test_bad_downloads_are_not_published(tmp_path, archive, payload):
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", opener=lambda *_a, **_kw: io.BytesIO(payload))
    with pytest.raises(RuntimeError, match="invalid WAV"):
        client.event_at(0)
    assert list(client.media_dir.iterdir()) == []


def test_corrupt_cache_is_replaced(tmp_path, archive):
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", opener=lambda *_a, **_kw: io.BytesIO(archive))
    event = client.event_at(0)
    path = client.media_dir / event.traits["media_url"].rsplit("/", 1)[-1]
    path.write_bytes(b"broken")
    client.event_at(0)
    assert path.read_bytes() == archive


@pytest.mark.parametrize("kind", sanctsound.MARINE_KINDS)
@pytest.mark.parametrize("selection", [[], ["bogus"], ["hi01", "hi01"], "hi01", [None], {}])
def test_invalid_regions_are_rejected(kind, selection):
    config = AppConfig(**{f"{kind}_regions": selection})
    with pytest.raises(ValueError, match="regions"):
        config.validate()


def test_catalog_contains_verified_target_recordings_and_sites():
    for kind in sanctsound.MARINE_KINDS:
        assert len(sanctsound.available_locations(kind)) == 19
        assert len(set(sanctsound.default_regions(kind))) == 19
    for clip in sanctsound.CATALOG:
        name = clip["object"].rsplit("/", 1)[-1]
        assert "Speed" not in name
        assert clip["title"] and clip["creator"] and clip["citation"]
        if clip.get("provider"):
            assert clip["source_url"].startswith("https://")
            assert clip["license_url"].startswith("https://creativecommons.org/")
        assert -90 <= clip["latitude"] <= 90 and -180 <= clip["longitude"] <= 180
        assert 0 < clip["size"] < sanctsound.MAX_AUDIO_BYTES
        if clip["kind"] == "whale_song":
            assert clip["duration_seconds"] >= sanctsound.MIN_WHALE_RECORDING_SECONDS
        if clip["kind"] == "dolphin_calls":
            assert clip["duration_seconds"] >= sanctsound.MIN_DOLPHIN_RECORDING_SECONDS


@pytest.mark.parametrize(("kind", "frames", "valid"), [
    ("whale_song", 11 * 8000 - 1, False),
    ("whale_song", 11 * 8000, True),
    ("dolphin_calls", 5 * 8000 - 1, False),
    ("dolphin_calls", 5 * 8000, True),
])
def test_minimum_marine_duration_uses_decoded_frames(tmp_path, kind, frames, valid):
    payload = wav_payload(frames)
    path = tmp_path / "clip.wav"
    path.write_bytes(payload)
    clip = {
        "kind": kind,
        "size": len(payload),
        "md5": base64.b64encode(hashlib.md5(payload, usedforsecurity=False).digest()).decode(),
    }
    assert sanctsound.SanctSoundClient._valid_audio(path, clip) is valid


@pytest.mark.parametrize("kind", sanctsound.MARINE_KINDS)
def test_complete_marine_cycles_advance_each_sites_recordings(tmp_path, monkeypatch, kind):
    from pathlib import Path

    client = sanctsound.SanctSoundClient(tmp_path, kind)
    monkeypatch.setattr(client, "_download", lambda clip: tmp_path / Path(clip["object"]).name)
    sites = sanctsound.default_regions(kind)
    for cycle in range(3):
        for index, site in enumerate(sites):
            choices = [clip for clip in sanctsound.CATALOG if clip["kind"] == kind and clip["site"] == site]
            expected = choices[cycle % len(choices)]
            event = client.event_at(cycle * len(sites) + index)
            assert event.traits["region_id"] == site
            assert event.traits["recording_id"] == Path(expected["object"]).stem
            assert event.traits["title"] == expected["title"]
            assert event.provider == expected.get("provider", "noaa_sanctsound")


def test_bundled_recordings_keep_source_attribution_and_copy_to_runtime_data(tmp_path):
    from pathlib import Path

    clips = [clip for clip in sanctsound.CATALOG if clip["kind"] == "dolphin_calls"]
    bundled = [clip for clip in clips if clip.get("bundled_file")]
    sites = list(dict.fromkeys(clip["site"] for clip in bundled))
    assert set(sites) == {"adriatic", "ci04", "oc02", "pm01", "pm05", "xiamen"}
    client = sanctsound.SanctSoundClient(tmp_path, "dolphin_calls", sites,
                                        lambda *_a, **_kw: pytest.fail("Bundled dolphin excerpts must work offline"))
    for clip in bundled:
        site = clip["site"]
        visits = [entry for entry in clips if entry["site"] == site]
        event = client.event_at(sites.index(site) + visits.index(clip) * len(sites))
        path = client.media_dir / clip["bundled_file"]
        with wave.open(str(path)) as audio:
            assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 48000)
            assert audio.getnframes() / audio.getframerate() == clip["duration_seconds"] >= 5
        assert event.traits["recording_id"] == Path(clip["bundled_file"]).stem
        assert event.provider == clip.get("provider", "noaa_sanctsound")
        assert event.traits["license"] == ("CC BY 4.0" if clip.get("provider") else "CC0 1.0")
        assert "original speed and pitch" in event.traits["processing"]
        assert clip["source_audio_url"].startswith("https://")
        assert clip["source_audio_md5"]


def test_bundled_whale_excerpts_copy_offline_with_source_metadata(tmp_path):
    clips = [clip for clip in sanctsound.CATALOG
             if clip["kind"] == "whale_song" and clip.get("bundled_file", "").endswith("_excerpt.wav")]
    assert len(clips) == 12
    sites = list(dict.fromkeys(clip["site"] for clip in clips))
    assert set(sites) == {"ci05", "gr01", "hi04", "mb01", "oc01", "oc03", "pm05", "sb01", "sb02", "sb03"}
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", sites,
                                       lambda *_args, **_kwargs: pytest.fail("Bundled clips must be offline"))
    for clip in clips:
        site = clip["site"]
        visits = [entry for entry in sanctsound.CATALOG if entry["kind"] == "whale_song" and entry["site"] == site]
        index = sites.index(site) + visits.index(clip) * len(sites)
        event = client.event_at(index)
        assert event.traits["recording_id"] == clip["bundled_file"].removesuffix(".wav")
        assert event.traits["source_url"] == sanctsound.ARCHIVE_URL + clip["metadata"]
        assert event.traits["license"] == "CC0 1.0"
        assert "original speed" in event.traits["processing"]
        with wave.open(str(client.media_dir / clip["bundled_file"]), "rb") as audio:
            assert (audio.getnchannels(), audio.getsampwidth()) == (1, 2)
            assert audio.getframerate() in {24000, 48000}
            assert audio.getnframes() / audio.getframerate() == clip["duration_seconds"] >= 11


def test_sb02_rotates_to_an_audible_bundled_recording(tmp_path):
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", ["sb02"],
                                       lambda *_args, **_kwargs: pytest.fail("SB02 must work offline"))
    event = client.event_at(0)
    assert "original speed and pitch" in event.traits["processing"]
    assert event.traits["title"] == "Humpback whale calls"
    with wave.open(str(client.media_dir / (event.traits["recording_id"] + ".wav")), "rb") as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 48000)
        assert audio.getnframes() / audio.getframerate() == 34
        samples = struct.iter_unpack("<h", audio.readframes(audio.getnframes()))
        rms = (sum(sample * sample for (sample,) in samples) / audio.getnframes()) ** 0.5
        assert 0.02 < rms / 32768 < 0.05


def test_external_mp3_is_verified_and_cached(tmp_path):
    calls = []
    payload = b"ID3" + b"audio" * 10
    clip = dict(kind="dolphin_calls", duration_seconds=5, object="external.mp3", size=len(payload), md5=base64.b64encode(
        hashlib.md5(payload, usedforsecurity=False).digest()).decode(), download_url="https://example.org/dolphin.mp3")

    def opener(request, timeout):
        calls.append(request.full_url)
        return io.BytesIO(payload)

    client = sanctsound.SanctSoundClient(tmp_path, "dolphin_calls", opener=opener)
    path = client._download(clip)
    assert path.read_bytes() == payload
    assert not client._valid_audio(path, dict(clip, duration_seconds=4.99))
    assert not client._valid_audio(path, dict(clip, duration_seconds=None))
    client._download(clip)
    assert calls == [clip["download_url"]]


def test_interrupted_download_cleans_temporary_file(tmp_path, archive):
    class Interrupted(io.BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError("Connection lost")
            return super().read(12)
    client = sanctsound.SanctSoundClient(tmp_path, "whale_song", opener=lambda *_a, **_kw: Interrupted(archive))
    with pytest.raises(OSError, match="Connection lost"):
        client.event_at(0)
    assert list(client.media_dir.iterdir()) == []
