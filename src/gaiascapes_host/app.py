"""FastAPI application and local web control surface.

The application factory binds validated installation settings to the service
layer and exposes the map, status, capture, playback, and settings APIs.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import subprocess
import time

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.datastructures import UploadFile

from gaiascapes import __version__

from .config import (
    AppConfig,
    BACKGROUND_INSTRUMENT_OPTIONS,
    DISPLAY_CHOICES,
    EVENT_KIND_BY_VOICE,
    EVENT_VOICE_OPTIONS,
    FIXED_RECORDING_KINDS,
    NEARBY_BIRDSONG_PROVIDERS,
    default_forecast_locations,
    default_birdsong_locations,
    default_frog_locations,
    event_kind_for_voice,
    event_mappings_for_slots,
    locations_with_system_location,
    resolve_data_dir,
)
from .announcements import (
    ANNOUNCEMENT_VARIANTS, ANNOUNCEMENT_VOICES, FORECAST_KINDS, INTERFACE_VOICE, AnnouncementRenderer,
    announcement_install_message, espeak_executable, forecast_announcement, interface_voice, localized_recording_announcement,
    native_announcement_backend, recording_announcement,
)
from .localization import resolve_display_locale
from .macos_say import available_native_dialects
from .audio_stream import AUDIO_TIMEOUT, RendererAudioRelay
from .mammals import MAMMAL_KINDS, MAMMAL_LABELS
from .sanctsound import MARINE_KINDS, available_locations
from .commons_birdsong import BIRDSONG_LOCATIONS, COMMONS_CATALOG
from .geoip import GeoIpLocationResolver
from .open_meteo import STORM_LOCATIONS, SURF_LOCATIONS
from .service import GaiascapesService
from .weather import GFS_MAPS, fetch_gfs_map, fetch_gfs_wind
from .xeno_canto import cached_recording_count
from .user_recordings import ANIMAL_KINDS, ASSET_TYPES, MAX_AUDIO_BYTES, MAX_CATALOG_BYTES, MAX_PICTURE_BYTES


PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES = Environment(
    loader=FileSystemLoader(PACKAGE_DIR / "templates"),
    autoescape=select_autoescape(("html", "xml")),
)


def create_app(
    data_dir=None,
    auto_capture=True,
    usgs_client=None,
    marine_client=None,
    storm_client=None,
    glm_client=None,
    mtg_li_client=None,
    birdsong_client=None,
    geoip_resolver=None,
    frog_calls_client=None,
    whale_song_client=None,
    dolphin_calls_client=None,
) -> FastAPI:
    """Create an application, optionally disabling automatic provider lookups."""
    runtime_data = Path(data_dir) if data_dir is not None else resolve_data_dir()
    runtime_data.mkdir(parents=True, exist_ok=True)
    for kind in ("birdsong", "frog_calls", *MARINE_KINDS, *FIXED_RECORDING_KINDS):
        (runtime_data / "media" / kind).mkdir(parents=True, exist_ok=True)
    config_path = runtime_data / "config.json"
    config = AppConfig.load(config_path)
    if not config_path.exists():
        config.save(config_path)
    service = GaiascapesService(
        config,
        runtime_data,
        usgs_client=usgs_client,
        marine_client=marine_client,
        storm_client=storm_client,
        glm_client=glm_client,
        mtg_li_client=mtg_li_client,
        birdsong_client=birdsong_client,
        frog_calls_client=frog_calls_client,
        whale_song_client=whale_song_client,
        dolphin_calls_client=dolphin_calls_client,
        prefetch_recordings=auto_capture,
    )
    announcements = AnnouncementRenderer(runtime_data)
    announcement_lock = asyncio.Lock()
    recording_addition_lock = asyncio.Lock()
    audio_relay = RendererAudioRelay(config)
    system_location = geoip_resolver or GeoIpLocationResolver()
    resolved_geoip = None
    initialized_location = None
    location_lock = asyncio.Lock()

    def local_sound_defaults():
        """Localize editable bird and weather defaults."""
        location = config.manual_system_location() or (resolved_geoip if config.system_location_enabled else None)
        return {
            kind: locations_with_system_location(catalog, location)
            for kind, catalog in (
                ("birdsong", default_birdsong_locations()),
                ("storm_outlook", default_forecast_locations(STORM_LOCATIONS)),
            )
        }

    async def initialize_sound_locations():
        """Apply the current host location to sampling centers before polling."""
        nonlocal resolved_geoip, initialized_location
        async with location_lock:
            if config.manual_system_location() is None and config.system_location_enabled and resolved_geoip is None:
                resolved_geoip = await asyncio.to_thread(system_location.resolve)
            location = config.manual_system_location() or (resolved_geoip if config.system_location_enabled else None)
            if location is not None and location != initialized_location:
                changes = {}
                for name in ("birdsong_locations", "storm_outlook_locations"):
                    catalog = locations_with_system_location(getattr(config, name), location)
                    if catalog != getattr(config, name):
                        changes[name] = catalog
                if changes:
                    await service.update_settings(changes, config_path)
            initialized_location = location
            return location

    @asynccontextmanager
    async def lifespan(app):
        """Start and stop background service tasks with the web application."""
        try:
            if auto_capture:
                await initialize_sound_locations()
                await service.start_polling()
            if config.live_mode == "continuous":
                await service.start_continuous()
            yield
        finally:
            await audio_relay.close()
            await service.stop()

    app = FastAPI(title="Gaiascapes", version=_version(), lifespan=lifespan)
    app.state.config = config
    app.state.config_path = config_path
    app.state.service = service
    app.state.audio_relay = audio_relay
    app.state.system_location = system_location
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    app.mount(
        "/birdsong-media",
        StaticFiles(directory=runtime_data / "media" / "birdsong"),
        name="birdsong-media",
    )

    app.mount(
        "/frog-calls-media",
        StaticFiles(directory=runtime_data / "media" / "frog_calls"),
        name="frog-calls-media",
    )

    for kind in (*MARINE_KINDS, *FIXED_RECORDING_KINDS):
        name = f'{kind.replace("_", "-")}-media'
        app.mount(f"/{name}", StaticFiles(directory=runtime_data / "media" / kind), name=name)

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        """Render the map with the installation's current settings."""
        template = TEMPLATES.get_template("index.html")
        locale = resolve_display_locale(config.language_mode, request.headers.get("accept-language", ""))
        html = template.render(
            locale=locale,
            tr=locale.translate,
            request=request,
            version=_version(),
            display_settings={name: getattr(config, name) for name in DISPLAY_CHOICES},
            local_playback=request.client is not None and request.client.host in {"127.0.0.1", "::1"},
            default_hours=config.replay_hours,
            map_projection=config.map_projection,
            map_center_longitude=config.map_center_longitude,
            sound_location_order=config.sound_location_order,
            system_location_enabled=config.system_location_enabled,
            system_location_override=config.system_location_override,
            enabled_sources=set(config.enabled_sources),
            units=config.units,
            announcements_enabled=config.announcements_enabled,
            announcement_synthesizer=config.announcement_synthesizer,
            announcement_voice=config.announcement_voice,
            announcement_variant=config.announcement_variant,
            announcement_variants=ANNOUNCEMENT_VARIANTS,
            announcement_volume=config.announcement_volume,
            announcement_voices={INTERFACE_VOICE: "Use system setting", **ANNOUNCEMENT_VOICES},
            instrument_slots=config.instrument_slots(),
            event_kind_by_voice=EVENT_KIND_BY_VOICE,
            instrument_volumes=config.volume_slots(),
            lightning_sample_rate=config.lightning_sample_rate,
            whale_song_enabled=config.whale_song_enabled,
            dolphin_calls_enabled=config.dolphin_calls_enabled,
            waterfall_enabled=config.waterfall_enabled,
            mammal_labels=MAMMAL_LABELS,
            mammal_enabled={kind: getattr(config, f"{kind}_enabled") for kind in MAMMAL_KINDS},
            frog_calls_enabled=config.frog_calls_enabled,
            birdsong_enabled=config.birdsong_enabled,
            birdsong_provider=config.birdsong_provider,
            xeno_canto_credentials_configured=bool(config.xeno_canto_api_key),
            eumetsat_credentials_configured=bool(
                config.eumetsat_consumer_key and config.eumetsat_consumer_secret
            ),
            event_voice_options=EVENT_VOICE_OPTIONS,
            background_options=BACKGROUND_INSTRUMENT_OPTIONS,
            forecast_location_catalogs={
                "birdsong": config.birdsong_locations,
                "commons_birdsong": default_forecast_locations(location[:4] for location in BIRDSONG_LOCATIONS),
                "birdsong_nearby": config.birdsong_nearby_location,
                "birdsong_nearby_host": config.nearby_birdsong_host(),
                "ocean_swell": config.ocean_swell_locations,
                "storm_outlook": config.storm_outlook_locations,
            },
            default_forecast_location_catalogs={
                **local_sound_defaults(),
                "ocean_swell": default_forecast_locations(SURF_LOCATIONS),
            },
        )
        return HTMLResponse(html, headers={"Content-Language": locale.tag, "Vary": "Accept-Language"})

    @app.get("/healthz")
    async def healthz():
        """Report process health and the running application version."""
        return {"status": "ok", "version": _version()}

    @app.get("/api/settings/macos-say-dialects")
    def macos_say_dialects(request: Request, response: Response):
        """Report installed Apple voice matches for the viewing locale and each variant."""
        try:
            matches = available_native_dialects(tuple(ANNOUNCEMENT_VARIANTS))
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(status_code=503, detail="Could not check installed macOS say voices.") from exc
        locale = resolve_display_locale(config.language_mode, request.headers.get("accept-language", ""))
        viewing_voice = interface_voice(locale.language, locale.region)
        for dialects in matches.values():
            if viewing_voice in dialects:
                dialects.append(INTERFACE_VOICE)
        response.headers["Cache-Control"] = "no-store"
        return matches

    @app.get("/api/settings/recording-counts")
    def recording_counts():
        """Report catalog counts and known Xeno-canto matches for Sound Sources."""
        return {
            "commons_birdsong": sum(len(location["recordings"]) for location in COMMONS_CATALOG),
            "xeno_canto_birdsong": cached_recording_count(runtime_data, "birds", config.birdsong_locations),
            "frog_calls": cached_recording_count(runtime_data, "frogs", config.frog_calls_locations),
            **{kind: sum(location["recording_count"] for location in available_locations(kind)
                         if location["id"] in getattr(config, f"{kind}_regions")) for kind in MARINE_KINDS},
            **{kind: len(getattr(service, kind).recordings) for kind in FIXED_RECORDING_KINDS},
            "user_recordings": {kind: len(service.user_recordings.for_kind(kind)) for kind in ANIMAL_KINDS},
        }

    @app.get("/api/settings/birdsong-nearby")
    async def nearby_birdsong_catalog(response: Response):
        """Build and count the selected Nearby catalog without downloading audio."""
        response.headers["Cache-Control"] = "no-store"
        if config.birdsong_provider not in NEARBY_BIRDSONG_PROVIDERS or not config.birdsong_enabled:
            return {"counts": None}
        if config.birdsong_nearby_location is None and config.nearby_birdsong_host() is None:
            await initialize_sound_locations()
        try:
            counts = await service.nearby_birdsong_counts()
        except (RuntimeError, OSError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"counts": counts}

    @app.post("/api/recordings/catalog/{kind}/import")
    async def import_recording_catalog(kind: str, request: Request):
        """Append a manifest's verified public audio and pictures to one tile."""
        _validate_recording_request(kind, request)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_CATALOG_BYTES:
                raise HTTPException(status_code=413, detail="Catalog JSON exceeds 1 MiB")
            body.extend(chunk)
        try:
            document = json.loads(body)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Choose a valid JSON catalog") from exc
        async with recording_addition_lock:
            try:
                return await asyncio.to_thread(service.user_recordings.import_catalog, kind, document)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except OSError as exc:
                raise HTTPException(status_code=503, detail="Could not save the catalog and its media") from exc

    @app.post("/api/recordings/catalog/{kind}/local")
    async def add_local_recording(kind: str, request: Request):
        """Append one local sound and picture supplied by the browser."""
        _validate_recording_request(kind, request)
        if not request.headers.get("content-type", "").startswith("multipart/form-data;"):
            raise HTTPException(status_code=415, detail="Choose a sound and picture in the local recording form")
        request_length = request.headers.get("content-length", "")
        if not request_length.isascii() or not request_length.isdecimal() or len(request_length) > 10:
            raise HTTPException(status_code=411, detail="The upload must have a known size")
        if int(request_length) > MAX_AUDIO_BYTES + MAX_PICTURE_BYTES + 65536:
            raise HTTPException(status_code=413, detail="Choose audio up to 64 MiB and a picture up to 10 MiB")
        async with request.form(max_files=2, max_fields=24, max_part_size=4096) as form:
            sound, picture = form.get("sound"), form.get("picture")
            if not isinstance(sound, UploadFile) or not isinstance(picture, UploadFile):
                raise HTTPException(status_code=422, detail="A sound file and a picture are required")
            async with recording_addition_lock:
                try:
                    return await asyncio.to_thread(service.user_recordings.add_upload, kind, dict(form), sound, picture)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                except OSError as exc:
                    raise HTTPException(status_code=503, detail="Could not save the recording and picture") from exc

    @app.get("/user-recording-media/{name}")
    def user_recording_media(name: str):
        """Serve only verified audio and picture assets referenced by the user catalog."""
        path = service.user_recordings.asset_path(name)
        if path is None:
            raise HTTPException(status_code=404, detail="Recording media not found")
        return FileResponse(path, media_type=ASSET_TYPES[path.suffix], headers={
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/audio/status")
    async def audio_status():
        """Describe host audio availability without starting the renderer tap."""
        return audio_relay.status()

    @app.get("/api/audio/stream")
    async def audio_stream():
        """Stream framed stereo PCM to this listener until it disconnects."""
        try:
            queue, first = await audio_relay.subscribe()
        except (RuntimeError, OSError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        async def blocks():
            try:
                yield first
                while True:
                    try:
                        block = await asyncio.wait_for(queue.get(), AUDIO_TIMEOUT)
                    except asyncio.TimeoutError:
                        break
                    if block is None:
                        break
                    yield block
            finally:
                await asyncio.shield(audio_relay.unsubscribe(queue))

        return StreamingResponse(blocks(), media_type="application/octet-stream", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no",
        })

    @app.get("/api/status")
    async def status():
        """Return the current capture, playback, source, and renderer status."""
        return await service.status()

    @app.get("/api/system-location")
    async def system_location_status():
        """Return the cached host location and initialized sound sampling catalogs."""
        location = await initialize_sound_locations()
        if location is None and not config.system_location_enabled:
            return {"location": None}
        return {
            "location": location,
            "sound_locations": {
                kind: getattr(config, f"{kind}_locations")
                for kind in ("birdsong", "frog_calls", "storm_outlook")
            },
            "default_sound_locations": {**local_sound_defaults(), "frog_calls": default_frog_locations()},
        }

    @app.get("/api/events")
    async def events(hours: float | None = None, limit: int = 500):
        """Return recent visible environmental events for the dashboard."""
        return {"events": await service.recent_events(hours=hours, limit=limit)}

    @app.get("/api/weather/lightning")
    def weather_lightning():
        """Return the latest locally captured lightning for the weather map."""
        flashes = service.store.events_of_kinds_since(
            ("lightning_flash",), time.time() - 15 * 60, limit=1500, newest_first=True,
        )
        return {"flashes": [{"latitude": flash.latitude, "longitude": flash.longitude,
                             "timestamp": flash.timestamp} for flash in flashes]}

    @app.get("/api/weather/model/{kind}")
    def weather_model(kind: str):
        """Serve one of the supported geographic GFS weather rasters."""
        if kind not in GFS_MAPS:
            raise HTTPException(status_code=404, detail="Unknown weather map")
        try:
            image, timestamp = fetch_gfs_map(kind)
        except OSError as exc:
            raise HTTPException(status_code=503, detail="GFS weather map unavailable") from exc
        return Response(image, media_type="image/png", headers={
            "X-Weather-Time": str(timestamp), "Cache-Control": "private, max-age=300",
        })

    @app.get("/api/weather/wind-vectors")
    def weather_wind_vectors(response: Response):
        """Serve the paired surface wind components for the map animation."""
        try:
            vectors = fetch_gfs_wind()
        except OSError as exc:
            raise HTTPException(status_code=503, detail="GFS wind vectors unavailable") from exc
        response.headers["Cache-Control"] = "private, max-age=300"
        return vectors

    @app.get("/api/cues")
    async def cues(after: int | None = None):
        """Long-poll for renderer cues emitted after an optional sequence."""
        return await service.emitted_cues(after=after)

    @app.get("/api/announcements/{sequence}")
    async def announcement_audio(sequence: int, request: Request,
                                 listener: str | None = Query(None, min_length=1, max_length=80)):
        """Speak a retained background cue in the saved or viewing language."""
        if not config.announcements_enabled:
            raise HTTPException(status_code=409, detail="Background announcements are disabled")
        event = service.background_announcement_event(sequence, listener)
        if event is None:
            raise HTTPException(status_code=404, detail="Background cue is no longer available")
        async with announcement_lock:
            if not config.announcements_enabled:
                raise HTTPException(status_code=409, detail="Background announcements are disabled")
            voice = config.announcement_voice
            original_names = False
            regional_voice_fallback = False
            use_system = voice == INTERFACE_VOICE
            if use_system:
                locale = resolve_display_locale(config.language_mode, request.headers.get("accept-language", ""))
                voice = interface_voice(locale.language, locale.region)
                regional_voice_fallback = locale.language in {"jv", "su"}
            if event["kind"] in FORECAST_KINDS:
                if not use_system:
                    language = "zh" if voice == "cmn" else voice.split("-")[0]
                    locale = resolve_display_locale("system", language)
                text = forecast_announcement(event, locale, config.units)
                if not text:
                    return Response(status_code=204, headers={"Cache-Control": "no-store"})
            elif use_system:
                text, original_names = localized_recording_announcement(event, locale.language)
            else:
                text = recording_announcement(event)
            if not text:
                raise HTTPException(status_code=422, detail="No species name is available for this recording")
            headers = {"Cache-Control": "no-store",
                       "X-Announcement-Original-Names": "true" if original_names else "false"}
            if regional_voice_fallback:
                headers["X-Announcement-Voice-Fallback"] = voice
            try:
                clip = await asyncio.to_thread(
                    announcements.render, text, voice, config.announcement_variant, config.announcement_synthesizer,
                )
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(status_code=503, detail=str(exc), headers=headers) from exc
            headers.update({"X-Announcement-Engine": announcements.last_backend,
                            "X-Announcement-Fallback": announcements.last_fallback})
        return Response(clip, media_type="audio/wav", headers=headers)

    @app.post("/api/announcements/{sequence}/finished", status_code=204)
    async def finish_forecast_announcement(sequence: int, listener: str = Query(min_length=1, max_length=80)):
        """Acknowledge a listener that finished or cancelled forecast speech."""
        service.finish_forecast_announcement(sequence, listener)

    @app.post("/api/recordings/advance")
    async def advance_recording(request: Request):
        """Advance only the current continuous recording's location."""
        body = await _json_body(request)
        try:
            return {"advanced": service.advance_recording(body.get("sequence"), body.get("reason", ""))}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    async def step_recording_image(play: bool, *, previous: bool = False):
        try:
            if play and not previous and config.event_instruments["background"] == "random":
                service.skip_random_background()
                await start_live_playback()
                return {"event": None}
            event = await service.next_recording_image(previous=previous)
            if play:
                await start_live_playback()
            return {"event": event}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError, asyncio.TimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/recordings/next-image")
    async def next_recording_image(play: bool = False):
        """Stage the next recording or advance Random during playback."""
        return await step_recording_image(play)

    @app.post("/api/recordings/previous-image")
    async def previous_recording_image(play: bool = False):
        """Stage the previous recording and optionally start its playback."""
        return await step_recording_image(play, previous=True)

    @app.post("/api/recordings/recent/play")
    async def play_recent_recording(request: Request):
        """Replay an entry in the current background's recent recording history."""
        body = await _json_body(request)
        media_url = body.get("media_url")
        if not isinstance(media_url, str) or not media_url:
            raise HTTPException(status_code=422, detail="A recording media URL is required")
        try:
            event = await service.replay_recent_recording(media_url)
            await start_live_playback()
            return {"event": event}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError, asyncio.TimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/recordings/progress")
    async def recording_progress(request: Request):
        """Keep a recording active only while its player makes progress."""
        body = await _json_body(request)
        try:
            return {"accepted": service.recording_progress(body.get("sequence"), body.get("position"))}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/capture")
    async def capture():
        """Run one capture cycle for the configured non-GLM providers."""
        try:
            return await service.capture_once()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/performance/replay")
    async def replay(request: Request):
        """Start a time-scaled replay from the requested history window."""
        body = await _json_body(request)
        try:
            return await service.replay(
                hours=body.get("hours"),
                performance_seconds=body.get("performance_seconds"),
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/performance/stop")
    async def stop_performance():
        """Stop the active history replay, if any."""
        await service.player.stop()
        return {"stopped": True}

    @app.put("/api/live/mode")
    async def update_live_mode(request: Request):
        """Validate, apply, and persist the selected live mode."""
        body = await _json_body(request)
        try:
            await service.update_settings({"live_mode": body.get("mode", "")}, config_path)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return (await service.status())["live"]

    @app.put("/api/settings/view")
    async def update_app_view(request: Request):
        """Validate and persist the user's selected application view."""
        body = await _json_body(request)
        try:
            await service.update_settings({"app_view": body.get("view", "")}, config_path)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"view": config.app_view}

    async def start_live_playback():
        if config.live_mode != "continuous":
            await service.update_settings({"live_mode": "continuous"}, config_path)
        else:
            await service.start_continuous()

    @app.post("/api/live/start")
    async def start_live():
        """Start continuous playback, selecting it for older capture configurations."""
        try:
            await start_live_playback()
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return (await service.status())["live"]

    @app.post("/api/live/stop")
    async def stop_live():
        """Stop continuous environmental playback without changing its mode."""
        await service.stop_continuous()
        return (await service.status())["live"]

    @app.get("/api/config")
    async def get_config():
        """Return validated configuration without provider credentials."""
        from dataclasses import asdict

        document = asdict(config)
        document.pop("eumetsat_consumer_key", None)
        document.pop("eumetsat_consumer_secret", None)
        document.pop("xeno_canto_api_key", None)
        document.pop("kma_api_key", None)
        document["kma_credentials_configured"] = bool(config.kma_api_key)
        document["xeno_canto_credentials_configured"] = bool(config.xeno_canto_api_key)
        document["eumetsat_credentials_configured"] = bool(
            config.eumetsat_consumer_key and config.eumetsat_consumer_secret
        )
        return document

    @app.put("/api/settings/audio")
    async def update_audio_settings(request: Request):
        """Validate, apply, and persist source and audio settings."""
        body = await _json_body(request)
        sources = body.get("enabled_sources", [])
        if not isinstance(sources, list):
            raise HTTPException(status_code=422, detail="Invalid audio settings")
        try:
            if "instrument_slots" in body:
                mappings = event_mappings_for_slots(body["instrument_slots"])
            else:
                legacy = body.get("event_instruments", {})
                if not isinstance(legacy, dict):
                    raise ValueError("Event instrument mappings must be an object")
                mappings = AppConfig(event_instruments=legacy)
                mappings._migrate_legacy_instruments()
                mappings = mappings.instrument_slots()
            changes = {
                "enabled_sources": sources, "event_instruments": mappings,
                "units": body.get("units", config.units),
                **{name: body.get(name, getattr(config, name)) for name in
                   ("announcements_enabled", "announcement_synthesizer", "announcement_voice", "announcement_variant", "announcement_volume")},
                "system_location_enabled": body.get("system_location_enabled", config.system_location_enabled),
                "instrument_volumes": body.get("instrument_volumes", config.instrument_volumes),
                "lightning_sample_rate": body.get("lightning_sample_rate", config.lightning_sample_rate),
                **{f"{kind}_enabled": body.get(f"{kind}_enabled", getattr(config, f"{kind}_enabled"))
                   for kind in (*MARINE_KINDS, *FIXED_RECORDING_KINDS)},
                "frog_calls_enabled": body.get("frog_calls_enabled", config.frog_calls_enabled),
                "birdsong_enabled": body.get("birdsong_enabled", config.birdsong_enabled),
                "birdsong_provider": body.get("birdsong_provider", config.birdsong_provider),
            }
            for name in ("eumetsat_consumer_key", "eumetsat_consumer_secret", "xeno_canto_api_key", "kma_api_key"):
                if body.get(name):
                    changes[name] = body[name]
            if changes["announcements_enabled"] and not (espeak_executable() or
                    native_announcement_backend(changes["announcement_synthesizer"])):
                raise RuntimeError(announcement_install_message(changes["announcement_synthesizer"]))
            await service.update_settings(changes, config_path)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "enabled_sources": list(config.enabled_sources),
            **{f"{kind}_enabled": getattr(config, f"{kind}_enabled") for kind in (*MARINE_KINDS, *FIXED_RECORDING_KINDS)},
            "frog_calls_enabled": config.frog_calls_enabled,
            "birdsong_enabled": config.birdsong_enabled,
            "birdsong_provider": config.birdsong_provider,
            "kma_credentials_configured": bool(config.kma_api_key),
            "xeno_canto_credentials_configured": bool(config.xeno_canto_api_key),
            "units": config.units,
            "announcements_enabled": config.announcements_enabled,
            "announcement_synthesizer": config.announcement_synthesizer,
            "announcement_voice": config.announcement_voice,
            "announcement_variant": config.announcement_variant,
            "announcement_volume": config.announcement_volume,
            "instrument_slots": config.instrument_slots(),
            "event_instruments": dict(config.event_instruments),
            "instrument_volumes": config.volume_slots(),
            "lightning_sample_rate": config.lightning_sample_rate,
            "eumetsat_credentials_configured": bool(
                config.eumetsat_consumer_key and config.eumetsat_consumer_secret
            ),
        }

    @app.put("/api/settings/display")
    async def update_display_settings(request: Request):
        """Save appearance choices with the selected installation's settings."""
        body = await _json_body(request)
        try:
            await service.update_settings({
                name: body.get(name, getattr(config, name)) for name in DISPLAY_CHOICES
            }, config_path)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {name: getattr(config, name) for name in DISPLAY_CHOICES}

    @app.put("/api/settings/locations")
    async def update_forecast_locations(request: Request):
        """Persist sound locations and shared map display settings."""
        body = await _json_body(request)
        previous_host = (config.system_location_enabled, config.system_location_override)
        try:
            if any(f"{kind}_{suffix}" in body for kind in MAMMAL_KINDS
                   for suffix in ("locations", "regions")):
                raise ValueError("Mammal sources use fixed curated recording sites; their locations cannot be changed")
            if "waterfall_locations" in body or "waterfall_regions" in body:
                raise ValueError("Waterfall uses fixed curated recording sites; its locations cannot be changed")
            pruned = await service.update_settings({
                **{f"{kind}_regions": body.get(f"{kind}_regions", getattr(config, f"{kind}_regions"))
                   for kind in MARINE_KINDS},
                "frog_calls_locations": body.get("frog_calls_locations", config.frog_calls_locations),
                "birdsong_locations": body.get("birdsong_locations", config.birdsong_locations),
                "birdsong_nearby_location": body.get("birdsong_nearby_location", config.birdsong_nearby_location),
                "system_location_enabled": body.get("system_location_enabled", config.system_location_enabled),
                "system_location_override": body.get("system_location_override", config.system_location_override),
                "map_projection": body.get("map_projection", config.map_projection),
                "map_center_longitude": body.get("map_center_longitude", config.map_center_longitude),
                "sound_location_order": body.get("sound_location_order", config.sound_location_order),
                "ocean_swell_locations": body.get("ocean_swell_locations", config.ocean_swell_locations),
                "storm_outlook_locations": body.get("storm_outlook_locations", config.storm_outlook_locations),
            }, config_path)
            if previous_host != (config.system_location_enabled, config.system_location_override):
                await initialize_sound_locations()
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "system_location_enabled": config.system_location_enabled,
            "system_location_override": config.system_location_override,
            "map_projection": config.map_projection,
            "map_center_longitude": config.map_center_longitude,
            "sound_location_order": config.sound_location_order,
            **{f"{kind}_regions": getattr(config, f"{kind}_regions") for kind in MARINE_KINDS},
            "frog_calls_locations": config.frog_calls_locations,
            "birdsong_locations": config.birdsong_locations,
            "birdsong_nearby_location": config.birdsong_nearby_location,
            "ocean_swell_locations": config.ocean_swell_locations,
            "storm_outlook_locations": config.storm_outlook_locations,
            "pruned": pruned,
        }

    @app.post("/api/instruments/preview")
    async def preview_instrument(request: Request):
        """Render one representative cue for a selected instrument."""
        body = await _json_body(request)
        try:
            instrument = body.get("instrument", "")
            kind = body.get("kind")
            if instrument in EVENT_VOICE_OPTIONS and instrument != "none":
                kind = event_kind_for_voice(instrument)
            return await service.preview_instrument(
                instrument, kind or "earthquake", body.get("volume", 1.0),
                body.get("output_channel", "preview"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return app


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Expected a JSON object") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")
    return body


def _validate_recording_request(kind, request):
    if kind not in ANIMAL_KINDS:
        raise HTTPException(status_code=422, detail="Choose a supported animal recording tile")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Open the recording form from this Gaiascapes installation")


def _version() -> str:
    return __version__
