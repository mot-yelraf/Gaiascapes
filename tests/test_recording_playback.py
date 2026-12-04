"""Regression checks for browser audio while a recording is loading.

Run the actual player functions with a deferred Audio.play promise so preview
protection and cancellation can be checked without a browser or audio device.
"""

from pathlib import Path
import shutil
import subprocess

import pytest
from test_browser_recovery import LOCALIZED_VM


def test_recording_map_ring_tracks_audio_time_and_duration():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise the map animation")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const elements = [];
let frame;
let delay;
const audio = {duration: NaN, currentTime: 0, fullRecording: true, ended: false};
const activeRecordingAudio = new Set([audio]);
const context = vm.createContext({
  audio, activeRecordingAudio,
  byId: () => ({append() {}}),
  eventColors: () => ({primary: '#123456'}),
  projectCoordinates: () => ({x: 1, y: 2}),
  mapMarkerTitle: () => 'Whale song',
  updateMapBackgroundLocation() {},
  createSvgElement: (tag, attributes) => {
    const element = {tag, attributes, dataset: {}, append() {}, remove() {this.removed = true;},
      style: {setProperty(name, value) {this[name] = value;}}};
    elements.push(element);
    return element;
  },
  setTimeout: (callback, interval) => {
    delay = interval;
    frame = callback;
  },
});
vm.runInContext(source.slice(source.indexOf('function setMapMarkerLocation('),
  source.indexOf('function updateMapBackgroundLocation(')), context);
vm.runInContext(source.slice(source.indexOf('function syncRecordingAnimation('),
  source.indexOf('\nasync function request(')), context);
vm.runInContext("animateMapEvent({kind: 'whale_song', latitude: 37, longitude: -122, traits: {}}, '', 'background', 24.5, audio)", context);
const [group, pulse, core] = elements;
assert.deepEqual(core.dataset, {mapLatitude: 37, mapLongitude: -122, mapMarkerLabel: 'Whale song'});
assert.equal(pulse.style.visibility, 'hidden');
assert.equal(delay, 150);
audio.duration = 120;
frame();
assert.equal(delay, 960);
assert.equal(pulse.style['--map-pulse-duration'], '120s');
assert.equal(pulse.style.animationPlayState, 'paused');
audio.currentTime = 60;
frame();
assert.equal(pulse.style.animationDelay, '-60s');
frame(); // Buffering leaves the ring at the same point.
assert.equal(pulse.style.animationDelay, '-60s');
assert.ok(!group.removed); // Still visible beyond the scheduled 24.5-second cue.
audio.currentTime = 119;
frame();
assert.equal(pulse.style.animationDelay, '-119s');
audio.ended = true;
frame();
assert.equal(group.removed, true);
audio.ended = false;
audio.fullRecording = false;
audio.currentTime = 4;
vm.runInContext("animateMapEvent({traits: {}}, '', 'background', 8, audio)", context);
const previewGroup = elements[4], previewPulse = elements[5];
assert.equal(previewPulse.style['--map-pulse-duration'], '8s');
assert.equal(previewPulse.style.animationDelay, '-4s');
assert.equal(delay, 64);
activeRecordingAudio.delete(audio);
frame();
assert.equal(previewGroup.removed, true);
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_recording_color_burst_tracks_playback_and_preserves_event_timing():
    """Keep recording bursts on the audio clock and event bursts on their timer."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise the background animation")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const waves = [], timers = [], frames = [];
const audio = {duration: 120, currentTime: 30, fullRecording: true, ended: false};
const activeRecordingAudio = new Set([audio]);
const layer = {append: wave => waves.push(wave), querySelector: () => null};
const context = vm.createContext({
  audio, activeRecordingAudio, RECORDED_BACKGROUNDS: ['whale_song'],
  byId: id => id === 'eventPulseLayer' ? layer : null,
  eventColors: () => ({kind: 'whale_song', primary: '#123456', inner: '#123456'}),
  animateMapEvent() {},
  document: {
    documentElement: {dataset: {backgroundAnimation: 'paint'}},
    body: {classList: {remove() {}}},
    createElement: () => ({dataset: {}, remove() {this.removed = true;},
      addEventListener() {}, style: {setProperty(name, value) {this[name] = value;}}}),
  },
  setTimeout: (callback, delay) => {
    if (delay <= 150) frames.push(callback);
    else timers.push(delay);
  },
});
vm.runInContext(source.slice(source.indexOf('function syncRecordingAnimation('),
  source.indexOf('function animateMapEvent(')), context);
vm.runInContext(source.slice(source.indexOf('function animateCapturedEvent('),
  source.indexOf('async function updateStatus(')), context);
context.event = {kind: 'whale_song', traits: {media_url: '/test.wav'}};
vm.runInContext("animateCapturedEvent(event, '', 'background', 24.5)", context);
assert.equal(waves.length, 0); // Wait for playback readiness.
vm.runInContext("animateCapturedEvent(event, '', 'background', 24.5, 1, audio)", context);
const wave = waves[0];
assert.equal(wave.style['--wave-duration'], '120s');
assert.equal(wave.style.animationPlayState, 'paused');
assert.equal(wave.style.animationDelay, '-30s');
assert.equal(timers.length, 0);
frames.shift()(); // A stalled recording leaves the burst at the same point.
assert.equal(wave.style.animationDelay, '-30s');
audio.currentTime = 90;
frames.shift()();
assert.equal(wave.style.animationDelay, '-90s');
audio.ended = true;
frames.shift()();
assert.equal(wave.removed, true);
audio.ended = false;
audio.fullRecording = false;
audio.currentTime = 4;
vm.runInContext("animateCapturedEvent(event, '', 'background', 8, 1, audio)", context);
assert.equal(waves[1].style['--wave-duration'], '8s');
assert.equal(waves[1].style.animationDelay, '-4s');
activeRecordingAudio.delete(audio);
frames.shift()();
assert.equal(waves[1].removed, true);
vm.runInContext("animateCapturedEvent({kind: 'earthquake'}, '', 'event', 60)", context);
assert.equal(waves[2].style['--wave-duration'], '3.6s');
assert.deepEqual(timers, [4000]);
let retained = 0;
context.backgroundAnimation = {retain: () => {retained++; return true;}};
vm.runInContext("animateCapturedEvent(event, '', 'background', 8, 1, audio)", context);
assert.equal(retained, 1);
assert.equal(frames.length, 0); // Retained paint is independent of recording completion.
assert.deepEqual(timers, [4000]); // No expiry timer is attached to paint.
vm.runInContext("animateCapturedEvent({kind: 'earthquake'}, '', 'event', 60)", context);
assert.equal(retained, 1); // Events keep their usual bursts in Paint mode.
assert.deepEqual(timers, [4000, 4000]);
context.backgroundAnimation.visible = role => role === 'background';
const visibleWaves = waves.length;
const mapPulses = [];
context.animateMapEvent = event => mapPulses.push(event.kind);
vm.runInContext("animateCapturedEvent({kind: 'lightning_flash'}, 'natural_thunder', 'event', 3.6)", context);
vm.runInContext("animateCapturedEvent({kind: 'earthquake'}, '', 'event', 3.6)", context);
assert.deepEqual(mapPulses, ['lightning_flash', 'earthquake']);
assert.equal(waves.length, visibleWaves);
assert.deepEqual(timers, [4000, 4000]);
context.document.documentElement.dataset.backgroundAnimation = 'burst';
context.backgroundAnimation.retain = () => false;
let mapDuration;
context.animateMapEvent = (_, __, ___, duration, player) => {
  mapDuration = duration;
  assert.equal(player, audio);
};
vm.runInContext("animateCapturedEvent(event, '', 'background', 120, 1, audio)", context);
assert.equal(mapDuration, 120);
assert.equal(waves.at(-1).style['--wave-duration'], '3.6s');
assert.ok(Number(waves.at(-1).style['--wave-scale']) <= 5);
assert.equal(frames.length, 0);
assert.equal(timers.at(-1), 4000);
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("kind", ["birdsong", "frog_calls", "whale_song", "dolphin_calls"])
def test_recording_preview_is_protected_and_cancellable_while_loading(kind):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise the browser player")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const kind = process.argv[2];
let finishLoading;
let audio;
const context = vm.createContext({
  document: {getElementById: () => null},
  performance, console, AbortController,
  recordingNormalizer: {resume: async () => {}, prepare: async () => {}},
  setInterval: () => 1, clearInterval: () => {},
  setTimeout: () => 1, clearTimeout: () => {},
  FakePlayer: class {
    constructor() { audio = this; this.paused = false; }
    play() { return new Promise(resolve => { finishLoading = resolve; }); }
    pause() { this.paused = true; }
    removeAttribute(name) { this.removedAttribute = name; }
  },
});
context.recordingNormalizer.createPlayer = () => new context.FakePlayer();
vm.runInContext(source.slice(0, source.indexOf("\nlet mapProjection =")), context);
context.cue = {duration: 8, volume: .4, event: {kind, traits: {media_url: "/test.wav"}}};
(async () => {
  const pending = vm.runInContext("playRecordingCue(cue)", context);
  assert.equal(vm.runInContext("recordingKind", context), kind);
  assert.ok(vm.runInContext("recordingPreviewUntil > Date.now()", context));
  vm.runInContext("applyRecordingVolume(0)", context);
  assert.equal(audio.recordingVolume, 0);
  assert.equal(audio.volume, 0);
  vm.runInContext("applyRecordingVolume(.2)", context);
  assert.equal(audio.recordingVolume, .2);
  assert.equal(audio.volume, 0); // Remain silent until prepared and faded in.
  await new Promise(resolve => setImmediate(resolve));
  vm.runInContext("stopRecordingPlayback()", context);
  finishLoading();
  await pending;
  assert.equal(audio.paused, true);
  assert.equal(audio.removedAttribute, "src");
  assert.equal(vm.runInContext("recordingAudio", context), null);
  assert.equal(vm.runInContext("activeRecordingAudio.size", context), 0);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run(
        [node, "-e", LOCALIZED_VM + script, str(source), kind],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr


def test_request_reports_server_failures_without_json_parse_errors():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise browser requests")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const context = vm.createContext({fetch: async () => context.response, AbortController, setTimeout, clearTimeout});
vm.runInContext(source.slice(source.indexOf("async function request("), source.indexOf("\nfunction when(")), context);
(async () => {
  context.response = {ok: false, status: 500, json: async () => {
    throw new SyntaxError("The string did not match the expected pattern.");
  }};
  await assert.rejects(vm.runInContext('request("/api/instruments/preview")', context), /HTTP 500/);
  context.response = {ok: false, status: 503, json: async () => ({detail: "No frog recordings in this region"})};
  await assert.rejects(vm.runInContext('request("/api/instruments/preview")', context), /No frog recordings in this region/);
  context.response = {ok: true, status: 200, json: async () => ({played: true})};
  assert.equal((await vm.runInContext('request("/api/instruments/preview")', context)).played, true);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_background_strip_shows_recording_lookup_failure_and_loading():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise the status strip")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const context = vm.createContext({
  byId: () => ({value: "frog_calls"}),
  document: {querySelector: () => ({dataset: {sound: context.backgroundSound}})},
  backgroundSound: "frog_calls",
  updateSoundLocation: (location) => {context.location = location;},
  updateBackgroundCharacteristics: (event, text) => {context.event = event; context.text = text;},
  instrumentLabel: () => "Frog Calls",
});
vm.runInContext(source.slice(source.indexOf("let latestBirdsongDownload ="), source.indexOf("\nfunction eventKindLabel(")), context);
context.previous = {kind: "birdsong", traits: {place: "Old bird location"}};
vm.runInContext('updateBackgroundStatus(previous, {frog_calls: {state: "unavailable", error: "No frog recordings in Test Wetland"}})', context);
assert.equal(context.text, "No frog recordings in Test Wetland");
assert.equal(context.location, null);
vm.runInContext('updateBackgroundStatus(previous, {frog_calls: {state: "loading", error: ""}})', context);
assert.match(context.text, /Looking for Frog Calls recordings/);
context.frog = {kind: "frog_calls", latitude: 1, longitude: 2, traits: {place: "New wetland"}};
vm.runInContext('updateBackgroundStatus(frog, {frog_calls: {state: "ready", error: ""}})', context);
assert.equal(context.event, context.frog);
assert.equal(context.location.name, "New wetland");
context.byId = (id) => ({value: id === "birdsongProvider" ? "wikimedia_commons" : "birdsong"});
context.backgroundSound = "birdsong";
vm.runInContext('latestBirdsongDownload = {state: "downloading", current: 12, total: 68, title: "Common Redpoll.mp3"}; updateBackgroundStatus(previous)', context);
assert.equal(context.text, "Downloading birdsong 12/68: Common Redpoll.mp3");
assert.equal(context.location, null);
vm.runInContext('latestBirdsongDownload = {state: "error", error: "Commons rate limit reached"}; updateBackgroundStatus(previous)', context);
assert.equal(context.text, "Commons rate limit reached");
vm.runInContext('latestBirdsongDownload = {state: "complete"}; updateBackgroundStatus(previous)', context);
assert.equal(context.event, context.previous);
assert.equal(context.location.name, "Old bird location");
context.byId = (id) => ({value: id === "birdsongProvider" ? "xeno_canto" : "birdsong"});
vm.runInContext('latestBirdsongDownload = {state: "downloading", current: 12, total: 68, title: "Common Redpoll.mp3"}; updateBackgroundStatus(previous)', context);
assert.equal(context.event, context.previous);
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('kind', ['birdsong', 'frog_calls', 'whale_song', 'dolphin_calls'])
@pytest.mark.parametrize('duration', [1, 74])
def test_recording_advances_only_at_its_audio_transition(kind, duration):
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is needed to exercise the browser player')
    source = Path(__file__).parents[1] / 'src/gaiascapes_host/static/app.js'
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const duration = Number(process.argv[3]);
const players = [], requests = [];
const countdowns = Array.from({length: 2}, () => ({
  dataset: {mediaUrl: '/test.wav'}, labelUpdates: 0, setAttribute() {this.labelUpdates++;},
}));
let now = 0, fade;
const context = vm.createContext({
  document: {getElementById: () => null, querySelectorAll: () => countdowns}, console,
  AbortController,
  recordingNormalizer: {resume: async () => {}, prepare: async () => {}},
  performance: {now: () => now},
  setInterval: fn => { fade = fn; return 1; }, clearInterval: () => {},
  setTimeout: () => 1, clearTimeout: () => {},
  request: async (url, options) => {
    if (url.endsWith("/advance")) requests.push(JSON.parse(options.body));
  },
  FakePlayer: class {
    constructor() {
      this.duration = duration; this.currentTime = 0; this.ended = false;
      this.listeners = {}; players.push(this);
    }
    async play() {}
    pause() { this.paused = true; }
    releaseNormalization() { this.released = true; }
    removeAttribute() {}
    addEventListener(name, fn) { this.listeners[name] = fn; }
  },
});
context.recordingNormalizer.createPlayer = () => new context.FakePlayer();
vm.runInContext(source.slice(0, source.indexOf('\nlet mapProjection =')), context);
context.cue = {sequence: 42, recording_rotation: true, duration: 24.5, volume: 1,
  event: {kind: process.argv[2], traits: {media_url: '/test.wav'}}};
(async () => {
  await vm.runInContext('playRecordingCue(cue)', context);
  const first = players[0];
  assert.equal(first.loop, false);
  vm.runInContext('updateRecordingCountdown()', context);
  for (const countdown of countdowns) {
    assert.equal(countdown.hidden, false);
    assert.equal(countdown.textContent, duration === 74 ? '−1:14' : '−0:01');
  }
  first.currentTime = .6;
  vm.runInContext('updateRecordingCountdown()', context);
  assert.equal(countdowns[0].textContent, duration === 74 ? '−1:14' : '−0:01');
  assert.equal(countdowns[0].labelUpdates, 1);
  first.duration = NaN;
  vm.runInContext('updateRecordingCountdown()', context);
  assert.equal(countdowns[0].hidden, true);
  first.duration = duration;
  now = Math.min(3000, duration * 100); fade();
  assert.equal(first.recordingOutputGain, .75);
  vm.runInContext('applyRecordingVolume(0)', context);
  assert.equal(first.recordingOutputGain, 0);
  assert.ok(!first.paused);
  vm.runInContext('applyRecordingVolume(.2)', context);
  assert.ok(Math.abs(first.recordingOutputGain - .03) < 1e-9);
  vm.runInContext('applyRecordingVolume(1)', context);
  first.currentTime = duration === 74 ? 23 : .5;
  await first.listeners.timeupdate();
  assert.equal(requests.length, 0);
  const overlap = Math.min(3, duration * .1);
  first.currentTime = duration - overlap / 2;
  await first.listeners.timeupdate();
  await first.listeners.timeupdate();
  assert.deepEqual(requests, [{sequence: 42}]);
  await vm.runInContext('playRecordingCue({...cue, sequence: 43})', context);
  now += overlap * 250; fade();
  assert.ok(first.recordingOutputGain > 0);
  assert.ok(!first.paused);
  vm.runInContext('applyRecordingVolume(0)', context);
  assert.equal(first.recordingOutputGain, 0);
  assert.equal(players[1].recordingOutputGain, 0);
  now += 10; fade(); // Crossfade must not undo a saved mute.
  assert.equal(first.recordingOutputGain, 0);
  assert.equal(players[1].recordingOutputGain, 0);
  vm.runInContext('applyRecordingVolume(.4)', context);
  assert.ok(first.recordingOutputGain > 0);
  assert.ok(players[1].recordingOutputGain > 0);
  vm.runInContext('applyRecordingVolume(1)', context);
  now += 4000; fade();
  assert.equal(first.paused, true);
  assert.equal(players[1].recordingOutputGain, .75);
  players[1].currentTime = duration === 74 ? 15 : .5;
  vm.runInContext('updateRecordingCountdown()', context);
  assert.equal(countdowns[0].textContent, duration === 74 ? '−0:59' : '−0:01');
  countdowns[0].dataset.mediaUrl = '/different.wav';
  vm.runInContext('updateRecordingCountdown()', context);
  assert.equal(countdowns[0].hidden, true);
  assert.equal(countdowns[1].hidden, false);
  vm.runInContext('stopRecordingPlayback(); updateRecordingCountdown()', context);
  assert.equal(countdowns[1].hidden, true);
  assert.equal(countdowns[1].textContent, '');
  await vm.runInContext('playRecordingCue({...cue, duration: 8})', context);
  vm.runInContext('updateRecordingCountdown()', context);
  assert.equal(countdowns[1].hidden, true);
  vm.runInContext('stopRecordingPlayback(); deviceListening = true', context);
  // Resume from reported playback progress, rather than the cue's old wall time.
  await vm.runInContext('playRecordingCue({...cue, emitted_at: 1, playback_position: .25})', context);
  assert.equal(players.at(-1).startOffset, .25);
  vm.runInContext('stopRecordingPlayback()', context);
  // A listener returning after the recording ended must start audible audio.
  await vm.runInContext('playRecordingCue({...cue, emitted_at: 1, playback_position: 1000})', context);
  assert.equal(players.at(-1).startOffset, 0);
  assert.equal(typeof players.at(-1).listeners.ended, 'function');
  // A skip can replace a long recording early, even during another crossfade.
  const long = players.at(-1);
  long.duration = 600;
  now += 4000; fade();
  await vm.runInContext('playRecordingCue({...cue, sequence: 44})', context);
  const replacement = players.at(-1);
  now += 50; fade();
  assert.ok(long.recordingOutputGain > 0);
  await vm.runInContext('playRecordingCue({...cue, sequence: 45})', context);
  assert.ok(long.paused && long.released);
  assert.ok(!replacement.paused);
  now += 3000; fade();
  assert.ok(replacement.paused && replacement.released);
  assert.equal(vm.runInContext('activeRecordingAudio.size', context), 1);
  const beforeSkip = players.at(-1);
  beforeSkip.duration = 600;
  await vm.runInContext('playRecordingCue({...cue, sequence: 46})', context);
  now += 3000; fade();
  assert.ok(beforeSkip.paused && beforeSkip.released);
  const beforeToolbarSkip = players.at(-1);
  vm.runInContext('stopRecordingPlayback()', context);
  now += 700; fade();
  assert.ok(beforeToolbarSkip.paused && beforeToolbarSkip.released);
  assert.equal(vm.runInContext('activeRecordingAudio.size', context), 0);
  await vm.runInContext('playRecordingCue({...cue, sequence: 47})', context);
  const quickSkip = players.at(-1);
  vm.runInContext('stopRecordingPlayback()', context);
  await vm.runInContext('playRecordingCue({...cue, sequence: 48})', context);
  assert.ok(quickSkip.paused && quickSkip.released);
  assert.equal(vm.runInContext('activeRecordingAudio.size', context), 1);
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run([node, '-e', LOCALIZED_VM + script, str(source), kind, str(duration)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("rotating", [True, False])
def test_recording_transition_retains_companion_until_replacement_or_stop(rotating):
    """Keep the map layout stable when rotation outlasts the outgoing audio."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise the browser player")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/app.js"
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const players = [], displayed = [];
let releaseIncoming;
const context = vm.createContext({
  document: {getElementById: () => null}, console, AbortController, performance,
  animalWikipedia: {update: event => displayed.push(event)},
  recordingNormalizer: {
    resume: async () => {},
    prepare: async () => {
      if (players.length === 2) await new Promise(resolve => {releaseIncoming = resolve;});
    },
    createPlayer: () => {
      const player = {duration: 60, currentTime: 0, ended: false, listeners: {},
        play: async () => {}, pause() {}, removeAttribute() {},
        addEventListener(name, fn) {(this.listeners[name] ||= []).push(fn);},
      };
      players.push(player);
      return player;
    },
  },
  setInterval: () => 1, clearInterval() {}, setTimeout: () => 1, clearTimeout() {},
  request: async () => ({}),
});
vm.runInContext(source.slice(0, source.indexOf('\nlet mapProjection =')), context);
context.cue = {sequence: 42, recording_rotation: process.argv[2] === 'true', duration: 60,
  event: {kind: 'birdsong', traits: {media_url: '/first.wav'}}};
(async () => {
  await vm.runInContext('playRecordingCue(cue)', context);
  assert.equal(displayed.at(-1), context.cue.event);
  const incoming = vm.runInContext(`playRecordingCue({...cue, sequence: 43,
    event: {kind: 'birdsong', traits: {media_url: '/second.wav'}}})`, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(typeof releaseIncoming, 'function');
  players[0].ended = true;
  for (const listener of players[0].listeners.ended) listener();
  if (context.cue.recording_rotation) {
    assert.equal(displayed.length, 1); // No panel removal during the loading gap.
    assert.equal(displayed.at(-1), context.cue.event);
  } else {
    assert.equal(displayed.at(-1), null); // Standalone playback still clears.
  }
  releaseIncoming();
  await incoming;
  assert.equal(displayed.at(-1).traits.media_url, '/second.wav');
  vm.runInContext('stopRecordingPlayback()', context);
  assert.equal(displayed.at(-1), null);
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source), str(rotating).lower()],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_recording_normalization_gain_and_audio_graph():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to exercise recording normalization")
    source = Path(__file__).parents[1] / "src/gaiascapes_host/static/recording-audio.js"
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
function buffer(amplitude, silence = 0, stereo = false) {
  const samples = Float32Array.from({length: 4000 + silence}, (_, i) =>
    i < silence ? 0 : amplitude * Math.sin(2 * Math.PI * i / 40));
  return {length: samples.length, duration: samples.length / 1000, sampleRate: 1000, numberOfChannels: stereo ? 2 : 1,
    getChannelData: () => samples};
}
const nodes = [];
function node() {
  const result = {connections: [], connect(to, channel = 0) {this.to = to; this.connections.push([to, channel]);},
    disconnect() {this.disconnected = true;},
    gain: {}, threshold: {}, knee: {}, ratio: {}, attack: {}, release: {}};
  nodes.push(result);
  return result;
}
let fetches = 0, fail = false, audioClock, decodedSource;
const outputLevels = [.125, -.25];
const analysers = [];
const context = vm.createContext({
  EventTarget, Event, setInterval, clearInterval, setTimeout, clearTimeout,
  window: {AudioContext: class {
    constructor() {this.state = 'running'; this.destination = {}; this.currentTime = 0; audioClock = this;}
    async resume() {this.state = 'running';}
    async suspend() {this.state = 'suspended';}
    createDynamicsCompressor() {throw new Error("Automatic makeup gain must not amplify recordings");}
    createWaveShaper() {return node();}
    createChannelSplitter(channels) {assert.equal(channels, 2); return node();}
    createAnalyser() {
      const analyser = node();
      const channel = analysers.length;
      analyser.getFloatTimeDomainData = samples => {
        assert.equal(samples.length, analyser.fftSize);
        samples.fill(outputLevels[channel]);
      };
      analysers.push(analyser);
      return analyser;
    }
    createGain() {return node();}
    createMediaElementSource() {return node();}
    createBufferSource() {
      decodedSource = node();
      decodedSource.start = (time, offset) => {decodedSource.offset = offset;};
      decodedSource.stop = () => {decodedSource.stopped = true;};
      return decodedSource;
    }
    async decodeAudioData() {return buffer(.8);}
  }},
  fetch: async () => {fetches++; return {ok: !fail, status: 500, arrayBuffer: async () => new ArrayBuffer(0)};},
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), context);
const normalizer = vm.runInContext('recordingNormalizer', context);
const gain = normalizer.measureGain;
const loud = gain(buffer(.8)), quiet = gain(buffer(.1));
assert.ok(Math.abs(loud * .8 - quiet * .1) < 1e-6);
assert.ok(loud < 1);
assert.equal(gain(buffer(0)), 1);
assert.equal(gain(buffer(.001)), 1); // Do not amplify near-silent noise.
assert.equal(gain(buffer(.01)), 1); // Quiet recordings must never be boosted.
assert.ok(Math.abs(loud * .8 / Math.sqrt(2) - 10 ** (-30 / 20)) < 1e-6);
for (const amplitude of [.001, .01, .03, .1, .5, 1]) {
  for (const silence of [0, 8000]) {
    const level = gain(buffer(amplitude, silence));
    assert.ok(level > 0 && level <= 1);
  }
}
assert.ok(Math.abs(gain(buffer(.8, 8000)) - loud) < 1e-6);
assert.ok(Math.abs(gain(buffer(.8, 0, true)) - loud) < 1e-6);
const transient = buffer(.02);
transient.getChannelData()[2000] = 1;
assert.ok(gain(transient) <= .85);
const invalid = buffer(.2); invalid.getChannelData()[0] = NaN;
assert.throws(() => gain(invalid), /invalid audio/);
(async () => {
  await normalizer.resume();
  const audio = {};
  await normalizer.prepare(audio, '/a.wav', new AbortController().signal);
  assert.equal(fetches, 1);
  assert.equal(nodes[2].gain.value, loud);
  assert.equal(nodes[1].to, nodes[2]);
  assert.equal(nodes[2].to, nodes[3]);
  assert.equal(nodes[3].to, nodes[0]);
  assert.equal(audio.volume, 1);
  assert.equal(nodes[3].gain.value, 0); // Nothing audible until the player fades in.
  // Exercise the real slider/fade function against the real gain graph.
  vm.runInContext(fs.readFileSync(process.argv[1].replace('recording-audio.js', 'app.js'), 'utf8')
    .split('function setRecordingFade(audio, fraction) {')[1]
    .split('function applyRecordingVolume(')[0]
    .replace(/^/, 'function setRecordingFade(audio, fraction) {'), context);
  const fade = vm.runInContext('setRecordingFade', context);
  for (const [slider, expected] of [[0, 0], [.1, .0075], [.5, .1875], [.9, .6075], [1, .75]]) {
    audio.recordingVolume = slider;
    fade(audio, 1);
    assert.ok(Math.abs(nodes[3].gain.value - expected) < 1e-12);
    assert.equal(audio.volume, 1); // Attenuation comes entirely from Web Audio.
    fade(audio, .5);
    assert.ok(Math.abs(nodes[3].gain.value - expected / 2) < 1e-12);
  }
  assert.ok(Math.max(...nodes[0].curve) <= .951);
  for (let i = 0; i < nodes[0].curve.length; i++) {
    assert.ok(Math.abs(nodes[0].curve[i]) <= Math.abs(i / 2048 - 1) + 1e-7);
  }
  audio.releaseNormalization();
  assert.ok(nodes[1].disconnected && nodes[2].disconnected && nodes[3].disconnected);
  await normalizer.prepare({}, '/a.wav', new AbortController().signal);
  assert.equal(fetches, 1);
  const cancelled = new AbortController(); cancelled.abort();
  await assert.rejects(normalizer.prepare({}, '/a.wav', cancelled.signal), {name: 'AbortError'});
  fail = true;
  await assert.rejects(normalizer.prepare({}, '/bad.wav', new AbortController().signal), /HTTP 500/);
  fail = false;
  const player = normalizer.createPlayer();
  await normalizer.prepare(player, '/a.wav', new AbortController().signal);
  player.startOffset = 1;
  await player.play();
  assert.equal(normalizer.outputRms(), .25);
  const [[destination], [splitter]] = nodes[0].connections;
  assert.equal(destination, audioClock.destination);
  assert.deepEqual(splitter.connections, [[analysers[0], 0], [analysers[1], 1]]);
  outputLevels.fill(0);
  assert.equal(normalizer.outputRms(), 0);
  assert.equal(analysers.length, 2);
  assert.equal(decodedSource.offset, 1);
  audioClock.currentTime = 2;
  assert.equal(player.currentTime, 3);
  assert.equal(player.duration, 4);
  await normalizer.recover();
  assert.equal(audioClock.state, 'running');
  assert.equal(player.currentTime, 3); // Recovery preserves source and position.
  player.pause();
  assert.ok(decodedSource.stopped);
  audioClock.currentTime = 5;
  assert.equal(player.currentTime, 3); // Paused time does not keep advancing.
  player.releaseNormalization();
  player.removeAttribute('src');
  assert.equal(player.decodedBuffer, null);
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run([node, "-e", LOCALIZED_VM + script, str(source)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('kind', ['birdsong', 'frog_calls', 'whale_song', 'dolphin_calls'])
@pytest.mark.parametrize('failure', ['load', 'timeout', 'error', 'stall', 'missing', 'cancel', 'wake'])
def test_recording_failure_recovers_without_advancing_replacement(kind, failure):
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is needed to exercise recording recovery')
    source = Path(__file__).parents[1] / 'src/gaiascapes_host/static/app.js'
    script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8'), failure = process.argv[3];
let now = 0, attempts = 0, nextId = 0;
const timers = new Map(), intervals = new Map(), players = [], advances = [], progress = [];
const context = vm.createContext({
  document: {getElementById: () => null}, AbortController,
  performance: {now: () => now}, console: {warn() {}},
  recordingNormalizer: {resume: async () => {}, prepare: async () => {
    if (failure === 'load') throw new Error('decode failed');
    if (failure === 'timeout' || failure === 'cancel' || failure === 'wake') await new Promise(() => {});
  }},
  setTimeout: (fn, ms) => { const id = ++nextId; timers.set(id, {fn, ms}); return id; },
  clearTimeout: id => timers.delete(id),
  setInterval: (fn, ms) => { const id = ++nextId; intervals.set(id, {fn, ms}); return id; },
  clearInterval: id => intervals.delete(id),
  request: async (url, options) => {
    const body = JSON.parse(options.body);
    if (url.endsWith('/progress')) { progress.push(body); return {accepted: true}; }
    advances.push(body); attempts++;
    if (attempts === 1) throw new Error('temporary network failure');
    return {advanced: true};
  },
  FakePlayer: class {
    constructor() { this.duration = 600; this.currentTime = 0; this.listeners = {}; players.push(this); }
    async play() {}
    pause() { this.paused = true; }
    removeAttribute() {}
    addEventListener(name, fn) { this.listeners[name] = fn; }
  },
});
context.recordingNormalizer.createPlayer = () => new context.FakePlayer();
vm.runInContext(source.slice(0, source.indexOf('\nlet mapProjection =')), context);
context.message = () => {};
let wakeRecoveries = 0;
context.recoverAfterWake = async () => {wakeRecoveries++;};
context.cue = {sequence: 42, recording_rotation: true, duration: 24.5, volume: 1,
  event: {kind: process.argv[2], traits: {media_url: '/test.wav'}}};
const flush = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  if (failure === 'missing') delete context.cue.event.traits.media_url;
  const pending = vm.runInContext('playRecordingCue(cue)', context);
  await flush();
  if (failure === 'cancel' || failure === 'wake') {
    if (failure === 'cancel') vm.runInContext('stopRecordingPlayback()', context);
    else vm.runInContext('recordingLoadController.abort(Object.assign(new Error("wake"), {recordingWake: true}))', context);
    await pending; await flush();
    assert.equal(advances.length, 0);
    if (failure === 'wake') assert.equal(vm.runInContext('lastPlayedRecordingSequence', context), null);
    return;
  }
  if (failure === 'timeout') [...timers.values()].find(t => t.ms === 30000).fn();
  await pending;
  if (failure === 'error') players[0].listeners.error();
  if (failure === 'stall') {
    const watchdog = [...intervals.values()].find(t => t.ms === 10000).fn;
    // Healthy long recordings renew progress and are not cut off by cue duration.
    now = 120000; players[0].currentTime = 120;
    await watchdog(); assert.equal(advances.length, 0);
    now += 30001; await watchdog();
    assert.equal(wakeRecoveries, 1);
    assert.equal(advances.length, 0); // Resume audio before abandoning a stalled source.
    now += 30001; await watchdog();
  }
  await flush();
  assert.equal(advances.length, 1);
  const reasons = {load: 'load_failed', timeout: 'load_failed', error: 'playback_failed',
    stall: 'stalled', missing: 'missing_media'};
  assert.deepEqual(advances[0], {sequence: 42, reason: reasons[failure]});
  const retry = [...timers.values()].find(t => t.ms === 1000).fn;
  retry(); await flush(); assert.equal(advances.length, 2);
  // A delayed retry from an obsolete player must never release a new recording.
  vm.runInContext('recordingPlaybackGeneration += 1', context);
  retry(); await flush(); assert.equal(advances.length, 2);
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run([node, '-e', LOCALIZED_VM + script, str(source), kind, failure],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_recording_completion_request_has_network_timeout():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is needed to exercise recording requests')
    source = Path(__file__).parents[1] / 'src/gaiascapes_host/static/app.js'
    script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
let timeout, cleared = false;
const context = vm.createContext({document: {getElementById: () => null}, AbortController,
  setTimeout: (fn, ms) => {assert.equal(ms, 10000); timeout = fn; return 1;},
  clearTimeout: () => {cleared = true;},
  request: (url, options) => new Promise((resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(new Error('aborted')));
  }),
});
const source = fs.readFileSync(process.argv[1], 'utf8');
vm.runInContext(source.slice(0, source.indexOf('\nlet mapProjection =')), context);
(async () => {
  const pending = vm.runInContext('advanceRecording(42)', context);
  timeout();
  await assert.rejects(pending, /aborted/);
  assert.equal(cleared, true);
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run([node, '-e', LOCALIZED_VM + script, str(source)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
