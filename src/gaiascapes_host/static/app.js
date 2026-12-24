const byId = (id) => document.getElementById(id);
let observedCueSequence = null;
let cuePollInFlight = false;
let cuePollController = null;
let wakeRecoveryInFlight = false;
let observedHistorySignature = null;
const observedRecoveryTransitions = new Map();
const LIGHTNING_INTENSITY_HOLD_MS = 3000;
let displayedLightningEvent = null;
let displayedLightningUnits = null;
let pendingLightningEvent = null;
let lightningIntensityTimer = null;
let lastLightningIntensityUpdate = 0;
const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const MARINE_BACKGROUNDS = ["whale_song", "dolphin_calls"];
const MAMMAL_BACKGROUNDS = {bear_calls: "Bears", feline_calls: "Feline Calls", canine_calls: "Canine Calls", elephant_calls: "Elephants", primate_calls: "Primates"};
const RECORDED_BACKGROUNDS = ["birdsong", "frog_calls", ...MARINE_BACKGROUNDS, ...Object.keys(MAMMAL_BACKGROUNDS), "waterfall"];
const FORECAST_BACKGROUNDS = ["ocean_swell", "storm_potential"];
let deviceListening = false;
let deviceMuted = false;
let listeningAttempt = 0;
const localRecordingPlayback = document.body?.dataset.localPlayback !== "false";
let lastPlayedRecordingSequence = null;
let recordingLoadController = null;
let recordingKind = null;
let recordingPlaybackGeneration = 0;
let recordingAudio = null;
let pendingRecordingAudio = null;
let recordingFadeTimer = null;
let recordingPreviewTimer = null;
let recordingPreviewUntil = 0;
let recordingWatchdog = null;
const activeRecordingAudio = new Set();

function setRecordingFade(audio, fraction) {
  audio.recordingFade = fraction;
  // A squared taper gives the lower slider range useful background levels.
  audio.recordingOutputGain = audio.recordingVolume ** 2 * 0.75 * fraction;
  audio.setRecordingOutputGain?.(audio.recordingOutputGain);
}

function applyRecordingVolume(volume) {
  const level = Number(volume);
  if (!Number.isFinite(level)) return;
  const players = new Set(activeRecordingAudio);
  if (pendingRecordingAudio) players.add(pendingRecordingAudio);
  players.forEach((audio) => {
    audio.recordingVolume = Math.max(0, Math.min(1, level));
    setRecordingFade(audio, audio.recordingFade);
  });
}

function updateRecordingCountdown() {
  document.querySelectorAll(".recording-countdown").forEach((countdown) => {
    const audio = recordingAudio;
    const visible = audio?.fullRecording && !audio.ended
      && audio.recordingMediaUrl === countdown.dataset.mediaUrl
      && Number.isFinite(audio.duration) && audio.duration > 0;
    if (countdown.hidden !== !visible) countdown.hidden = !visible;
    if (!visible) {
      if (countdown.textContent) countdown.textContent = "";
      return;
    }
    const remaining = Math.max(0, Math.ceil(audio.duration - audio.currentTime));
    const time = `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`;
    const text = `−${time}`;
    if (countdown.textContent === text) return;
    const label = uiText("{time} remaining", {time: time});
    countdown.textContent = text;
    countdown.setAttribute("aria-label", label);
    countdown.title = label;
  });
}

async function recordingRequest(path, body) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    return await request(path, {
      method: "POST", body: JSON.stringify(body), signal: controller.signal,
    });
  } finally {
    clearTimeout(timeout);
  }
}

async function advanceRecording(sequence, reason = "") {
  return recordingRequest("/api/recordings/advance", reason ? {sequence, reason} : {sequence});
}

function recoverRecording(sequence, generation, reason) {
  if (!localRecordingPlayback || !sequence || generation !== recordingPlaybackGeneration) return;
  advanceRecording(sequence, reason).catch(error => {
    if (generation !== recordingPlaybackGeneration) return;
    message(uiText("Unable to advance recording: {value1}; retrying.", {value1: error.message}), true);
    setTimeout(() => recoverRecording(sequence, generation, reason), 1000);
  });
}

function clearRecordingWatchdog() {
  if (recordingWatchdog !== null) clearInterval(recordingWatchdog);
  recordingWatchdog = null;
}

function releaseRecordingPlayer(audio) {
  audio.pause();
  audio.releaseNormalization?.();
  audio.removeAttribute("src");
  activeRecordingAudio.delete(audio);
}

function stopRecordingPlayback(fadeMilliseconds = 700) {
  clearRecordingWatchdog();
  recordingLoadController?.abort();
  recordingPlaybackGeneration += 1;
  recordingKind = null;
  globalThis.animalWikipedia?.update(null);
  globalThis.recordingAnnouncements?.stop();
  if (recordingFadeTimer) clearInterval(recordingFadeTimer);
  if (recordingPreviewTimer) clearTimeout(recordingPreviewTimer);
  recordingFadeTimer = null;
  recordingPreviewTimer = null;
  recordingPreviewUntil = 0;
  const players = Array.from(activeRecordingAudio);
  recordingAudio = null;
  if (!players.length) return;
  const initialFades = players.map((audio) => audio.recordingFade);
  const startedAt = performance.now();
  recordingFadeTimer = setInterval(() => {
    const progress = Math.min(1, (performance.now() - startedAt) / fadeMilliseconds);
    players.forEach((audio, index) => setRecordingFade(audio, initialFades[index] * (1 - progress)));
    if (progress >= 1) {
      clearInterval(recordingFadeTimer);
      recordingFadeTimer = null;
      players.forEach(releaseRecordingPlayer);
    }
  }, 50);
}

async function playRecordingCue(cue) {
  const mediaUrl = cue.event?.traits?.media_url;
  if (!mediaUrl) {
    if (cue.recording_rotation) recoverRecording(cue.sequence, recordingPlaybackGeneration, "missing_media");
    return;
  }
  clearRecordingWatchdog();
  recordingLoadController?.abort();
  const controller = new AbortController();
  recordingLoadController = controller;
  const generation = ++recordingPlaybackGeneration;
  recordingKind = cue.event.kind;
  globalThis.recordingAnnouncements?.stop();
  const cueDuration = Number(cue.duration ?? 0);
  // Protect a preview from status refreshes while the media is still loading.
  recordingPreviewUntil = cueDuration > 0 && cueDuration <= 10
    ? Infinity : 0;
  let previous = recordingAudio;
  // Play the buffer already decoded for normalization on desktop as well.
  // A second media-element load can stall independently of that successful load.
  const next = recordingNormalizer.createPlayer();
  if (deviceListening && cue.emitted_at) {
    next.startOffset = Number.isFinite(cue.playback_position)
      ? Math.max(0, cue.playback_position)
      : Math.max(0, Date.now() / 1000 - cue.emitted_at);
  }
  lastPlayedRecordingSequence = cue.sequence;
  pendingRecordingAudio = next;
  next.recordingVolume = Math.max(0, Math.min(1, Number(cue.volume ?? 1)));
  setRecordingFade(next, 0);
  next.recordingMediaUrl = mediaUrl;
  next.fullRecording = !(cueDuration > 0 && cueDuration <= 10);
  next.rotationSequence = cue.recording_rotation ? cue.sequence : previous?.rotationSequence;
  // Play once per location visit; the next rotation selects the next recording.
  next.loop = false;
  next.preload = "auto";
  next.volume = 0;
  let rejectLoad;
  const cancelled = new Promise((_, reject) => { rejectLoad = reject; });
  const onAbort = () => rejectLoad(controller.signal.reason);
  controller.signal.addEventListener("abort", onAbort, {once: true});
  const loadTimeout = setTimeout(() => {
    controller.abort(new Error(uiText("Recording loading timed out")));
  }, 30000);
  try {
    await Promise.race([cancelled, (async () => {
      await recordingNormalizer.resume();
      controller.signal.throwIfAborted();
      await recordingNormalizer.prepare(next, mediaUrl, controller.signal);
      controller.signal.throwIfAborted();
      if (globalThis.recordingAnnouncements?.enabled()) {
        // End outgoing animal audio before speaking; keep the incoming buffer silent.
        if (recordingFadeTimer) clearInterval(recordingFadeTimer);
        if (recordingPreviewTimer) clearTimeout(recordingPreviewTimer);
        recordingFadeTimer = null;
        recordingPreviewTimer = null;
        activeRecordingAudio.forEach(releaseRecordingPlayer);
        previous = null;
        recordingAudio = null;
        next.startOffset = 0;
        globalThis.animalWikipedia?.update(cue.event);
        // Speech has its own deadline; the media-loading deadline ends here.
        clearTimeout(loadTimeout);
        await globalThis.recordingAnnouncements.play(cue);
        controller.signal.throwIfAborted();
      }
      // A held cue can predate the decoded buffer after all listeners leave.
      // Starting exactly at its end can miss the ended listener installed below
      // and strand playback until the server's abandoned-player timeout.
      if (next.fullRecording && Number.isFinite(next.duration) && next.startOffset >= next.duration) {
        next.startOffset = 0;
      }
      await next.play();
      if (controller.signal.aborted) next.pause();
      controller.signal.throwIfAborted();
    })()]);
  } catch (error) {
    next.pause();
    next.releaseNormalization?.();
    next.removeAttribute("src");
    if (generation !== recordingPlaybackGeneration) return;
    recordingPreviewUntil = 0;
    if (error.recordingWake) {
      lastPlayedRecordingSequence = null;
      return;
    }
    console.warn("Unable to play normalized recording", error);
    const recovery = next.rotationSequence && localRecordingPlayback
      ? uiText("Advancing to the next recording.") : uiText("Select Start or Preview to retry.");
    message(uiText("Unable to play recording: {value1}. {value2}", {value1: error.message, value2: recovery}), true);
    recoverRecording(next.rotationSequence, generation, error.recordingFailure || "load_failed");
    return;
  } finally {
    clearTimeout(loadTimeout);
    controller.signal.removeEventListener("abort", onAbort);
    if (pendingRecordingAudio === next) pendingRecordingAudio = null;
  }
  if (generation !== recordingPlaybackGeneration) {
    next.pause();
    next.releaseNormalization?.();
    next.removeAttribute("src");
    return;
  }
  if (recordingFadeTimer) clearInterval(recordingFadeTimer);
  // A new transition supersedes any outgoing layer from an earlier crossfade.
  for (const audio of activeRecordingAudio) {
    if (audio !== previous || audio.ended) releaseRecordingPlayer(audio);
  }
  recordingAudio = next;
  globalThis.animalWikipedia?.update(cue.event);
  next.addEventListener("ended", () => {
    if (recordingAudio === next) {
      // Keep the map's companion column in place while the next rotation loads.
      if (!cue.recording_rotation) globalThis.animalWikipedia?.update(null);
      globalThis.recordingAnnouncements?.stop();
    }
  }, {once: true});
  activeRecordingAudio.add(next);
  if (byId("mapPulseLayer") || byId("eventPulseLayer")) {
    const role = cueRole(cue);
    if (role === "background") {
      globalThis.backgroundAnimation?.followRecordingOutput?.(() => {
        for (const audio of activeRecordingAudio) {
          if (!audio.paused && !audio.ended) return recordingNormalizer.outputRms();
        }
        return null;
      });
    }
    animateCapturedEvent(cue.event, cue.instrument, role, cueDuration, cue.volume ?? 1, next);
  }
  if (cue.recording_rotation) {
    let advancing = false;
    let reporting = false;
    let lastPosition = Number(next.currentTime) || 0;
    let lastProgressAt = performance.now();
    let recoveredStall = false;
    const finish = (reason = "") => {
      if (advancing || generation !== recordingPlaybackGeneration) return;
      advancing = true;
      clearRecordingWatchdog();
      if (reason) {
        releaseRecordingPlayer(next);
        if (recordingAudio === next) recordingAudio = null;
        message(uiText("Recording {value1}; advancing to the next recording.", {value1: reason}), true);
      }
      recoverRecording(cue.sequence, generation, reason);
    };
    const advanceAtEnd = () => {
      const transition = Math.min(3, next.duration * 0.1);
      if (next.ended || (Number.isFinite(next.duration)
          && next.duration - next.currentTime <= transition)) finish();
    };
    const checkProgress = async () => {
      if (advancing || generation !== recordingPlaybackGeneration) return;
      if (wakeRecoveryInFlight) {
        lastProgressAt = performance.now();
        return;
      }
      advanceAtEnd();
      if (advancing) return;
      const position = Number(next.currentTime) || 0;
      if (position > lastPosition) {
        lastPosition = position;
        lastProgressAt = performance.now();
        recoveredStall = false;
      } else if (performance.now() - lastProgressAt >= 30000) {
        if (!recoveredStall) {
          recoveredStall = true;
          lastProgressAt = performance.now();
          recoverAfterWake();
          return;
        }
        finish("stalled");
        return;
      }
      if (!localRecordingPlayback || reporting) return;
      reporting = true;
      try {
        await recordingRequest("/api/recordings/progress", {sequence: cue.sequence, position});
      } catch (error) {
        // Retry on the next tick. The server also expires abandoned recordings.
        console.warn("Unable to report recording progress", error);
      } finally {
        reporting = false;
      }
    };
    next.addEventListener("timeupdate", advanceAtEnd);
    next.addEventListener("ended", advanceAtEnd);
    next.addEventListener("error", () => finish(
      next.error?.code === 3 || next.error?.code === 4 ? "decode_failed" : "playback_failed"
    ));
    recordingWatchdog = setInterval(checkProgress, 10000);
    checkProgress();
  }
  if (recordingPreviewTimer) clearTimeout(recordingPreviewTimer);
  if (cueDuration > 0 && cueDuration <= 10) {
    recordingPreviewUntil = Date.now() + (cueDuration * 1000);
    recordingPreviewTimer = setTimeout(() => {
      stopRecordingPlayback();
      if (previous?.rotationSequence && localRecordingPlayback) {
        advanceRecording(previous.rotationSequence).catch(error => message(error.message, true));
      }
    }, cueDuration * 1000);
  } else {
    recordingPreviewTimer = null;
    recordingPreviewUntil = 0;
  }
  const startedAt = performance.now();
  const fadeMilliseconds = Number.isFinite(next.duration)
    ? Math.max(50, Math.min(3000, next.duration * 100)) : 3000;
  let outgoing = activeRecordingAudio.has(previous) ? previous : null;
  const outgoingFadeMilliseconds = cue.recording_rotation && outgoing && Number.isFinite(outgoing.duration)
    ? Math.max(50, Math.min(3000, (outgoing.duration - outgoing.currentTime) * 1000)) : fadeMilliseconds;
  const outgoingFade = outgoing?.recordingFade || 0;
  recordingFadeTimer = setInterval(() => {
    const elapsed = performance.now() - startedAt;
    const progress = Math.min(1, elapsed / fadeMilliseconds);
    setRecordingFade(next, progress);
    if (outgoing) {
      const outgoingProgress = Math.min(1, elapsed / outgoingFadeMilliseconds);
      setRecordingFade(outgoing, outgoingFade * (1 - outgoingProgress));
      if (outgoingProgress >= 1) {
        releaseRecordingPlayer(outgoing);
        outgoing = null;
      }
    }
    if (progress >= 1 && !outgoing) {
      clearInterval(recordingFadeTimer);
      recordingFadeTimer = null;
    }
  }, 50);
}

let mapProjection = byId("mapProjection")?.value || "eckert_iv";
let mapCenterLongitude = Number(byId("mapCenterLongitude")?.value) || 0;

const ROBINSON_X = [1, .9986, .9954, .99, .9822, .973, .96, .9427, .9216, .8962, .8679, .835, .7986, .7597, .7186, .6732, .6213, .5722, .5322];
const ROBINSON_Y = [0, .062, .124, .186, .248, .31, .372, .434, .4958, .5571, .6176, .6769, .7346, .7903, .8435, .8936, .9394, .9761, 1];

function interpolateRobinson(table, latitude) {
  const position = Math.min(18, Math.abs(Number(latitude)) / 5);
  const lower = Math.floor(position);
  const upper = Math.min(18, lower + 1);
  return table[lower] + ((table[upper] - table[lower]) * (position - lower));
}

function centeredLongitude(longitude) {
  return mapCenterLongitude !== 0 ? ((longitude + 540) % 360) - 180 : longitude;
}

function projectCoordinates(longitude, latitude) {
  const safeLongitude = Math.max(-180, Math.min(180, Number(longitude) || 0));
  return projectMapOffset(centeredLongitude(safeLongitude - mapCenterLongitude), latitude);
}

function projectMapOffset(longitude, latitude) {
  const safeLongitude = Math.max(-180, Math.min(180, Number(longitude) || 0));
  const safeLatitude = Math.max(-90, Math.min(90, Number(latitude) || 0));
  if (mapProjection === "eckert_iv") {
    // Solve theta + sin(theta) * (cos(theta) + 2) = (2 + pi/2) * sin(latitude).
    // Bisection remains stable at the poles, where the derivative vanishes.
    const target = (2 + Math.PI / 2) * Math.sin(safeLatitude * Math.PI / 180);
    let lower = -Math.PI / 2;
    let upper = Math.PI / 2;
    for (let step = 0; step < 48; step += 1) {
      const theta = (lower + upper) / 2;
      if (theta + Math.sin(theta) * (Math.cos(theta) + 2) < target) lower = theta;
      else upper = theta;
    }
    const theta = Math.abs(safeLatitude) === 90 ? Math.sign(safeLatitude) * Math.PI / 2 : (lower + upper) / 2;
    return {
      x: 512 + 443 * (safeLongitude / 180) * (1 + Math.cos(theta)) / 2,
      y: 512 - 221.5 * Math.sin(theta),
    };
  }
  const xScale = interpolateRobinson(ROBINSON_X, safeLatitude);
  const yScale = interpolateRobinson(ROBINSON_Y, safeLatitude);
  return {
    x: 512 + (443 * (safeLongitude / 180) * xScale),
    y: 512 - (Math.sign(safeLatitude) * 290 * yScale),
  };
}

function inverseProjectCoordinates(x, y) {
  if (mapProjection === "eckert_iv") {
    const sine = Math.max(-1, Math.min(1, (512 - y) / 221.5));
    const theta = Math.asin(sine);
    const latitudeSine = (theta + sine * (Math.cos(theta) + 2)) / (2 + Math.PI / 2);
    return {
      latitude: Math.asin(Math.max(-1, Math.min(1, latitudeSine))) * 180 / Math.PI,
      longitude: centeredLongitude(((x - 512) / (443 * (1 + Math.cos(theta)) / 2)) * 180 + mapCenterLongitude),
    };
  }
  const normalizedY = Math.max(-1, Math.min(1, (512 - y) / 290));
  const targetY = Math.abs(normalizedY);
  let band = 0;
  while (band < ROBINSON_Y.length - 2 && ROBINSON_Y[band + 1] < targetY) band += 1;
  const span = ROBINSON_Y[band + 1] - ROBINSON_Y[band] || 1;
  const latitude = Math.sign(normalizedY) * ((band + ((targetY - ROBINSON_Y[band]) / span)) * 5);
  const xScale = interpolateRobinson(ROBINSON_X, latitude);
  const longitude = ((x - 512) / (443 * xScale)) * 180;
  return {latitude, longitude: centeredLongitude(longitude + mapCenterLongitude)};
}

function createSvgElement(name, attributes = {}) {
  const element = document.createElementNS(SVG_NAMESPACE, name);
  Object.entries(attributes).forEach(([key, value]) => element.setAttribute(key, value));
  return element;
}

function mapPath(points) {
  return points.map((point, index) => `${index ? "L" : "M"}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(" ");
}

function mapProjectionBoundary() {
  const points = [];
  for (let latitude = -90; latitude <= 90; latitude += 2) points.push(projectMapOffset(180, latitude));
  for (let latitude = 90; latitude >= -90; latitude -= 2) points.push(projectMapOffset(-180, latitude));
  return `${mapPath(points)} Z`;
}

function renderMapProjection() {
  globalThis.animalWikipedia?.refreshPointer();
  const boundary = mapProjectionBoundary();
  const projectionMap = byId("worldMap");
  if (projectionMap) {
    projectionMap.setAttribute("viewBox", mapProjection === "eckert_iv" ? "20 282 984 484" : "20 214 984 622");
    projectionMap.dataset.projection = mapProjection;
  }
  ["mapGlobeClipPath", "mapGlowPath", "mapOceanPath", "forecastMapClipPath", "forecastMapOceanPath"].forEach((id) => {
    byId(id)?.setAttribute("d", boundary);
  });
}

function mapContainsPoint(x, y) {
  const normalizedY = (512 - Number(y)) / (mapProjection === "eckert_iv" ? 221.5 : 290);
  if (Math.abs(normalizedY) > 1) return false;
  const latitude = inverseProjectCoordinates(512, y).latitude;
  const halfWidth = projectMapOffset(180, latitude).x - 512;
  return Math.abs(Number(x) - 512) <= halfWidth;
}

function renderMapGrid() {
  const layer = byId("mapGridLayer");
  const labels = byId("mapCoordinateLabels");
  if (!layer || !labels) return;
  layer.replaceChildren();
  labels.replaceChildren();
  for (let latitude = -60; latitude <= 60; latitude += 30) {
    const points = [];
    for (let longitude = -180; longitude <= 180; longitude += 4) points.push(projectMapOffset(longitude, latitude));
    layer.append(createSvgElement("path", {d: mapPath(points), class: `map-grid-line${latitude === 0 ? " map-grid-equator" : ""}`}));
    if (latitude !== 0) {
      const position = projectMapOffset(-180, latitude);
      const label = createSvgElement("text", {x: position.x - 8, y: position.y + 4, class: "map-coordinate-label", "text-anchor": "end"});
      label.textContent = formatDegrees(latitude, 0, "N", "S");
      labels.append(label);
    }
  }
  for (let longitude = -180; longitude <= 180; longitude += 30) {
    const points = [];
    for (let latitude = -90; latitude <= 90; latitude += 3) points.push(projectMapOffset(longitude, latitude));
    const geographicLongitude = centeredLongitude(longitude + mapCenterLongitude);
    layer.append(createSvgElement("path", {d: mapPath(points), class: `map-grid-line${geographicLongitude === 0 ? " map-grid-prime" : ""}`}));
    if (longitude % 60 === 0) {
      const position = projectMapOffset(longitude, -90);
      const label = createSvgElement("text", {x: position.x, y: position.y + 24, class: "map-coordinate-label", "text-anchor": "middle"});
      label.textContent = geographicLongitude === 0 ? "0°" : formatDegrees(geographicLongitude, 0, "E", "W");
      labels.append(label);
    }
  }
}

function mapMarkerTitle(event) {
  const place = event.traits?.place ? displayPlace(event.traits.place) : eventKindLabel(event.kind);
  const magnitude = Number(event.traits?.magnitude);
  const magnitudeText = event.kind === "earthquake" && Number.isFinite(magnitude)
    ? ` · M${magnitude.toFixed(1)}`
    : "";
  const sourceText = event.kind === "lightning_flash"
    ? ` · ${lightningSourceLabel(event)}`
    : "";
  return `${place}${magnitudeText}${sourceText} · ${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)}`;
}

function setMapMarkerLocation(marker, location, label) {
  marker.dataset.mapLatitude = location.latitude;
  marker.dataset.mapLongitude = location.longitude;
  marker.dataset.mapMarkerLabel = label;
}

let backgroundMarkerKey;

function updateMapBackgroundLocation(location, color = EVENT_PALETTES.ocean_swell[3]) {
  const layer = byId("mapBackgroundLayer");
  if (!layer) return;
  const key = JSON.stringify(location && [location.name, location.latitude, location.longitude,
    color, mapProjection, mapCenterLongitude]);
  if (backgroundMarkerKey === key) return;
  backgroundMarkerKey = key;
  layer.replaceChildren();
  if (!location) return;
  const position = projectCoordinates(location.longitude, location.latitude);
  const ring = createSvgElement("circle", {cx: position.x, cy: position.y, r: 11, class: "map-background-marker", stroke: color});
  ring.style.color = color;
  const core = createSvgElement("circle", {cx: position.x, cy: position.y, r: 4, class: "map-background-core", fill: color});
  const title = createSvgElement("title");
  title.textContent = `${displayPlace(location.name) || uiText("Background sound")} · ${Number(location.latitude).toFixed(2)}, ${Number(location.longitude).toFixed(2)}`;
  setMapMarkerLocation(core, location, title.textContent);
  ring.append(title);
  layer.append(ring, core);
}

function updateMapSystemLocation(location) {
  const layer = byId("mapSystemLocationLayer");
  if (!layer) return;
  layer.replaceChildren();
  const latitude = Number(location?.latitude);
  const longitude = Number(location?.longitude);
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return;
  const position = projectCoordinates(longitude, latitude);
  const group = createSvgElement("g", {class: "map-system-location"});
  const title = createSvgElement("title");
  title.textContent = uiText(location.provider === "manual" ? "My location: {location}" : "Approximate system location: {location}", {
    location: displayPlace(location.name) || `${latitude.toFixed(2)}, ${longitude.toFixed(2)}`,
  });
  const marker = createSvgElement("circle", {
    cx: position.x,
    cy: position.y,
    r: 4.5,
    class: "map-system-location-marker",
  });
  group.append(title, marker);
  layer.append(group);
}

async function updateSystemLocation() {
  try {
    const payload = await request("/api/system-location");
    updateMapSystemLocation(payload.location);
    window.dispatchEvent(new CustomEvent("systemlocationchange", {detail: payload}));
  } catch (error) {
    updateMapSystemLocation(null);
  }
}

function renderMapHistory(events) {
  const layer = byId("mapHistoryLayer");
  if (!layer) return;
  layer.replaceChildren();
  events.slice().reverse().forEach((event) => {
    const position = projectCoordinates(event.longitude, event.latitude);
    const colors = eventColors(event, event.instrument);
    const marker = createSvgElement("circle", {cx: position.x, cy: position.y, r: 3.7, class: "map-history-marker", fill: colors.primary});
    const title = createSvgElement("title");
    title.textContent = mapMarkerTitle(event);
    setMapMarkerLocation(marker, event, title.textContent);
    marker.append(title);
    layer.append(marker);
  });
}

function syncRecordingAnimation(element, durationProperty, audio, animationDuration, remove, maxInterval = 150) {
  element.style.animationPlayState = "paused";
  let lastDuration;
  let lastPosition;
  const syncPlayback = () => {
    if (element.isConnected === false || !activeRecordingAudio.has(audio) || audio.ended) {
      remove();
      return;
    }
    const duration = audio.fullRecording ? audio.duration : Math.min(audio.duration, animationDuration);
    const knownDuration = Number.isFinite(duration) && duration > 0;
    const visibleDuration = knownDuration ? duration : null;
    if (visibleDuration !== lastDuration) {
      element.style.visibility = knownDuration ? "" : "hidden";
      if (knownDuration) element.style.setProperty(durationProperty, `${duration}s`);
      lastDuration = visibleDuration;
    }
    const position = Math.min(audio.currentTime, duration);
    if (knownDuration && position !== lastPosition) {
      element.style.animationDelay = `-${position}s`;
      lastPosition = position;
    }
    // Sample the audio clock without invalidating the display on every frame.
    setTimeout(syncPlayback, knownDuration ? Math.min(maxInterval, Math.max(40, duration * 8)) : 150);
  };
  syncPlayback();
}

function animateMapEvent(event, instrument, role, animationDuration, audio = null) {
  const layer = byId("mapPulseLayer");
  if (!layer) return;
  const colors = eventColors(event, instrument);
  const position = projectCoordinates(event.longitude, event.latitude);
  const provider = String(event?.provider || "unknown").replace(/[^a-z0-9_-]/gi, "-");
  const group = createSvgElement("g", {class: `map-cue map-cue--${role} map-cue--provider-${provider}`});
  const pulse = createSvgElement("circle", {cx: position.x, cy: position.y, r: role === "background" ? 10 : 7, class: "map-cue-pulse", stroke: colors.primary});
  const core = createSvgElement("circle", {cx: position.x, cy: position.y, r: role === "background" ? 5 : 4, class: "map-cue-core", fill: colors.primary});
  const title = createSvgElement("title");
  title.textContent = mapMarkerTitle(event);
  setMapMarkerLocation(core, event, title.textContent);
  pulse.style.setProperty("--map-pulse-duration", `${animationDuration}s`);
  pulse.style.setProperty("--map-pulse-scale", role === "background" ? "3.1" : "2.8");
  group.append(title, pulse, core);
  layer.append(group);
  if (role === "background") updateMapBackgroundLocation({name: event.traits?.place || "", latitude: event.latitude, longitude: event.longitude}, colors.primary);
  if (audio) {
    // On a long track the small ring changes by less than a pixel between samples.
    // Slow its updates to reduce map repaints in software WebKit.
    syncRecordingAnimation(pulse, "--map-pulse-duration", audio, animationDuration, () => group.remove(), 1000);
  } else {
    setTimeout(() => group.remove(), (animationDuration * 1000) + 400);
  }
}

async function request(path, options = {}) {
  const controller = new AbortController();
  const externalSignal = options.signal;
  const abort = () => controller.abort(externalSignal.reason);
  if (externalSignal?.aborted) abort();
  else externalSignal?.addEventListener("abort", abort, {once: true});
  const timeout = setTimeout(() => controller.abort(new Error(uiText("Request timed out; please retry."))),
    path.startsWith("/api/cues") ? 35000 : 20000);
  try {
    const response = await fetch(path, {
      headers: {"Content-Type": "application/json"}, ...options, signal: controller.signal,
    });
    let payload;
    try {
      payload = await response.json();
    } catch {
      throw new Error(response.ok
        ? uiText("The server returned an invalid response. Please try again.")
        : uiText("The server could not complete the request (HTTP {value1}). Please try again.", {value1: response.status}));
    }
    if (!response.ok) throw new Error(typeof payload.detail === "string" ? uiText(payload.detail) : uiText("Request failed ({status})", {status: response.status}));
    return payload;
  } finally {
    clearTimeout(timeout);
    externalSignal?.removeEventListener("abort", abort);
  }
}

function when(timestamp) {
  return timestamp
    ? new Date(timestamp * 1000).toLocaleString(uiRegion).replace(/,\s*/, " ")
    : uiText("Not yet");
}

function usesImperialUnits() {
  return byId("displayUnits")?.value === "imperial";
}

function displayPlace(place) {
  const original = String(place || "");
  const [name, ...details] = original.split(" · ");
  const key = name.toLowerCase();
  const localName = Object.hasOwn(uiLocale.places || {}, key) ? uiLocale.places[key] : name;
  const text = [localName, ...details].join(" · ");
  if (!usesImperialUnits()) return text;
  return text.replace(/(\d+(?:\.\d+)?)\s*km\b/gi, (_match, distance) => {
    const miles = Number(distance) * 0.621371;
    return `${miles.toFixed(1)} mi`;
  });
}

function message(text, error = false, source = "") {
  const banner = byId("message");
  banner.textContent = text;
  banner.classList.toggle("error", error);
  banner.dataset.messageSource = source;
}

function syncRecoveryToasts(health = {}) {
  const stack = byId("recoveryToasts");
  if (!stack) return;
  Object.values(health).forEach((source) => {
    const existing = stack.querySelector(`[data-recovery-source="${source.source}"]`);
    if (!source.enabled || !source.notify) {
      existing?.remove();
      observedRecoveryTransitions.set(source.source, source.transition);
      return;
    }
    const previousTransition = observedRecoveryTransitions.get(source.source);
    if (previousTransition === source.transition) {
      existing?.querySelector("span")?.replaceChildren(uiText(source.message));
      return;
    }
    observedRecoveryTransitions.set(source.source, source.transition);
    existing?.remove();
    const toast = document.createElement("button");
    toast.type = "button";
    toast.className = `recovery-toast recovery-toast--${source.severity}`;
    toast.dataset.recoverySource = source.source;
    toast.setAttribute("aria-label", uiText("{message} Click to dismiss.", {message: uiText(source.message)}));
    const title = document.createElement("strong");
    title.textContent = source.state === "online"
      ? uiText("Recovered")
      : uiText(source.state.charAt(0).toUpperCase() + source.state.slice(1));
    const detail = document.createElement("span");
    detail.textContent = uiText(source.message);
    const dismiss = document.createElement("small");
    dismiss.textContent = uiText("Click to dismiss");
    toast.append(title, detail, dismiss);
    const timer = setTimeout(() => toast.remove(), 5000);
    toast.addEventListener("click", () => {
      clearTimeout(timer);
      toast.remove();
    }, {once: true});
    stack.append(toast);
  });
}

function updateStatusField(field, text, title = null) {
  document.querySelectorAll(`[data-status-field="${field}"]`).forEach((element) => {
    if (element.textContent !== text) element.textContent = text;
    if (title !== null && element.title !== title) element.title = title;
  });
}

function updateSoundLocation(location) {
  const locationText = location
    ? (displayPlace(location.name) || `${Number(location.latitude).toFixed(2)}, ${Number(location.longitude).toFixed(2)}`)
    : "—";
  updateStatusField(
    "background-location", locationText, locationText === "—" ? "" : locationText
  );
  updateMapBackgroundLocation(location);
}

function stormMeasurements(traits) {
  const imperial = byId("displayUnits")?.value === "imperial";
  const capeJkg = Number(traits.cape_jkg ?? 0);
  const showersMm = Number(traits.showers_mm ?? 0);
  const gustKmh = Number(traits.wind_gust_kmh ?? 0);
  if (imperial) {
    return {
      cape: capeJkg * 10.7639,
      capeUnit: "ft²/s²",
      showers: showersMm / 25.4,
      showersUnit: "in",
      gust: gustKmh * 0.621371,
      gustUnit: "mph",
    };
  }
  return {
    cape: capeJkg,
    capeUnit: "J/kg",
    showers: showersMm,
    showersUnit: "mm",
    gust: gustKmh,
    gustUnit: "km/h",
  };
}

function stormCapeSeverity(capeJkg) {
  if (capeJkg >= 2500) return {label: uiText("Strong"), className: "storm-cape--strong"};
  if (capeJkg >= 1000) return {label: uiText("Substantial"), className: "storm-cape--substantial"};
  if (capeJkg >= 500) return {label: uiText("Modest"), className: "storm-cape--modest"};
  return {label: uiText("Weak"), className: "storm-cape--weak"};
}

function oceanSwellMeasurements(traits) {
  const imperial = byId("displayUnits")?.value === "imperial";
  const heightMeters = Number(traits.swell_height_m ?? traits.wave_height_m ?? 0);
  return {
    heightMeters,
    height: imperial ? heightMeters * 3.28084 : heightMeters,
    heightUnit: imperial ? "ft" : "m",
    period: Number(traits.swell_period_s ?? 0),
    direction: traits.missing_forecast_fields?.includes("swell_direction_deg")
      ? "" : formatCompassDirection(traits.swell_direction_deg),
  };
}

function oceanSwellSeverity(heightMeters) {
  if (heightMeters >= 4.6) return {label: uiText("Extreme"), className: "swell-height--extreme"};
  if (heightMeters >= 3.0) return {label: uiText("Very Large"), className: "swell-height--very-large"};
  if (heightMeters >= 1.8) return {label: uiText("Large"), className: "swell-height--large"};
  if (heightMeters >= 0.9) return {label: uiText("Moderate"), className: "swell-height--moderate"};
  if (heightMeters >= 0.3) return {label: uiText("Small"), className: "swell-height--small"};
  return {label: uiText("Minimal"), className: "swell-height--minimal"};
}

function oceanTemperature(traits) {
  const celsius = traits.sea_surface_temperature_c;
  if (!Number.isFinite(celsius)) return "";
  const imperial = byId("displayUnits")?.value === "imperial";
  const number = imperial ? celsius * 9 / 5 + 32 : celsius;
  const temperature = number.toLocaleString(uiRegion, {
    style: "unit",
    unit: imperial ? "fahrenheit" : "celsius",
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  return uiText("Sea temperature {value1}", {value1: temperature});
}

function oceanSwellDetails(measurements, traits) {
  const period = uiText("Period {value1} s", {value1: measurements.period.toFixed(1)});
  const direction = measurements.direction
    ? uiText("Direction {value1}", {value1: measurements.direction}) : "";
  return [period, direction, oceanTemperature(traits)].filter(Boolean).join(" · ");
}

function backgroundCharacteristics(event) {
  if (!event) return uiText("Awaiting background");
  const traits = event.traits || {};
  if (RECORDED_BACKGROUNDS.includes(event.kind)) {
    return `${traits.title || uiText("Animal recording")} · ${traits.creator || uiText("Unknown contributor")}`;
  }
  if (event.kind === "ocean_swell") {
    const measurements = oceanSwellMeasurements(traits);
    const severity = oceanSwellSeverity(measurements.heightMeters);
    const swell = uiText("{value1} · Swell {value2} {value3}", {
      value1: severity.label, value2: measurements.height.toFixed(1), value3: measurements.heightUnit,
    });
    return `${swell} · ${oceanSwellDetails(measurements, traits)}`;
  }
  if (event.kind === "storm_potential") {
    const measurements = stormMeasurements(traits);
    const severity = stormCapeSeverity(Number(traits.cape_jkg ?? 0));
    const cape = measurements.cape.toLocaleString(uiRegion, {maximumFractionDigits: 0});
    return uiText("{value1} · CAPE {value2} {value3} · Wind gusts {value4} {value5}", {value1: severity.label, value2: cape, value3: measurements.capeUnit, value4: measurements.gust.toFixed(0), value5: measurements.gustUnit});
  }
  return uiText("Awaiting forecast");
}

let backgroundCharacteristicsKey;

function updateBackgroundCharacteristics(event, fallbackText = null) {
  const key = JSON.stringify([event?.kind, event?.provider, event?.traits, fallbackText, usesImperialUnits()]);
  if (backgroundCharacteristicsKey === key) return;
  backgroundCharacteristicsKey = key;
  const recordingDescription = document.querySelector('[data-status-field="background-sound"]');
  recordingDescription.replaceChildren();
  recordingDescription.hidden = true;
  const severityClasses = [
    "storm-cape--weak", "storm-cape--modest",
    "storm-cape--substantial", "storm-cape--strong",
    "swell-height--minimal", "swell-height--small", "swell-height--moderate",
    "swell-height--large", "swell-height--very-large", "swell-height--extreme",
  ];
  document.querySelectorAll('[data-status-field="background-characteristics"]').forEach((element) => {
    element.replaceChildren();
    element.classList.remove("forecast-characteristics", ...severityClasses);
    if (event?.kind === "ocean_swell") {
      const traits = event.traits || {};
      const measurements = oceanSwellMeasurements(traits);
      const severity = oceanSwellSeverity(measurements.heightMeters);
      const heightPill = document.createElement("span");
      heightPill.classList.add("swell-height-pill", severity.className);
      heightPill.textContent = uiText("{value1} · Swell {value2} {value3}", {value1: severity.label, value2: measurements.height.toFixed(1), value3: measurements.heightUnit});
      const details = document.createElement("span");
      details.className = "forecast-characteristics-details swell-details";
      details.textContent = oceanSwellDetails(measurements, traits);
      element.classList.add("forecast-characteristics");
      element.append(heightPill, details);
      element.setAttribute("aria-label", backgroundCharacteristics(event));
      return;
    }
    if (event?.kind === "storm_potential") {
      const traits = event.traits || {};
      const measurements = stormMeasurements(traits);
      const severity = stormCapeSeverity(Number(traits.cape_jkg ?? 0));
      const cape = measurements.cape.toLocaleString(uiRegion, {maximumFractionDigits: 0});
      const capePill = document.createElement("span");
      capePill.classList.add("storm-cape-pill", severity.className);
      capePill.textContent = uiText("{value1} · CAPE {value2} {value3}", {value1: severity.label, value2: cape, value3: measurements.capeUnit});
      const details = document.createElement("span");
      details.className = "forecast-characteristics-details";
      details.textContent = uiText("Wind gusts {value1} {value2}", {value1: measurements.gust.toFixed(0), value2: measurements.gustUnit});
      element.classList.add("forecast-characteristics");
      element.append(capePill, details);
      element.setAttribute("aria-label", backgroundCharacteristics(event));
      return;
    }
    if (RECORDED_BACKGROUNDS.includes(event?.kind)) {
      const traits = event.traits || {};
      const userRecording = traits.media_url?.startsWith("/user-recording-media/");
      const linkSource = !userRecording || Boolean(traits.source_url);
      const source = document.createElement(linkSource ? "a" : "span");
      if (linkSource) {
        source.href = traits.source_url || (event.provider === "xeno_canto" ? "https://xeno-canto.org/" : "https://commons.wikimedia.org/");
        source.target = "_blank";
        source.rel = "noopener noreferrer";
      }
      source.textContent = traits.title || uiText("Animal recording");
      const description = document.createElement("span");
      description.className = "recording-description";
      const countdown = document.createElement("span");
      countdown.className = "recording-countdown";
      countdown.dataset.mediaUrl = traits.media_url || "";
      countdown.hidden = true;
      description.append(source, countdown);
      const credit = document.createElement("span");
      credit.className = "forecast-characteristics-details recording-attribution";
      const creator = traits.creator || uiText("Unknown contributor");
      credit.textContent = event.provider === "noaa_sanctsound"
        ? creator.replace(/ · NOAA\/Navy SanctSound$/, "") : creator;
      const provenance = document.createElement("span");
      provenance.className = "forecast-characteristics-details recording-attribution";
      const sourceName = {
        noaa_sanctsound: "NOAA/Navy SanctSound",
        xeno_canto: "Xeno-canto",
        wikimedia_commons: "Wikimedia Commons",
        figshare: "Figshare",
        zenodo: "Zenodo",
        freesound: "Freesound",
        local_recording: uiText("Local recording"),
      }[event.provider] || event.provider || uiText("Unknown source");
      provenance.textContent = `${sourceName} · ${traits.license || uiText("License unavailable")}`;
      element.classList.add("forecast-characteristics");
      recordingDescription.append(description);
      recordingDescription.hidden = false;
      element.append(credit, provenance);
      if (traits.context) {
        const context = document.createElement("span");
        context.className = "forecast-characteristics-details recording-attribution";
        context.textContent = traits.context;
        element.append(context);
      }
      element.setAttribute("aria-label", `${source.textContent}; ${credit.textContent}; ${provenance.textContent}`);
      return;
    }
    element.removeAttribute("aria-label");
    element.textContent = fallbackText ?? backgroundCharacteristics(event);
  });
  updateRecordingCountdown();
}

let latestBirdsongDownload = null;

function birdsongDownloadMessage(progress) {
  if (progress?.state === "downloading") {
    return uiText("Downloading birdsong {value1}/{value2}: {value3}", {value1: progress.current, value2: progress.total, value3: progress.title});
  }
  return progress?.state === "error" ? progress.error : "";
}

function updateBackgroundStatus(event, recordingStatuses = {}, downloadProgress = latestBirdsongDownload) {
  const sound = document.querySelector('[data-status-card="background"]').dataset.sound;
  const selection = sound === "random" ? event?.kind : sound;
  const downloadMessage = selection === "birdsong" && byId("birdsongProvider")?.value === "wikimedia_commons"
    ? birdsongDownloadMessage(downloadProgress) : "";
  if (downloadMessage) {
    updateSoundLocation(null);
    updateBackgroundCharacteristics(null, downloadMessage);
    return;
  }
  if (selection === "none") {
    updateSoundLocation(null);
    updateBackgroundCharacteristics(null, uiText("No background selected"));
    return;
  }
  const recordingStatus = recordingStatuses[selection];
  if (recordingStatus?.error || recordingStatus?.state === "loading") {
    updateSoundLocation(null);
    updateBackgroundCharacteristics(null, uiText(recordingStatus.error || "")
      || uiText("Looking for {value1} recordings…", {value1: instrumentLabel(selection)}));
    return;
  }
  const activeEvent = event?.kind === selection ? event : null;
  updateSoundLocation(activeEvent ? {
    name: activeEvent.traits?.place || "",
    latitude: activeEvent.latitude,
    longitude: activeEvent.longitude,
  } : null);
  updateBackgroundCharacteristics(activeEvent);
}

function eventKindLabel(kind) {
  const labels = {
    earthquake: "Earthquake",
    tide_turn: "Tide Turn",
    lightning_flash: "Lightning Flash",
    ocean_swell: "Ocean Swell",
    storm_potential: "Storm Outlook",
    birdsong: "Birdsong Atlas",
    frog_calls: "Frog Calls",
    whale_song: "Whale Song",
    dolphin_calls: "Dolphin Calls",
    waterfall: "Waterfall",
    ...MAMMAL_BACKGROUNDS,
  };
  return labels[kind] ? uiText(labels[kind]) : instrumentLabel(kind);
}

function eventStatusText(event) {
  if (!event) return "—";
  const type = eventKindLabel(event.kind);
  if (event.kind === "lightning_flash") return `${type} · ${lightningSourceLabel(event, true)}`;
  if (event.kind !== "earthquake") return type;
  const magnitude = Number(event.traits?.magnitude ?? 0).toFixed(1);
  return `${type} · M${magnitude} · ${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)}`;
}

function lightningSourceLabel(event, compact = false) {
  if (event?.provider === "eumetsat_mtg_li") {
    return compact ? uiText("MTG-LI · 12m delay") : uiText("EUMETSAT MTG-LI · 12-minute delayed playback");
  }
  if (event?.provider === "noaa_glm") {
    return compact ? uiText("GOES GLM · live") : uiText("NOAA GOES GLM · near-live");
  }
  if (event?.provider === "kma_lightning") return uiText("KMA · South Korea");
  return uiText("Observed lightning");
}

function lightningIntensity(event) {
  const strength = Math.max(0, Math.min(1, Number(event?.strength ?? 0)));
  if (strength >= 0.75) return {label: uiText("Intense"), className: "lightning-intensity--intense"};
  if (strength >= 0.5) return {label: uiText("Strong"), className: "lightning-intensity--strong"};
  if (strength >= 0.25) return {label: uiText("Moderate"), className: "lightning-intensity--moderate"};
  return {label: uiText("Faint"), className: "lightning-intensity--faint"};
}

function formatLightningEnergy(energyJoules) {
  const energy = Math.max(0, Number(energyJoules) || 0);
  if (usesImperialUnits()) {
    const footPounds = energy * 0.737562;
    return uiText("{value1} ft·lbf", {value1: footPounds.toExponential(1)});
  }
  if (energy >= 1e-9) return `${(energy * 1e9).toFixed(2)} nJ`;
  if (energy >= 1e-12) return `${(energy * 1e12).toFixed(2)} pJ`;
  if (energy >= 1e-15) return `${(energy * 1e15).toFixed(1)} fJ`;
  return `${energy.toExponential(1)} J`;
}

function formatLightningSignal(event) {
  const traits = event?.traits || {};
  if (event?.provider === "eumetsat_mtg_li") {
    const radiance = Math.max(0, Number(traits.flash_radiance_mw_m2_sr) || 0);
    const value = radiance >= 1000 ? radiance.toExponential(1) : radiance.toFixed(1);
    return uiText("{value1} mW·m⁻²·sr⁻¹", {value1: value});
  }
  if (event?.provider === "kma_lightning") return Number(traits.current_ka).toFixed(1) + " kA";
  return formatLightningEnergy(traits.flash_energy_j);
}

function lightningMeasurements(traits) {
  const areaSquareKilometers = Number(traits.flash_area_km2 ?? 0);
  const durationMilliseconds = Number(traits.flash_duration_ms ?? 0);
  if (usesImperialUnits()) {
    return {
      area: areaSquareKilometers * 0.386102,
      areaUnit: "mi²",
      duration: durationMilliseconds / 1000,
      durationUnit: "s",
    };
  }
  return {
    area: areaSquareKilometers,
    areaUnit: "km²",
    duration: durationMilliseconds,
    durationUnit: "ms",
  };
}

const eventCardRenderKeys = new WeakMap();

function renderLastEventStatus(event, kind = "lightning_flash") {
  const key = JSON.stringify([kind, event, kind === "lightning_flash" && usesImperialUnits()]);
  const text = eventStatusText(event);
  const locationAndTime = event
    ? `${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)} @ ${when(event.timestamp)}`
    : uiText("Not yet");
  document.querySelectorAll(`.status-card--event[data-event-kind="${kind}"]`).forEach((card) => {
    if (eventCardRenderKeys.get(card) === key) return;
    eventCardRenderKeys.set(card, key);
    const heading = card.querySelector('[data-status-field="event-type"]');
    heading.textContent = text;
    heading.title = event ? text : "";
    const element = card.querySelector('[data-status-field="event-detail"]');
    element.replaceChildren();
    element.classList.remove("lightning-characteristics", "earthquake-characteristics");
    element.removeAttribute("aria-label");
    if (event?.kind !== "lightning_flash") {
      element.textContent = locationAndTime;
      element.title = !event ? "" : locationAndTime;
      return;
    }
    const intensity = lightningIntensity(event);
    const signal = formatLightningSignal(event);
    const pill = document.createElement("span");
    pill.classList.add("lightning-intensity-pill", intensity.className);
    pill.textContent = `${intensity.label} · ${signal}`;
    const observation = document.createElement("span");
    observation.className = "lightning-characteristics-location";
    observation.textContent = locationAndTime;
    element.classList.add("lightning-characteristics");
    element.append(pill, observation);
    element.setAttribute("aria-label", uiText("{value1} lightning, {value2}, {value3}, {value4}", {value1: intensity.label, value2: lightningSourceLabel(event), value3: signal, value4: locationAndTime}));
    element.title = "";
  });
}

function lightningEventKey(event) {
  return `${event?.provider || ""}:${event?.event_id || ""}`;
}

function updateLastEventStatus(event) {
  if (event?.kind !== "lightning_flash") {
    if (lightningIntensityTimer !== null) clearTimeout(lightningIntensityTimer);
    lightningIntensityTimer = null;
    displayedLightningEvent = null;
    displayedLightningUnits = null;
    pendingLightningEvent = null;
    lastLightningIntensityUpdate = 0;
    renderLastEventStatus(event);
    return;
  }
  const selectedUnits = usesImperialUnits() ? "imperial" : "metric";
  if (lightningEventKey(event) === lightningEventKey(displayedLightningEvent)) {
    if (displayedLightningUnits !== selectedUnits) {
      displayedLightningUnits = selectedUnits;
      renderLastEventStatus(event);
    }
    return;
  }
  if (lightningEventKey(event) === lightningEventKey(pendingLightningEvent)) return;
  const now = Date.now();
  if (!displayedLightningEvent || now - lastLightningIntensityUpdate >= LIGHTNING_INTENSITY_HOLD_MS) {
    displayedLightningEvent = event;
    displayedLightningUnits = selectedUnits;
    pendingLightningEvent = null;
    lastLightningIntensityUpdate = now;
    renderLastEventStatus(event);
    return;
  }
  if (!pendingLightningEvent || Number(event.strength ?? 0) > Number(pendingLightningEvent.strength ?? 0)) {
    pendingLightningEvent = event;
  }
  if (lightningIntensityTimer !== null) return;
  const remaining = LIGHTNING_INTENSITY_HOLD_MS - (now - lastLightningIntensityUpdate);
  lightningIntensityTimer = setTimeout(() => {
    lightningIntensityTimer = null;
    if (!pendingLightningEvent) return;
    displayedLightningEvent = pendingLightningEvent;
    displayedLightningUnits = usesImperialUnits() ? "imperial" : "metric";
    pendingLightningEvent = null;
    lastLightningIntensityUpdate = Date.now();
    renderLastEventStatus(displayedLightningEvent);
  }, remaining);
}

function earthquakeSeverity(magnitude) {
  if (magnitude >= 8) return {label: uiText("Great"), className: "earthquake-magnitude--great"};
  if (magnitude >= 7) return {label: uiText("Major"), className: "earthquake-magnitude--major"};
  if (magnitude >= 6) return {label: uiText("Strong"), className: "earthquake-magnitude--strong"};
  if (magnitude >= 5) return {label: uiText("Moderate"), className: "earthquake-magnitude--moderate"};
  if (magnitude >= 4) return {label: uiText("Light"), className: "earthquake-magnitude--light"};
  if (magnitude >= 2) return {label: uiText("Minor"), className: "earthquake-magnitude--minor"};
  return {label: uiText("Micro"), className: "earthquake-magnitude--micro"};
}

function updateLastEarthquakeStatus(event) {
  const key = JSON.stringify(["earthquake", event]);
  const location = event
    ? (displayPlace(event.traits?.place) || `${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)}`)
    : "—";
  document.querySelectorAll('.status-card--event[data-event-kind="earthquake"]').forEach((card) => {
    if (eventCardRenderKeys.get(card) === key) return;
    eventCardRenderKeys.set(card, key);
    const heading = card.querySelector('[data-status-field="event-type"]');
    heading.textContent = location;
    heading.title = event ? location : "";
    const element = card.querySelector('[data-status-field="event-detail"]');
    element.replaceChildren();
    element.classList.remove("earthquake-characteristics", "lightning-characteristics");
    element.removeAttribute("aria-label");
    if (!event) {
      element.textContent = uiText("Not yet");
      element.title = "";
      return;
    }
    const magnitude = Number(event.traits?.magnitude ?? 0);
    const severity = earthquakeSeverity(magnitude);
    const pill = document.createElement("span");
    pill.classList.add("earthquake-magnitude-pill", severity.className);
    pill.textContent = `${severity.label} · M${magnitude.toFixed(1)}`;
    const observation = document.createElement("span");
    observation.className = "earthquake-characteristics-location";
    observation.textContent = `${Number(event.latitude).toFixed(2)}, ${Number(event.longitude).toFixed(2)} @ ${when(event.timestamp)}`;
    element.classList.add("earthquake-characteristics");
    element.append(pill, observation);
    element.setAttribute("aria-label", uiText("{value1} earthquake, magnitude {value2}, {value3}", {value1: severity.label, value2: magnitude.toFixed(1), value3: observation.textContent}));
    element.title = "";
  });
}

const statusSoundSelectors = {
  background: "backgroundInstrument",
  event_1: "event1Instrument",
  event_2: "event2Instrument",
  event_3: "event3Instrument",
};
const eventKindByVoice = JSON.parse(byId("eventKindByVoiceData").textContent);

function updateSoundChoiceCards(slots) {
  const row = document.querySelector(".map-status");
  let lightningCardsChanged = false;
  for (const [slot, sound] of Object.entries(slots)) {
    const card = row.querySelector(`[data-status-card="${slot}"]`);
    if (card.dataset.sound === sound) continue;
    const option = Array.from(byId(statusSoundSelectors[slot]).options).find(item => item.value === sound);
    card.querySelector('[data-status-field="sound-title"]').textContent =
      option && !option.hasAttribute("data-legacy") ? option.textContent : instrumentLabel(sound);
    card.dataset.sound = sound;
    card.hidden = sound === "none";
    if (slot !== "background") {
      eventCardRenderKeys.delete(card);
      card.dataset.eventKind = eventKindByVoice[sound] || "";
      lightningCardsChanged ||= card.dataset.eventKind === "lightning_flash";
    }
  }
  const hidden = Object.values(slots).every(sound => sound === "none");
  if (row.hidden !== hidden) row.hidden = hidden;
  if (lightningCardsChanged) renderLastEventStatus(displayedLightningEvent);
}

const EVENT_PALETTES = {
  earthquake: ["#765236", "#93643f", "#ad7749", "#c28b59", "#d0a06d"],
  ocean_swell: ["#214c5a", "#286579", "#327f94", "#489aab", "#6ab5bd"],
  tide_turn: ["#244d68", "#2e6685", "#3c80a0", "#579bb7", "#7bb5ca"],
  lightning_flash: ["#79500a", "#9d6a10", "#c58a1b", "#e5aa2b", "#ffd15a"],
  storm_potential: ["#3b4568", "#4c5782", "#606b9d", "#7882b5", "#969dcc"],
  birdsong: ["#355c37", "#467847", "#5a965a", "#75b873", "#99d493"],
  whale_song: ["#204755", "#326579", "#538f9d", "#85b5bb", "#b9d4cc"],
  dolphin_calls: ["#285360", "#3f7b89", "#64a0aa", "#98c5c5", "#c4ded5"],
  waterfall: ["#225d61", "#3f8a86", "#74b8ad", "#b4d8cc", "#dfebe3"],
  frog_calls: ["#365331", "#537544", "#73964e", "#96b765", "#bed58b"],
  default: ["#476352", "#567966", "#679079", "#7ca68d", "#96bba1"],
};

const INSTRUMENT_PALETTES = {
  seismic_bells: ["#4f321f", "#67432a", "#805537", "#9b6945", "#b98258"],
};

function eventColors(event, instrument = "") {
  const kind = String(event?.kind || "default").toLowerCase();
  const voice = String(instrument).toLowerCase();
  const palette = INSTRUMENT_PALETTES[voice] || EVENT_PALETTES[kind] || EVENT_PALETTES.default;
  const magnitude = Math.max(0, Number(event?.traits?.magnitude ?? event?.strength ?? 0));
  const index = Math.min(palette.length - 1, Math.floor(magnitude / 1.5));
  return {kind, primary: palette[index], inner: palette[Math.max(0, index - 1)]};
}

function cueRole(cue) {
  if (cue.role) return cue.role;
  return [...FORECAST_BACKGROUNDS, ...RECORDED_BACKGROUNDS].includes(cue.event?.kind) ? "background" : "event";
}

function animateCapturedEvent(event, instrument = "", role = "event", cueDuration = 3.6, volume = 1, audio = null) {
  const animationVisible = globalThis.backgroundAnimation?.visible?.(role) !== false;
  const recordedBackground = role === "background"
    && RECORDED_BACKGROUNDS.includes(event?.kind) && event.traits?.media_url;
  // Recording visuals start together once playback is ready.
  if (recordedBackground && !audio) return;
  const animationDuration = role === "background"
    ? Math.max(3.6, Number(cueDuration) || 3.6)
    : 3.6;
  // The map pulse follows the recording. Burst only needs a short outer wave.
  const burst = document.documentElement.dataset.backgroundAnimation === "burst";
  const waveDuration = burst ? Math.min(3.6, animationDuration) : animationDuration;
  if (audio || !RECORDED_BACKGROUNDS.includes(event?.kind) || !event.traits?.media_url) {
    animateMapEvent(event, instrument, role, animationDuration, audio);
  }
  // The background animation filter controls color waves around the map.
  if (role === "event" && !animationVisible) return;
  const layer = byId("eventPulseLayer");
  if (!layer) return;
  const longitude = Number(event?.longitude ?? 0);
  const latitude = Number(event?.latitude ?? 0);
  const magnitude = Number(event?.traits?.magnitude ?? 2);
  const visualVolume = Math.max(0, Math.min(1, Number(volume) || 0));
  const baseScale = burst ? Math.max(3, Math.min(5, 3 + magnitude / 3))
    : Math.max(6, Math.min(13, 6 + magnitude));
  const wave = document.createElement("span");
  const colors = eventColors(event, instrument);
  const safeKind = colors.kind.replace(/[^a-z0-9_-]/g, "-");
  wave.className = `event-wave event-wave--${safeKind} event-wave--${role}`;
  wave.dataset.eventKind = colors.kind;
  wave.dataset.cueRole = role;
  wave.style.setProperty("--wave-x", `${Math.max(8, Math.min(92, ((longitude + 180) / 360) * 100))}%`);
  wave.style.setProperty("--wave-y", `${Math.max(12, Math.min(88, ((90 - latitude) / 180) * 100))}%`);
  // Keep muted/quiet cues visible, while making pulse diameter follow slot volume.
  wave.style.setProperty("--wave-scale", String(Math.max(1.5, baseScale * visualVolume)));
  wave.style.setProperty("--wave-color", colors.primary);
  wave.style.setProperty("--wave-inner", colors.inner);
  wave.style.setProperty("--wave-duration", `${waveDuration}s`);
  layer.append(wave);
  if (role === "background" && globalThis.backgroundAnimation?.retain(wave, event)) return;
  if (byId("settingsDialog")?.open && animationVisible) {
    document.body.classList.add("preview-pulse-visible");
  }
  const removeWave = () => {
    wave.remove();
    if (!layer.querySelector(".event-wave:not(.event-wave--paint)")) {
      document.body.classList.remove("preview-pulse-visible");
    }
  };
  if (audio && !burst) {
    syncRecordingAnimation(wave, "--wave-duration", audio, animationDuration, removeWave);
  } else {
    wave.addEventListener("animationend", removeWave, {once: true});
    setTimeout(removeWave, (waveDuration * 1000) + 400);
  }
}

async function updateStatus() {
  try {
    const status = await request("/api/status");
    const historySignature = `${status.history.event_count}:${status.history.latest_timestamp ?? ""}`;
    const historyChanged = observedHistorySignature !== null && observedHistorySignature !== historySignature;
    observedHistorySignature = historySignature;
    const downloadProgress = status.sources?.birdsong_download;
    latestBirdsongDownload = downloadProgress;
    const downloadMessage = birdsongDownloadMessage(downloadProgress);
    const downloadStatus = byId("birdsongDownloadStatus");
    if (downloadStatus) {
      if (downloadStatus.textContent !== downloadMessage) downloadStatus.textContent = downloadMessage;
      downloadStatus.hidden = !downloadMessage;
    }
    if (status.live.instrument_slots) updateSoundChoiceCards(status.live.instrument_slots);
    const background = status.cues.forecast_announcement_event ?? status.cues.latest_background_event;
    updateBackgroundStatus(background, status.sources?.recordings, downloadProgress);
    updateLastEventStatus(status.cues.latest_lightning_event);
    renderLastEventStatus(status.cues.latest_tide_turn_event, "tide_turn");
    updateLastEarthquakeStatus(status.cues.latest_earthquake_event);
    syncRecoveryToasts({
      ...(status.sources?.recovery ? {all_sources: status.sources.recovery} : {}),
      ...(status.sources?.health || {}),
    });
    const continuous = status.live.mode === "continuous";
    const previewingRecording = Date.now() < recordingPreviewUntil;
    const recordingDisabled = recordingKind && status.sources?.[`${recordingKind}_enabled`] === false;
    const selectedBackground = status.live.active_background_instrument
      ?? status.live.background_instrument ?? byId("backgroundInstrument")?.value;
    const selectedDisabled = status.sources?.[`${selectedBackground}_enabled`] === false;
    const replacingWithRecording = RECORDED_BACKGROUNDS.includes(selectedBackground) && !selectedDisabled;
    const playingForecast = !recordingKind && FORECAST_BACKGROUNDS.includes(selectedBackground);
    const backgroundChanged = selectedBackground !== recordingKind && !replacingWithRecording && !playingForecast;
    if (recordingDisabled || selectedDisabled ||
        ((!continuous || !status.live.running || backgroundChanged) && !previewingRecording)) {
      stopRecordingPlayback();
    }
    const active = continuous && status.live.running;
    const cueCount = byId("cueCount");
    const cueText = uiText("{count} cues", {count: status.live.played_count});
    if (cueCount.textContent !== cueText) cueCount.textContent = cueText;
    globalThis.gaiascapesControls?.setPlaying(active, status.live.previous_recording_available,
      status.live.background_instrument === "random", status.live.recent_recordings);
    if (historyChanged) await updateEvents();
  } catch (error) {
    message(error.message, true);
  }
}

async function updateEmittedCues() {
  if (cuePollInFlight || wakeRecoveryInFlight) return;
  cuePollInFlight = true;
  const controller = new AbortController();
  cuePollController = controller;
  let retryDelay = 0;
  try {
    const query = observedCueSequence === null ? "" : `?after=${observedCueSequence}`;
    const payload = await request(`/api/cues${query}`, {signal: controller.signal});
    if (controller.signal.aborted) return;
    const latestRecording = payload.cues.filter(cue => RECORDED_BACKGROUNDS.includes(cue.event?.kind)).at(-1);
    const locationCue = payload.cues.filter((cue) => cueRole(cue) === "background").at(-1);
    const forecast = payload.forecast_announcement;
    if (forecast) updateBackgroundStatus(forecast.event);
    const now = Date.now() / 1000;
    if ((latestRecording || forecast) && !deviceMuted && (deviceListening || localRecordingPlayback)) {
      if (forecast && globalThis.recordingAnnouncements?.enabled()) {
        if (recordingKind) stopRecordingPlayback(1);
        globalThis.recordingAnnouncements.play(forecast, true);
      } else if (latestRecording && (!locationCue || latestRecording === locationCue)
          && latestRecording.sequence !== lastPlayedRecordingSequence) {
        playRecordingCue(latestRecording);
      }
    }
    payload.cues.forEach((cue) => {
      // Webviews may deliver a backlog after being hidden. Old event pulses
      // should not appear together as if they were happening now.
      if (cue.emitted_at && now - cue.emitted_at > Math.max(3.6, Number(cue.duration) || 0)) return;
      const role = cueRole(cue);
      // Keep explicit previews visible while live events update their tiles.
      if (role === "event" && settingsDialog?.open && cue.event?.provider !== "preview") return;
      animateCapturedEvent(
        cue.event, cue.instrument, role, cue.duration, cue.volume ?? 1
      );
    });
    if (locationCue && !forecast) updateBackgroundStatus(locationCue.event);
    const eventCue = payload.cues.filter((cue) => cue.event?.kind === "lightning_flash").at(-1);
    if (eventCue) updateLastEventStatus(eventCue.event);
    const tideCue = payload.cues.filter((cue) => cue.event?.kind === "tide_turn").at(-1);
    if (tideCue) renderLastEventStatus(tideCue.event, "tide_turn");
    const earthquakeCue = payload.cues.filter((cue) => cue.event?.kind === "earthquake").at(-1);
    if (earthquakeCue) updateLastEarthquakeStatus(earthquakeCue.event);
    if (payload.cues.some((cue) => cue.history_updated !== false)) await updateEvents();
    if (!controller.signal.aborted) observedCueSequence = payload.latest_sequence;
  } catch (error) {
    if (!controller.signal.aborted) {
      console.warn("Unable to synchronize emitted cues", error);
      retryDelay = 1000;
    }
  } finally {
    cuePollInFlight = false;
    cuePollController = null;
    setTimeout(updateEmittedCues, retryDelay);
  }
}

async function recoverAfterWake() {
  if (wakeRecoveryInFlight || document.hidden) return;
  wakeRecoveryInFlight = true;
  observedCueSequence = null;
  cuePollController?.abort();
  try {
    if (!deviceMuted && (localRecordingPlayback || deviceListening)) {
      if (pendingRecordingAudio) {
        recordingLoadController?.abort(Object.assign(new Error("Reload recording after wake"), {recordingWake: true}));
      }
      if (!recordingAudio || recordingAudio.ended) lastPlayedRecordingSequence = null;
      const results = await Promise.allSettled([
        recordingNormalizer.recover(),
        deviceListening ? liveAudioPlayer.recover() : Promise.resolve(),
      ]);
      if (!deviceMuted) results.forEach(result => {
        if (result.status === "rejected") message(uiText("Unable to restore audio after wake: {value1}", {value1: result.reason.message}), true);
      });
    }
  } finally {
    wakeRecoveryInFlight = false;
    updateEmittedCues();
    updateStatus();
    updateEvents();
  }
}

async function updateEvents() {
  try {
    const hours = Number(byId("eventList").dataset.historyHours);
    const payload = await request(`/api/events?hours=${encodeURIComponent(hours)}&limit=100`);
    const events = payload.events;
    renderMapHistory(events);
    byId("eventList").innerHTML = events.length ? events.map((event) => {
      const summary = eventSummary(event);
      const place = displayPlace(event.traits.place) || `${event.latitude.toFixed(2)}, ${event.longitude.toFixed(2)}`;
      const instruments = (event.instruments || [event.instrument]).map(instrumentLabel).join(" + ");
      const backgroundForecast = ["ocean_swell", "storm_potential"].includes(event.kind);
      const detail = backgroundForecast
        ? `${instruments} · ${summary.detail}`
        : `${summary.detail} · ${instruments}`;
      return `<div class="event"><span class="magnitude">${escapeHtml(summary.badge)}</span><div><strong>${escapeHtml(place)}</strong><small>${escapeHtml(detail)} · ${event.latitude.toFixed(2)}, ${event.longitude.toFixed(2)}</small></div><time>${escapeHtml(when(event.timestamp))}</time></div>`;
    }).join("") : `<p class="empty">${escapeHtml(uiText("No events in this history window."))}</p>`;
  } catch (error) {
    message(error.message, true);
  }
}

function instrumentLabel(instrument) {
  if (instrument === "random") return uiText("Random");
  if (instrument === "waterfall") return uiText("Waterfall");
  if (MAMMAL_BACKGROUNDS[instrument]) return uiText(MAMMAL_BACKGROUNDS[instrument]);
  if (instrument === "tidal_bell") return uiText("Tidal Tone");
  if (instrument === "seismic_bells") return uiText("Seismic Tone");
  if (instrument === "earthquake") return uiText("Eruptions & Quakes");
  if (instrument === "lightning_glass") return uiText("Lightning R2D2");
  if (instrument === "natural_thunder") return uiText("Thunder");
  if (instrument === "test_tone") return uiText("440 Hz Test Tone");
  if (instrument === "ocean_swell") return uiText("Ocean Swells");
  if (instrument === "storm_potential") return uiText("Storm Outlook");
  if (instrument === "none") return uiText("No instrument");
  return String(instrument || "Unassigned").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function eventSummary(event) {
  const traits = event.traits || {};
  if (RECORDED_BACKGROUNDS.includes(event.kind)) {
    return {badge: uiText("Recording"), detail: traits.title || instrumentLabel(event.kind)};
  }
  const imperial = byId("displayUnits")?.value === "imperial";
  if (event.kind === "ocean_swell") {
    const {height, heightUnit, period} = oceanSwellMeasurements(traits);
    const swell = uiText("{value1}s modeled swell", {value1: period.toFixed(1)});
    return {
      badge: `${height.toFixed(1)}${heightUnit}`,
      detail: [swell, oceanTemperature(traits)].filter(Boolean).join(" · "),
    };
  }
  if (event.kind === "tide_turn") {
    const state = uiText(String(traits.tide_state || "tide").toUpperCase());
    const levelMeters = Number(traits.sea_level_msl_m ?? 0);
    const level = imperial ? levelMeters * 3.28084 : levelMeters;
    const levelUnit = imperial ? "ft" : "m";
    return {badge: state, detail: uiText("{value1}{value2} modeled sea level", {value1: level.toFixed(2), value2: levelUnit})};
  }
  if (event.kind === "storm_potential") {
    const measurements = stormMeasurements(traits);
    const cape = measurements.cape.toLocaleString(uiRegion, {maximumFractionDigits: 0});
    return {
      badge: "CAPE",
      detail: uiText("{value1} {value2} · {value3} {value4} showers · {value5} {value6} gusts", {value1: cape, value2: measurements.capeUnit, value3: measurements.showers.toFixed(2), value4: measurements.showersUnit, value5: measurements.gust.toFixed(0), value6: measurements.gustUnit}),
    };
  }
  if (event.kind === "lightning_flash") {
    const measurements = lightningMeasurements(traits);
    const detail = measurements.area > 0
      ? uiText("{value1} {value2} observed flash area", {value1: measurements.area.toFixed(1), value2: measurements.areaUnit})
      : uiText("observed lightning flash");
    return {badge: uiText("FLASH"), detail};
  }
  return {
    badge: `M${Number(traits.magnitude || 0).toFixed(1)}`,
    detail: imperial
      ? uiText("{value1} mi deep", {value1: (Number(traits.depth_km || 0) * 0.621371).toFixed(1)})
      : uiText("{value1} km deep", {value1: Number(traits.depth_km || 0).toFixed(1)}),
  };
}

function escapeHtml(value) {
  const node = document.createElement("span");
  node.textContent = String(value);
  return node.innerHTML;
}

const listenButton = byId("listenButton");
const listenStatus = byId("listenStatus");
const liveAudioPlayer = new LiveAudioPlayer((state, detail) => {
  if (state === "error") {
    muteDevice();
    listenStatus.textContent = detail;
    listenStatus.classList.add("error");
  } else if (state === "reconnecting") {
    listenStatus.textContent = uiText("Recordings available; reconnecting host audio: {value1}", {value1: detail});
  } else {
    listenStatus.textContent = uiText("Listening on this device");
  }
});

function muteDevice() {
  listeningAttempt += 1;
  deviceListening = false;
  deviceMuted = true;
  liveAudioPlayer.stop();
  // Silence immediately; clean up recording players through their normal path.
  activeRecordingAudio.forEach(audio => audio.setRecordingOutputGain?.(0));
  stopRecordingPlayback(1);
  lastPlayedRecordingSequence = null;
  listenButton.textContent = uiText("Listen on this device");
  listenButton.setAttribute("aria-pressed", "false");
  listenStatus.textContent = uiText("Muted on this device");
}

async function listenOnDevice() {
  const attempt = ++listeningAttempt;
  deviceListening = true;
  deviceMuted = false;
  listenButton.textContent = uiText("Mute this device");
  listenButton.setAttribute("aria-pressed", "true");
  listenStatus.textContent = uiText("Connecting to host audio…");
  listenStatus.classList.remove("error");
  try {
    // Treat explicit listening as media playback, including in iPhone Silent Mode.
    if (navigator.audioSession) navigator.audioSession.type = "playback";
    // Unlock both contexts synchronously within the original tap on iPhone.
    await Promise.all([recordingNormalizer.resume(), liveAudioPlayer.unlock()]);
    if (attempt !== listeningAttempt) return;
    const availability = await request("/api/audio/status");
    if (attempt !== listeningAttempt) return;
    if (availability.enabled) {
      try {
        await liveAudioPlayer.start();
      } catch (error) {
        // Synthesized audio is optional; recordings use their own audio context.
        listenStatus.textContent = uiText("Recordings available; reconnecting host audio: {value1}", {value1: error.message});
      }
    } else {
      listenStatus.textContent = uiText("Listening to recordings; host synthesized audio is disabled.");
    }
    if (attempt !== listeningAttempt) return;
    const current = await request("/api/cues");
    if (attempt !== listeningAttempt) return;
    if (current.forecast_announcement && globalThis.recordingAnnouncements?.enabled()) {
      globalThis.recordingAnnouncements.play(current.forecast_announcement, true);
      return;
    }
    const cue = current.cues.filter(cue => RECORDED_BACKGROUNDS.includes(cue.event?.kind)).at(-1);
    if (cue && cue.sequence !== lastPlayedRecordingSequence) await playRecordingCue(cue);
  } catch (error) {
    if (attempt !== listeningAttempt) return;
    muteDevice();
    listenStatus.textContent = error.message;
    listenStatus.classList.add("error");
  }
}

listenButton.addEventListener("click", () => {
  if (deviceListening) muteDevice();
  else listenOnDevice();
});
window.addEventListener("pagehide", () => {
  // A cached page can return on wake/navigation; preserve the user's intent.
  liveAudioPlayer.disconnect();
  stopRecordingPlayback(1);
});
window.addEventListener("pageshow", recoverAfterWake);
window.addEventListener("focus", recoverAfterWake);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) recoverAfterWake();
});
let lastWakeCheck = Date.now();
setInterval(() => {
  const now = Date.now();
  const interrupted = now - lastWakeCheck > 15000;
  lastWakeCheck = now;
  if (interrupted) recoverAfterWake();
}, 5000);

async function startPlayback(recordingStep = null, mediaUrl = null) {
  try {
    const background = byId("backgroundInstrument")?.value;
    if (!deviceMuted && (localRecordingPlayback || deviceListening)
        && (recordingStep || background === "random" || RECORDED_BACKGROUNDS.includes(background)
          || globalThis.recordingAnnouncements?.enabled())) {
      await recordingNormalizer.resume();
    }
    const endpoint = mediaUrl ? "/api/recordings/recent/play"
      : recordingStep ? `/api/recordings/${recordingStep}-image?play=true` : "/api/live/start";
    if (recordingStep) stopRecordingPlayback();
    await request(endpoint, {method: "POST", body: mediaUrl ? JSON.stringify({media_url: mediaUrl}) : "{}"});
    if (recordingStep === "previous") message(uiText("Playing previous recording."));
    else if (recordingStep === "next") message(uiText(background === "random" ? "Playing next sound." : "Playing next recording."));
    else if (recordingStep === "recent") message(uiText("Replaying recording."));
    else message(uiText("Continuous environmental sound is running with the selected global background."));
    await updateStatus();
    return true;
  } catch (error) {
    message(error.message, true);
    globalThis.gaiascapesControls?.showError(error.message);
    return false;
  }
}

async function stopPlayback() {
  try {
    await request("/api/live/stop", {method: "POST", body: "{}"});
    stopRecordingPlayback(1);
    message(uiText("Continuous environmental sound paused."));
    await updateStatus();
    return true;
  } catch (error) {
    message(error.message, true);
    globalThis.gaiascapesControls?.showError(error.message);
    return false;
  }
}
const worldMap = byId("worldMap");
const weatherOverlay = worldMap && globalThis.createMapWeather({
  layer: byId("mapWeatherLayer"), credit: byId("mapWeatherCredit"),
  incoming: byId("mapWeatherIncoming"), outgoing: byId("mapWeatherOutgoing"), reveal: byId("mapWeatherReveal"),
  windTrails: globalThis.createMapWindTrails(byId("mapWindTrails"), projectCoordinates),
  status: byId("mapWeatherStatus"), selector: byId("weatherOverlay"),
  source: byId("mapWeatherSource"), lightningLayer: byId("mapWeatherLightning"),
  scale: byId("mapWeatherScale"), scaleLow: byId("mapWeatherScaleLow"), scaleHigh: byId("mapWeatherScaleHigh"),
  createSvg: createSvgElement, project: projectCoordinates, imperial: usesImperialUnits,
  inverseProject: inverseProjectCoordinates, projectOffset: projectMapOffset,
  text: uiText,
});
if (worldMap) {
  renderMapProjection();
  renderMapGrid();
  const magnifier = globalThis.createMapMagnifier({
    dialog: byId("mapMagnifier"),
    worldMap,
    svg: createSvgElement,
  });
  const formatCoordinates = ({latitude, longitude}) =>
    `${formatDegrees(latitude, 2, "N", "S")} · ${formatDegrees(longitude, 2, "E", "W")}`;
  const mapPointAtPointer = (event) => {
    const transform = worldMap.getScreenCTM();
    if (!transform) return null;
    const point = worldMap.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    const position = point.matrixTransform(transform.inverse());
    return mapContainsPoint(position.x, position.y) ? position : null;
  };
  const markerCoordinates = (marker) => ({
    latitude: Number(marker.dataset.mapLatitude), longitude: Number(marker.dataset.mapLongitude),
  });
  const nearestMarker = ({x, y}) => {
    let nearest = null;
    let nearestDistance = Infinity;
    for (const marker of worldMap.querySelectorAll("[data-map-latitude]")) {
      const distance = Math.hypot(x - marker.cx.baseVal.value, y - marker.cy.baseVal.value);
      if (distance <= marker.r.baseVal.value && distance <= nearestDistance) {
        nearest = marker;
        nearestDistance = distance;
      }
    }
    return nearest;
  };
  const openMagnifier = (coordinates) => magnifier.open(coordinates, formatCoordinates(coordinates));
  let releasedPointer;
  worldMap.addEventListener("pointermove", (event) => {
    const point = mapPointAtPointer(event);
    byId("mapCoordinateReadout").textContent = point
      ? formatCoordinates(inverseProjectCoordinates(point.x, point.y)) : uiText("Outside mapped coordinates");
  });
  worldMap.addEventListener("pointerleave", () => { byId("mapCoordinateReadout").textContent = uiText("Click or tap the map to zoom in"); });
  worldMap.addEventListener("pointerup", (event) => { releasedPointer = event; });
  worldMap.addEventListener("click", (event) => {
    // Some browsers round click positions to whole pixels, which can put a
    // click just outside the world map outline. Pointer positions retain precision.
    const pointer = releasedPointer && Math.abs(releasedPointer.clientX - event.clientX) < 1
      && Math.abs(releasedPointer.clientY - event.clientY) < 1 ? releasedPointer : event;
    releasedPointer = null;
    const point = mapPointAtPointer(pointer);
    if (!point) return;
    const marker = nearestMarker(point);
    openMagnifier(marker ? markerCoordinates(marker) : inverseProjectCoordinates(point.x, point.y));
  });
  worldMap.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    const marker = worldMap.querySelector("#mapPulseLayer > :last-child [data-map-latitude]")
      || worldMap.querySelector("#mapHistoryLayer > [data-map-latitude]:last-child")
      || worldMap.querySelector("#mapBackgroundLayer [data-map-latitude]");
    openMagnifier(marker ? markerCoordinates(marker) : {latitude: 0, longitude: mapCenterLongitude});
  });
}

let settingsToastTimer = null;

// Keep dialog feedback visible for five seconds after the latest result.
function showSettingsToast(text, failed = false) {
  const stack = byId("settingsToasts");
  clearTimeout(settingsToastTimer);
  const toast = document.createElement("button");
  toast.type = "button";
  toast.className = `dialog-toast${failed ? " dialog-toast--error" : ""}`;
  toast.textContent = failed ? uiText("Error: {message}", {message: text}) : text;
  toast.setAttribute("aria-label", uiText("{message} Click to dismiss.", {message: toast.textContent}));
  toast.addEventListener("click", () => {
    clearTimeout(settingsToastTimer);
    toast.remove();
  }, {once: true});
  stack.replaceChildren(toast);
  settingsToastTimer = setTimeout(() => toast.remove(), 5000);
}

const settingsDialog = byId("settingsDialog");
const settingsForm = byId("settingsForm");
// A function scope keeps Settings closures consistent across older WebKit engines.
function initializeSettings() {
  if (!settingsDialog || !settingsForm) return;
  const tabs = Array.from(settingsDialog.querySelectorAll("[data-settings-pane]"));
  const panes = Array.from(settingsDialog.querySelectorAll("[data-pane]"));
  let activePane = "sources";
  let locationEditorDirty = true;
  let locationEditorFrame = null;
  const recordingCountFields = settingsDialog.querySelectorAll("[data-source-recording-count]");
  const announcementVoice = byId("announcementVoice");
  const announcementVariant = byId("announcementVariant");
  const announcementsEnabled = byId("announcementsEnabled");
  let lastAnnouncementVariant = announcementVariant.dataset.variant;
  const dialectOptions = Array.from(announcementVoice.options, option => ({
    option, label: option.textContent,
  }));
  let macosSayDialects = {};
  function showMacosSayDialects() {
    const supported = macosSayDialects[announcementVariant.value] || [];
    for (const {option, label} of dialectOptions) {
      const available = supported.includes(option.value);
      option.classList.toggle("macos-say-available", available);
      option.textContent = available ? `${label} · macOS say` : label;
    }
    announcementVoice.classList.toggle("macos-say-available", supported.includes(announcementVoice.value));
  }
  announcementVariant.addEventListener("change", () => {
    announcementsEnabled.checked = announcementVariant.value !== "none";
    if (announcementsEnabled.checked) lastAnnouncementVariant = announcementVariant.value;
    showMacosSayDialects();
  });
  announcementsEnabled.addEventListener("change", () => {
    announcementVariant.value = announcementsEnabled.checked ? lastAnnouncementVariant : "none";
    announcementVariant.dispatchEvent(new Event("change", {bubbles: true}));
  });
  announcementVoice.addEventListener("change", showMacosSayDialects);

  async function refreshMacosSayDialects() {
    try {
      macosSayDialects = await request("/api/settings/macos-say-dialects");
    } catch (error) {
      macosSayDialects = {};
      showSettingsToast(error.message, true);
    }
    showMacosSayDialects();
  }

  let recordingCounts = {};
  let recordingCountsRequest = 0;
  let nearbyCounts = null;
  let nearbySearchStatus = "";
  let savedBirdsongProvider = byId("birdsongProvider").value;
  const nearbyProviders = new Set(["wikimedia_commons_nearby", "xeno_canto_nearby"]);
  const xenoCantoProviders = new Set(["xeno_canto", "xeno_canto_nearby"]);
  function showRecordingCounts() {
    const nearbyStatus = byId("birdsongNearbyStatus");
    const provider = byId("birdsongProvider").value;
    const shownNearbyCounts = provider === savedBirdsongProvider ? nearbyCounts : null;
    nearbyStatus.hidden = !nearbyProviders.has(provider);
    nearbyStatus.textContent = shownNearbyCounts
      ? uiText("{species} species · {recordings} recordings within 250 km", {
        species: shownNearbyCounts.species.toLocaleString(uiRegion),
        recordings: shownNearbyCounts.recordings.toLocaleString(uiRegion),
      })
      : (provider === savedBirdsongProvider && nearbySearchStatus)
        || uiText("Search within 250 km of the host or a pin in Sound locations.");

    recordingCountFields.forEach((field) => {
      const kind = field.dataset.sourceRecordingCount;
      const source = kind === "birdsong" ? {
        xeno_canto: "xeno_canto_birdsong",
        wikimedia_commons: "commons_birdsong",
        wikimedia_commons_nearby: "nearby_birdsong",
        xeno_canto_nearby: "nearby_birdsong",
      }[provider] : kind;
      const cached = source === "xeno_canto_birdsong" || source === "frog_calls";
      const nativeCount = source === "nearby_birdsong" ? shownNearbyCounts?.recordings : recordingCounts[source];
      const additions = recordingCounts.user_recordings?.[kind] || 0;
      const count = nativeCount == null && !additions ? null : (nativeCount ?? 0) + additions;
      field.textContent = count == null ? "—" : count.toLocaleString(uiRegion);
      if (nativeCount != null && cached) field.textContent = uiText("{count} known", {count: field.textContent});
      field.title = count == null
        ? (cached ? uiText("No cached recording searches for these regions") : uiText("Recording count unavailable"))
        : (cached && nativeCount != null ? uiText("Cached recording matches and user additions") : uiText("{value1} {value2} in the selected catalog", {value1: count, value2: count === 1 ? uiText("recording") : uiText("recordings")}));
    });
  }
  async function refreshRecordingCounts() {
    const requestId = ++recordingCountsRequest;
    try {
      const counts = await request("/api/settings/recording-counts", {cache: "no-store"});
      if (requestId !== recordingCountsRequest) return;
      recordingCounts = counts;
      showRecordingCounts();
    } catch (error) {
      if (requestId !== recordingCountsRequest) return;
      recordingCountFields.forEach((field) => { field.title = error.message; });
    }
  }
  let nearbyCountsRequest = 0;
  async function refreshNearbyCounts() {
    const requestId = ++nearbyCountsRequest;
    nearbyCounts = null;
    nearbySearchStatus = "";
    if (!nearbyProviders.has(savedBirdsongProvider) || !byId("sourceBirdsong").checked) {
      showRecordingCounts();
      return;
    }
    nearbySearchStatus = savedBirdsongProvider === "xeno_canto_nearby"
      ? uiText("Searching Xeno-canto for nearby birdsong…")
      : uiText("Searching Commons for nearby birdsong…");
    showRecordingCounts();
    try {
      const payload = await request("/api/settings/birdsong-nearby", {cache: "no-store"});
      if (requestId !== nearbyCountsRequest) return;
      nearbyCounts = payload.counts;
      nearbySearchStatus = uiText("Choose a pin in Sound locations or enable the approximate host location.");
    } catch (error) {
      if (requestId !== nearbyCountsRequest) return;
      nearbySearchStatus = error.message;
    }
    showRecordingCounts();
  }
  document.addEventListener("user-recordings-changed", refreshRecordingCounts);
  const locationDataElement = byId("forecastLocationData");
  const parsedLocationData = locationDataElement
    ? JSON.parse(locationDataElement.textContent)
    : {current: {}, defaults: {}};
  const cloneCatalog = (catalog) => (catalog || []).map((location) => ({...location}));
  const forecastLocationCatalogs = {
    birdsong: cloneCatalog(parsedLocationData.current.birdsong),
    ocean_swell: cloneCatalog(parsedLocationData.current.ocean_swell),
    storm_outlook: cloneCatalog(parsedLocationData.current.storm_outlook),
  };
  const defaultForecastLocationCatalogs = {
    birdsong: cloneCatalog(parsedLocationData.defaults.birdsong),
    ocean_swell: cloneCatalog(parsedLocationData.defaults.ocean_swell),
    storm_outlook: cloneCatalog(parsedLocationData.defaults.storm_outlook),
  };
  let nearbyBirdsongPin = parsedLocationData.current.birdsong_nearby || null;
  let activeForecastCatalog = "ocean_swell";
  let selectedForecastLocation = 0;
  const locationCollator = new Intl.Collator(undefined, {sensitivity: "base", numeric: true});

  const hostLatitude = byId("systemLocationLatitude");
  const hostLongitude = byId("systemLocationLongitude");
  const geoIPEnabled = byId("systemLocationEnabled");
  let geoIPLocation = geoIPEnabled.checked ? parsedLocationData.current.birdsong_nearby_host : null;

  function showGeoIPCoordinates() {
    hostLatitude.value = geoIPLocation?.latitude ?? "";
    hostLongitude.value = geoIPLocation?.longitude ?? "";
  }

  window.addEventListener("systemlocationchange", ({detail}) => {
    if (geoIPEnabled.checked) {
      geoIPLocation = detail.location?.provider === "manual" ? null : detail.location;
      showGeoIPCoordinates();
    }
    if (!detail.sound_locations) {
      invalidateForecastLocationEditor();
      return;
    }
    for (const kind of ["birdsong", "storm_outlook"]) {
      forecastLocationCatalogs[kind] = cloneCatalog(detail.sound_locations[kind]);
      defaultForecastLocationCatalogs[kind] = cloneCatalog(detail.default_sound_locations[kind]);
    }
    invalidateForecastLocationEditor();
  });

  function birdsongLocationsReadOnly() {
    return activeForecastCatalog === "birdsong" && byId("birdsongProvider").value === "wikimedia_commons";
  }

  function editingNearbyBirdsong() {
    return activeForecastCatalog === "birdsong" && nearbyProviders.has(byId("birdsongProvider").value);
  }

  function nearbyBirdsongEdited(location) {
    if (editingNearbyBirdsong()) nearbyBirdsongPin = {...location};
  }

  function manualHostCoordinates() {
    if (geoIPEnabled.checked) return null;
    const latitude = hostLatitude.valueAsNumber;
    const longitude = hostLongitude.valueAsNumber;
    return Number.isFinite(latitude) && Number.isFinite(longitude) && Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180
      ? {latitude, longitude} : null;
  }

  for (const field of [hostLatitude, hostLongitude]) {
    field.addEventListener("change", invalidateForecastLocationEditor);
  }
  geoIPEnabled.addEventListener("change", () => {
    for (const field of [hostLatitude, hostLongitude]) {
      field.readOnly = geoIPEnabled.checked;
      field.value = "";
    }
    if (geoIPEnabled.checked) showGeoIPCoordinates();
    invalidateForecastLocationEditor();
  });

  function selectedLocationCatalog() {
    if (editingNearbyBirdsong()) {
      const manual = manualHostCoordinates();
      const host = manual ? {...manual, name: movedForecastLocationName(manual.latitude, manual.longitude)}
        : (geoIPEnabled.checked ? geoIPLocation : null);
      const center = nearbyBirdsongPin || host;
      return center ? [{...center}] : [];
    }
    return birdsongLocationsReadOnly()
      ? parsedLocationData.current.commons_birdsong
      : forecastLocationCatalogs[activeForecastCatalog];
  }

  function forecastCatalogLabel() {
    return {ocean_swell: uiText("Ocean Swells"), storm_outlook: uiText("Storm Outlook"), birdsong: uiText("Birdsong"), frog_calls: uiText("Frog Calls"), whale_song: uiText("Whale Song"), dolphin_calls: uiText("Dolphin Calls")}[activeForecastCatalog];
  }

  function movedForecastLocationName(latitude, longitude) {
    const latitudeText = `${Math.abs(latitude).toFixed(2)}°${latitude >= 0 ? "N" : "S"}`;
    const longitudeText = `${Math.abs(longitude).toFixed(2)}°${longitude >= 0 ? "E" : "W"}`;
    return `${latitudeText}, ${longitudeText}`;
  }

  function updateForecastMarker(marker, location, index) {
    const position = projectCoordinates(location.longitude, location.latitude);
    const [circle, label, title] = marker.children;
    circle.setAttribute("cx", position.x);
    circle.setAttribute("cy", position.y);
    label.setAttribute("x", position.x);
    label.setAttribute("y", position.y + 4);
    const name = displayPlace(location.name);
    marker.setAttribute("aria-label", uiText("Location {number}: {name}", {number: index + 1, name}));
    title.textContent = `${name} · ${Number(location.latitude).toFixed(2)}, ${Number(location.longitude).toFixed(2)}`;
  }

  function updateEditedForecastMarker(location, index) {
    const marker = byId("forecastLocationMarkerLayer")?.children[index];
    if (marker) updateForecastMarker(marker, location, index);
  }

  function selectForecastLocation(index) {
    if (selectedForecastLocation === index) return;
    for (const [location, selected] of [[selectedForecastLocation, false], [index, true]]) {
      byId("forecastLocationList")?.querySelector(`[data-location-row="${location}"]`)?.classList.toggle("is-selected", selected);
      byId("forecastLocationMarkerLayer")?.children[location]?.classList.toggle("is-selected", selected);
    }
    selectedForecastLocation = index;
    updateForecastLocationReadout();
  }

  function renderForecastMarkers() {
    const layer = byId("forecastLocationMarkerLayer");
    if (!layer) return;
    const markers = document.createDocumentFragment();
    selectedLocationCatalog().forEach((location, index) => {
      const marker = createSvgElement("g", {
        class: `forecast-location-marker${index === selectedForecastLocation ? " is-selected" : ""}`,
        "data-location-marker": index,
        role: "button",
        tabindex: "0",
      });
      const circle = createSvgElement("circle", {r: 13});
      const label = createSvgElement("text", {"text-anchor": "middle"});
      label.textContent = String(index + 1);
      const title = createSvgElement("title");
      marker.append(circle, label, title);
      updateForecastMarker(marker, location, index);
      marker.addEventListener("click", (event) => {
        event.stopPropagation();
        selectForecastLocation(index);
      });
      marker.addEventListener("keydown", (event) => {
        if (!["Enter", " "].includes(event.key)) return;
        event.preventDefault();
        selectForecastLocation(index);
      });
      markers.append(marker);
    });
    layer.replaceChildren(markers);
  }

  function coordinateInput(label, value, minimum, maximum, onChange) {
    const wrapper = document.createElement("label");
    wrapper.className = "forecast-coordinate-input";
    const caption = document.createElement("span");
    caption.textContent = uiLocale.language && uiLocale.language !== "en"
      ? uiText(label === "Lat" ? "Latitude" : "Longitude") : label;
    const input = document.createElement("input");
    input.type = "number";
    input.min = String(minimum);
    input.max = String(maximum);
    input.step = "0.01";
    input.value = Number(value).toFixed(2);
    input.addEventListener("change", () => {
      const parsed = Number(input.value);
      if (!Number.isFinite(parsed)) {
        input.value = Number(value).toFixed(2);
        return;
      }
      const normalized = Math.max(minimum, Math.min(maximum, parsed));
      value = normalized;
      input.value = normalized.toFixed(2);
      onChange(normalized);
    });
    wrapper.append(caption, input);
    return wrapper;
  }

  function renderForecastLocationList() {
    const list = byId("forecastLocationList");
    if (!list) return;
    const rows = document.createDocumentFragment();
    const sortedLocations = selectedLocationCatalog()
      .map((location, index) => ({location, index}))
      .sort((left, right) => locationCollator.compare(left.location.name, right.location.name));
    sortedLocations.forEach(({location, index}) => {
      const row = document.createElement("div");
      row.className = `forecast-location-row${index === selectedForecastLocation ? " is-selected" : ""}`;
      row.dataset.locationRow = index;
      const selector = document.createElement("button");
      selector.type = "button";
      selector.className = "forecast-location-number";
      selector.textContent = String(index + 1);
      selector.setAttribute("aria-label", uiText("Select location {number}", {number: index + 1}));
      selector.addEventListener("click", () => selectForecastLocation(index));
      const fields = document.createElement("div");
      fields.className = "forecast-location-fields";
      const coordinates = document.createElement("div");
      coordinates.className = "forecast-location-coordinates";
      coordinates.append(
        coordinateInput("Lat", location.latitude, -90, 90, (value) => {
          location.latitude = value;
          nearbyBirdsongEdited(location);
          updateEditedForecastMarker(location, index);
        }),
        coordinateInput("Lon", location.longitude, -180, 180, (value) => {
          location.longitude = value;
          nearbyBirdsongEdited(location);
          updateEditedForecastMarker(location, index);
        }),
      );
      const nameField = document.createElement("label");
      nameField.className = "forecast-location-name";
      const nameLabel = document.createElement("span");
      nameLabel.textContent = uiText("Name");
      const name = document.createElement("input");
      name.type = "text";
      name.maxLength = 80;
      name.value = birdsongLocationsReadOnly() ? displayPlace(location.name) : location.name;
      name.setAttribute("aria-label", uiText("Location {number} name", {number: index + 1}));
      name.addEventListener("focus", () => selectForecastLocation(index));
      name.addEventListener("input", () => {
        location.name = name.value;
        nearbyBirdsongEdited(location);
        updateEditedForecastMarker(location, index);
      });
      name.addEventListener("change", renderForecastLocationList);
      nameField.append(nameLabel, name);
      fields.append(nameField, coordinates);
      fields.querySelectorAll("input").forEach((input) => { input.readOnly = birdsongLocationsReadOnly(); });
      row.append(selector, fields);
      rows.append(row);
    });
    list.replaceChildren(rows);
  }

  function updateForecastLocationReadout() {
    if (editingNearbyBirdsong()) {
      byId("forecastLocationReadout").textContent = nearbyBirdsongPin
        ? (byId("birdsongProvider").value === "xeno_canto_nearby"
          ? uiText("Searches within 250 km of the pin. Click the map to move it.")
          : uiText("Searches within 250 km of the pin. Add a nearby city or region to its name to help find recordings."))
        : uiText("Uses the host location when available. Click the map to set a 250 km search center.");
      return;
    }
    byId("forecastLocationReadout").textContent = birdsongLocationsReadOnly()
      ? uiText("Commons uses curated locations. Select Xeno-canto in Sound Sources to edit regions.")
      : [
        uiText("Location {number} selected. Click the map to move it.", {number: selectedForecastLocation + 1}),
        RECORDED_BACKGROUNDS.includes(activeForecastCatalog)
          ? uiText("{source} searches within 100 km.", {source: forecastCatalogLabel()}) : "",
      ].filter(Boolean).join(" ");
  }

  function renderForecastLocationEditor() {
    locationEditorDirty = false;
    const catalog = selectedLocationCatalog();
    if (selectedForecastLocation >= catalog.length) selectedForecastLocation = 0;
    settingsDialog.querySelectorAll("[data-location-catalog]").forEach((button) => {
      button.classList.toggle("is-active", button.dataset.locationCatalog === activeForecastCatalog);
    });
    byId("forecastLocationCount").textContent = editingNearbyBirdsong()
      ? uiText("{value1} / 1 location", {value1: catalog.length})
      : uiText("{value1} / 19 locations", {value1: catalog.length});
    byId("restoreForecastLocations").disabled = birdsongLocationsReadOnly();
    updateForecastLocationReadout();
    renderForecastMarkers();
    renderForecastLocationList();
  }

  function invalidateForecastLocationEditor() {
    locationEditorDirty = true;
    if (settingsDialog.open && activePane === "locations") renderForecastLocationEditor();
  }

  function showForecastLocationEditor() {
    if (!locationEditorDirty || locationEditorFrame !== null) return;
    // Let WebKit paint the new selection before building the location controls.
    locationEditorFrame = requestAnimationFrame(() => {
      locationEditorFrame = requestAnimationFrame(() => {
        locationEditorFrame = null;
        if (settingsDialog.open && activePane === "locations" && locationEditorDirty) {
          renderForecastLocationEditor();
        }
      });
    });
  }

  function updateMapDisplay() {
    const markers = Array.from(document.querySelectorAll(
      "#mapHistoryLayer circle, #mapBackgroundLayer circle, #mapPulseLayer circle, #mapSystemLocationLayer circle"
    )).map((marker) => ({
      marker,
      coordinates: inverseProjectCoordinates(Number(marker.getAttribute("cx")), Number(marker.getAttribute("cy"))),
    }));
    mapProjection = byId("mapProjection").value;
    mapCenterLongitude = Number(byId("mapCenterLongitude").value);
    markers.forEach(({marker, coordinates}) => {
      const position = projectCoordinates(coordinates.longitude, coordinates.latitude);
      marker.setAttribute("cx", position.x);
      marker.setAttribute("cy", position.y);
    });
    document.querySelectorAll("[data-map-terrain]").forEach((terrain) => {
      terrain.setAttribute("href", `/static/world-terrain-${mapProjection}${mapCenterLongitude ? `-${mapCenterLongitude}` : ""}.png`);
    });
    byId("worldMapDescription").textContent = uiText("{projection} projection with land cover, mountain relief, ocean depth shading, latitude and longitude grid, approximate system location, recent environmental locations, and animated sound cues.", {projection: mapProjection === "eckert_iv" ? "Eckert IV" : "Robinson"});
    byId("mapCoordinateReadout").textContent = uiText("Click or tap the map to zoom in");
    renderMapProjection();
    renderMapGrid();
    weatherOverlay.render();
    invalidateForecastLocationEditor();
  }
  byId("mapProjection").addEventListener("change", updateMapDisplay);
  byId("mapCenterLongitude").addEventListener("change", updateMapDisplay);

  const forecastLocationMap = byId("forecastLocationMap");
  if (forecastLocationMap) {
    const boundary = mapProjectionBoundary();
    byId("forecastMapClipPath").setAttribute("d", boundary);
    byId("forecastMapOceanPath").setAttribute("d", boundary);
    forecastLocationMap.addEventListener("click", (event) => {
      if (birdsongLocationsReadOnly()) return;
      const point = forecastLocationMap.createSVGPoint();
      point.x = event.clientX;
      point.y = event.clientY;
      const mapPoint = point.matrixTransform(forecastLocationMap.getScreenCTM().inverse());
      if (!mapContainsPoint(mapPoint.x, mapPoint.y)) return;
      const coordinates = inverseProjectCoordinates(mapPoint.x, mapPoint.y);
      const location = editingNearbyBirdsong() ? {} : selectedLocationCatalog()[selectedForecastLocation];
      location.latitude = Number(coordinates.latitude.toFixed(4));
      location.longitude = Number(coordinates.longitude.toFixed(4));
      location.name = movedForecastLocationName(
        location.latitude, location.longitude
      );
      nearbyBirdsongEdited(location);
      if (editingNearbyBirdsong()) {
        renderForecastLocationEditor();
        return;
      }
      updateEditedForecastMarker(location, selectedForecastLocation);
      renderForecastLocationList();
      byId("forecastLocationReadout").textContent = uiText("Moved location {number} to {latitude}, {longitude}.", {
        number: selectedForecastLocation + 1,
        latitude: formatDegrees(location.latitude, 2, "N", "S"),
        longitude: formatDegrees(location.longitude, 2, "E", "W"),
      });
    });
  }
  settingsDialog.querySelectorAll("[data-location-catalog]").forEach((button) => {
    button.addEventListener("click", () => {
      if (activeForecastCatalog === button.dataset.locationCatalog && !locationEditorDirty) {
        selectForecastLocation(0);
        return;
      }
      activeForecastCatalog = button.dataset.locationCatalog;
      selectedForecastLocation = 0;
      renderForecastLocationEditor();
    });
  });
  byId("restoreForecastLocations")?.addEventListener("click", () => {
    if (editingNearbyBirdsong()) {
      nearbyBirdsongPin = null;
    } else {
      forecastLocationCatalogs[activeForecastCatalog] = cloneCatalog(defaultForecastLocationCatalogs[activeForecastCatalog]);
    }
    selectedForecastLocation = 0;
    renderForecastLocationEditor();
    showSettingsToast(uiText("{value1} defaults restored. Save settings to apply.", {value1: forecastCatalogLabel()}));
  });

  function activatePane(name, focusTab = false) {
    const nextTab = tabs.find((tab) => tab.dataset.settingsPane === name);
    if (name !== activePane) {
      const previousTab = tabs.find((tab) => tab.dataset.settingsPane === activePane);
      const previousPane = panes.find((pane) => pane.dataset.pane === activePane);
      const nextPane = panes.find((pane) => pane.dataset.pane === name);
      previousTab.classList.remove("is-active");
      previousTab.setAttribute("aria-selected", "false");
      previousPane.classList.remove("is-active");
      previousPane.hidden = true;
      nextTab.classList.add("is-active");
      nextTab.setAttribute("aria-selected", "true");
      nextPane.classList.add("is-active");
      nextPane.hidden = false;
      activePane = name;
    }
    if (focusTab) nextTab.focus();
    if (name === "locations") showForecastLocationEditor();
    if (name === "instruments") refreshMacosSayDialects();
  }

  function openSettings() {
    if (typeof settingsDialog.showModal === "function") {
      settingsDialog.showModal();
    } else {
      settingsDialog.setAttribute("open", "");
      settingsDialog.setAttribute("aria-modal", "true");
    }
    document.body.classList.add("modal-open", "settings-effects-paused");
    globalThis.murmuration?.setPaused?.(true);
    activatePane("sources");
    refreshRecordingCounts();
    refreshNearbyCounts();
  }

  function closeSettings() {
    if (typeof settingsDialog.close === "function") settingsDialog.close();
    else settingsDialog.removeAttribute("open");
    document.body.classList.remove("modal-open", "preview-pulse-visible");
    // Let the first frame without the dialog paint before resuming the effects.
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (!settingsDialog.open) {
        document.body.classList.remove("settings-effects-paused");
        globalThis.murmuration?.setPaused?.(false);
      }
    }));
  }

  document.querySelectorAll("[data-open-settings]").forEach((button) => button.addEventListener("click", openSettings));
  settingsDialog.querySelectorAll("[data-close-settings]").forEach((button) => button.addEventListener("click", closeSettings));
  tabs.forEach((tab, index) => {
    const name = tab.dataset.settingsPane;
    const pane = panes.find((item) => item.dataset.pane === name);
    tab.id = `settings-tab-${name}`;
    tab.setAttribute("aria-selected", String(name === activePane));
    tab.setAttribute("aria-controls", `settings-pane-${name}`);
    pane.id = `settings-pane-${name}`;
    pane.setAttribute("role", "tabpanel");
    pane.setAttribute("aria-labelledby", tab.id);
    tab.addEventListener("click", () => activatePane(name));
    tab.addEventListener("keydown", (event) => {
      if (!['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      const forward = event.key === 'ArrowDown' || event.key === 'ArrowRight';
      const next = (index + (forward ? 1 : -1) + tabs.length) % tabs.length;
      activatePane(tabs[next].dataset.settingsPane, true);
    });
  });
  settingsDialog.addEventListener("cancel", (event) => { event.preventDefault(); closeSettings(); });
  settingsDialog.addEventListener("click", (event) => {
    if (event.target !== settingsDialog) return;
    const rect = settingsDialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeSettings();
  });
  settingsDialog.querySelectorAll("[data-sound-picker]").forEach((picker) => {
    const select = byId(picker.dataset.select);
    const track = picker.querySelector(".sound-track");
    const options = Array.from(select.options);
    const position = picker.querySelector(".sound-position");
    const direction = document.documentElement.dir === "rtl" ? -1 : 1;
    let scrollTimer;
    const cards = options.map((option) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "sound-choice";
      card.setAttribute("role", "radio");
      card.setAttribute("aria-label", option.textContent);
      if (picker.hasAttribute("data-text-only")) {
        card.classList.add("sound-choice--text");
      } else {
        const art = document.createElement("img");
        const artwork = option.hasAttribute("data-legacy") ? "none" : option.value;
        art.src = `/static/${picker.dataset.artPrefix || "sound"}-${artwork}.svg`;
        art.alt = "";
        art.width = 512;
        art.height = 512;
        card.append(art);
      }
      const caption = document.createElement("span");
      caption.textContent = option.textContent;
      card.append(caption);
      track.append(card);
      card.addEventListener("click", () => choose(options.indexOf(option), false));
      return card;
    });
    const render = () => {
      cards.forEach((card, index) => {
        const selected = index === select.selectedIndex;
        card.setAttribute("aria-checked", String(selected));
        card.tabIndex = selected ? 0 : -1;
      });
      position.textContent = `${select.selectedIndex + 1} / ${options.length}`;
    };
    const align = () => { track.scrollLeft = direction * select.selectedIndex * track.clientWidth; };
    const choose = (index, focus) => {
      select.selectedIndex = (index + options.length) % options.length;
      // Keep an existing retired sound until the user explicitly replaces it.
      if (!options[select.selectedIndex].hasAttribute("data-legacy")) {
        const legacyIndex = options.findIndex((option) => option.hasAttribute("data-legacy"));
        if (legacyIndex !== -1) {
          cards.splice(legacyIndex, 1)[0].remove();
          options.splice(legacyIndex, 1)[0].remove();
        }
      }
      select.dispatchEvent(new Event("change", {bubbles: true}));
      if (focus) cards[select.selectedIndex].focus({preventScroll: true});
    };
    picker.querySelectorAll("[data-sound-step]").forEach((button) => {
      button.addEventListener("click", () => choose(select.selectedIndex + Number(button.dataset.soundStep), false));
    });
    track.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const index = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1
        : select.selectedIndex + direction * (event.key === "ArrowRight" ? 1 : -1);
      choose(index, true);
    });
    track.addEventListener("scroll", () => {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(() => {
        if (!track.clientWidth) return;
        const index = Math.round(direction * track.scrollLeft / track.clientWidth);
        if (index !== select.selectedIndex) choose(index, false);
      }, 120);
    });
    select.addEventListener("change", () => {
      render();
      align();
    });
    new ResizeObserver(() => { if (track.clientWidth) align(); }).observe(track);
    render();
  });
  settingsDialog.querySelectorAll('.volume-control input[type="range"]').forEach((slider) => {
    const output = slider.parentElement.querySelector("output");
    const updateVolumeLabel = () => { output.textContent = `${slider.value}%`; };
    slider.addEventListener("input", updateVolumeLabel);
    updateVolumeLabel();
  });
  const lightningSampleSliders = Array.from(
    settingsDialog.querySelectorAll("[data-lightning-sample-rate]")
  );
  const syncLightningSampleRate = (value) => {
    lightningSampleSliders.forEach((slider) => {
      slider.value = value;
      slider.parentElement.querySelector("output").textContent = value;
    });
  };
  lightningSampleSliders.forEach((slider) => {
    slider.addEventListener("input", () => syncLightningSampleRate(slider.value));
  });
  const mtgLiToggle = byId("sourceMtgLi");
  const mtgLiCredentials = byId("mtgLiCredentials");
  const eumetsatConsumerKey = byId("eumetsatConsumerKey");
  const eumetsatConsumerSecret = byId("eumetsatConsumerSecret");
  const updateMtgLiCredentials = () => {
    mtgLiCredentials.hidden = !mtgLiToggle.checked;
    const needsInitialCredentials = (
      mtgLiToggle.checked && mtgLiToggle.dataset.credentialsConfigured !== "true"
    );
    eumetsatConsumerKey.required = needsInitialCredentials;
    eumetsatConsumerSecret.required = needsInitialCredentials;
  };
  mtgLiToggle.addEventListener("change", updateMtgLiCredentials);
  updateMtgLiCredentials();
  ["event1Instrument", "event2Instrument", "event3Instrument"].forEach((selectId) => {
    const select = byId(selectId);
    const control = select.parentElement.querySelector("[data-lightning-sample-control]");
    const updateSampleRateVisibility = () => {
      control.hidden = !["lightning_glass", "natural_thunder"].includes(select.value);
    };
    select.addEventListener("change", updateSampleRateVisibility);
    updateSampleRateVisibility();
  });
  settingsDialog.querySelectorAll(".preview-instrument-button").forEach((button) => {
    const instrumentSelect = byId(button.dataset.select);
    const updatePreviewState = () => {
      button.disabled = instrumentSelect.value === "none" || button.getAttribute("aria-busy") === "true";
    };
    instrumentSelect.addEventListener("change", updatePreviewState);
    updatePreviewState();
    button.addEventListener("click", async () => {
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      try {
        const instrument = byId(button.dataset.select).value;
        const kind = button.dataset.kind === "background" ? instrument : eventKindByVoice[instrument];
        if (!deviceMuted && (localRecordingPlayback || deviceListening)
            && (kind === "random" || RECORDED_BACKGROUNDS.includes(kind))) {
          await recordingNormalizer.resume();
        }
        const payload = await request("/api/instruments/preview", {
          method: "POST",
          body: JSON.stringify({
            kind,
            instrument,
            volume: Number(byId(button.dataset.volume).value) / 100,
            output_channel: {backgroundVolume: "background", event1Volume: "event_1",
              event2Volume: "event_2", event3Volume: "event_3"}[button.dataset.volume],
          }),
        });
        showSettingsToast(uiText("Previewed {instrument}.", {instrument: instrumentLabel(payload.instrument)}));
        await Promise.all([updateStatus(), updateEvents()]);
      } catch (error) {
        showSettingsToast(error.message, true);
      } finally {
        button.removeAttribute("aria-busy");
        updatePreviewState();
      }
    });
  });
  byId("displayUnits").addEventListener("change", () => {
    weatherOverlay.render();
    Promise.all([updateStatus(), updateEvents()]);
  });
  const updateBirdsongCredentials = () => {
    byId("birdsongCredentials").hidden = !byId("sourceBirdsong").checked;
    byId("xenoCantoCredentials").hidden = !xenoCantoProviders.has(byId("birdsongProvider").value);
  };
  byId("sourceBirdsong").addEventListener("change", updateBirdsongCredentials);
  byId("birdsongProvider").addEventListener("change", () => {
    updateBirdsongCredentials();
    showRecordingCounts();
    invalidateForecastLocationEditor();
  });
  updateBirdsongCredentials();
  const updateFrogCallsCredentials = () => {
    byId("frogCallsCredentials").hidden = !byId("sourceFrogCalls").checked;
  };
  byId("sourceFrogCalls").addEventListener("change", updateFrogCallsCredentials);
  updateFrogCallsCredentials();
  const sharedXenoCantoKeyInputs = [byId("xenoCantoApiKey"), byId("frogCallsApiKey")];
  sharedXenoCantoKeyInputs.forEach((input) => {
    input.addEventListener("input", () => {
      sharedXenoCantoKeyInputs.forEach((other) => { if (other !== input) other.value = input.value; });
    });
  });
  settingsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const useGeoIP = geoIPEnabled.checked;
    const manual = manualHostCoordinates();
    if (!useGeoIP && !manual && (hostLatitude.value || hostLongitude.value)) {
      showSettingsToast(uiText("Enter both latitude and longitude, or leave both blank."), true);
      return;
    }
    const saveButton = settingsForm.querySelector('button[type="submit"]');
    saveButton.disabled = true;
    saveButton.textContent = uiText("Saving…");
    try {
      await request("/api/settings/display", {
        method: "PUT",
        body: JSON.stringify({
          theme: document.documentElement.dataset.theme,
          language_mode: byId("languageMode").value,
          background_animation: document.querySelector('input[name="backgroundAnimation"]:checked').value,
          background_palette: byId("backgroundPalette").value,
          background_murmuration_palette: byId("backgroundMurmurationPalette").value,
          background_paint_shape: byId("backgroundPaintShape").value,
          background_events: byId("backgroundEvents").value,
          weather_overlay: byId("weatherOverlay").value,
        }),
      });
      await request("/api/settings/locations", {
        method: "PUT",
        body: JSON.stringify({
          map_projection: mapProjection,
          map_center_longitude: mapCenterLongitude,
          sound_location_order: byId("soundLocationOrder").value,
          birdsong_locations: forecastLocationCatalogs.birdsong,
          system_location_enabled: useGeoIP,
          system_location_override: manual,
          birdsong_nearby_location: nearbyBirdsongPin,
          ocean_swell_locations: forecastLocationCatalogs.ocean_swell,
          storm_outlook_locations: forecastLocationCatalogs.storm_outlook,
        }),
      });
      const audioSettings = await request("/api/settings/audio", {
        method: "PUT",
        body: JSON.stringify({
          enabled_sources: [
            ...(byId("sourceUsgs").checked ? ["usgs"] : []),
            ...(byId("sourceMarine").checked ? ["open_meteo_marine"] : []),
            ...(byId("sourceStorm").checked ? ["open_meteo_storm"] : []),
            ...(byId("sourceGlm").checked ? ["noaa_glm"] : []),
            ...(byId("sourceMtgLi").checked ? ["eumetsat_mtg_li"] : []),
            ...(settingsForm.hasAttribute("data-kma-enabled") ? ["kma_lightning"] : []),
          ],
          instrument_slots: {
            event_1: byId("event1Instrument").value,
            event_2: byId("event2Instrument").value,
            event_3: byId("event3Instrument").value,
            background: byId("backgroundInstrument").value,
          },
          instrument_volumes: {
            event_1: Number(byId("event1Volume").value) / 100,
            event_2: Number(byId("event2Volume").value) / 100,
            event_3: Number(byId("event3Volume").value) / 100,
            background: Number(byId("backgroundVolume").value) / 100,
          },
          lightning_sample_rate: Number(lightningSampleSliders[0].value),
          eumetsat_consumer_key: eumetsatConsumerKey.value,
          eumetsat_consumer_secret: eumetsatConsumerSecret.value,
          birdsong_enabled: byId("sourceBirdsong").checked,
          frog_calls_enabled: byId("sourceFrogCalls").checked,
          whale_song_enabled: byId("sourceWhaleSong").checked,
          dolphin_calls_enabled: byId("sourceDolphinCalls").checked,
          waterfall_enabled: byId("sourceWaterfall").checked,
          ...Object.fromEntries(Object.keys(MAMMAL_BACKGROUNDS).map(kind => [`${kind}_enabled`, byId(`source_${kind}`).checked])),
          birdsong_provider: byId("birdsongProvider").value,
          xeno_canto_api_key: byId("xenoCantoApiKey").value,
          units: byId("displayUnits").value,
          announcements_enabled: announcementVariant.value !== "none",
          announcement_synthesizer: byId("announcementSynthesizer").value,
          announcement_voice: byId("announcementVoice").value,
          announcement_variant: lastAnnouncementVariant,
          announcement_volume: Number(byId("announcementVolume").value) / 100,
        }),
      });
      if (savedBirdsongProvider !== audioSettings.birdsong_provider) {
        nearbyCounts = null;
        nearbySearchStatus = "";
      }
      savedBirdsongProvider = audioSettings.birdsong_provider;
      applyRecordingVolume(audioSettings.instrument_volumes.background);
      globalThis.recordingAnnouncements?.configure(audioSettings);
      // Retry a missing local player from the held snapshot after a save.
      // Keep a healthy player running when only gains or display choices change.
      const savedBackground = audioSettings.instrument_slots.background;
      if (!deviceMuted && (!recordingAudio || recordingAudio.ended) && !pendingRecordingAudio
          && (savedBackground === "random" || RECORDED_BACKGROUNDS.includes(savedBackground))) {
        lastPlayedRecordingSequence = null;
        observedCueSequence = null;
        cuePollController?.abort();
        if (!cuePollInFlight) updateEmittedCues();
      }
      if (audioSettings.eumetsat_credentials_configured) {
        mtgLiToggle.dataset.credentialsConfigured = "true";
        eumetsatConsumerKey.value = "";
        eumetsatConsumerSecret.value = "";
        eumetsatConsumerKey.placeholder = uiText("Saved — enter only to replace");
        eumetsatConsumerSecret.placeholder = uiText("Saved — enter only to replace");
        updateMtgLiCredentials();
      }
      if (audioSettings.xeno_canto_credentials_configured) {
        sharedXenoCantoKeyInputs.forEach((input) => {
          input.value = "";
          input.placeholder = uiText("Saved — enter only to replace");
        });
      }
      if (recordingKind && !audioSettings[`${recordingKind}_enabled`]) stopRecordingPlayback();
      refreshRecordingCounts();
      await updateSystemLocation();
      refreshNearbyCounts();
      if (byId("languageMode").value !== savedDisplaySettings.language_mode) {
        window.location.reload();
        return;
      }
      showSettingsToast(uiText("Settings saved."));
      await Promise.all([updateStatus(), updateEvents()]);
    } catch (error) {
      showSettingsToast(error.message, true);
    } finally {
      saveButton.disabled = false;
      saveButton.textContent = uiText("Save settings");
    }
  });
}
initializeSettings();

document.querySelectorAll(".status-card").forEach((card) => {
  card.addEventListener("mouseover", () => {
    if (card.querySelector(".status-card-details")?.hidden) {
      card.removeAttribute("title");
      return;
    }
    card.title = Array.from(card.querySelectorAll("[data-status-field]"), (field) =>
      field.getAttribute("aria-label") || field.textContent.trim()
    ).join("\n");
  });
});

Promise.all([updateStatus(), updateEvents(), updateEmittedCues(), updateSystemLocation()]);
setInterval(updateStatus, 3000);
setInterval(updateRecordingCountdown, 250);

// Preview appearance immediately; Save settings persists it with this installation.
const themeInputs = Array.from(document.querySelectorAll('input[name="theme"]'));
function applyTheme(name) {
  const selected = themeInputs.some((input) => input.value === name) ? name : "earth";
  document.documentElement.dataset.theme = selected;
  themeInputs.forEach((input) => { input.checked = input.value === selected; });
}
const savedDisplaySettings = JSON.parse(byId("displaySettingsData")?.textContent || "{}");
applyTheme(savedDisplaySettings.theme);
themeInputs.forEach((input) => input.addEventListener("change", () => {
  applyTheme(input.value);
  showSettingsToast(uiText("Theme applied. Save settings to keep it after restart."));
}));
