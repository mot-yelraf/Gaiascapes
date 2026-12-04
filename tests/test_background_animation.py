"""Check persistent background paint without installed state or live playback.

Run the browser module with a controlled DOM to verify round boundaries,
local preferences, and positioning as the map resizes.
"""

from test_browser_recovery import run_node


def test_recording_intensity_follows_output_and_releases_animation_frame():
    """Smooth the shared level and suspend sampling while effects are paused."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const frames = new Map(), listeners = new Map();
const motion = {matches: false, addEventListener: (name, fn) => listeners.set(name, fn)};
const layer = {append(child) {this.child = child;}};
const inputs = ['burst', 'paint'].map(value => ({value, addEventListener(_, fn) {this.change = fn;}}));
let now = 0, nextFrame = 0, rms = .05, reads = 0;
const scope = vm.createContext({
 document: {
  hidden: false, documentElement: {dataset: {}},
  querySelectorAll: selector => selector.startsWith('input') ? inputs : [],
  querySelector: () => null,
  body: {classList: {remove() {}}},
  getElementById: id => id === 'eventPulseLayer' ? layer : null,
  createElement: () => ({style: {opacity: ''}, append(wave) {this.wave = wave;}, remove() {this.removed = true;}}),
  addEventListener: (name, fn) => listeners.set(name, fn),
 },
 window: {matchMedia: () => motion, addEventListener() {}},
 requestAnimationFrame(fn) {frames.set(++nextFrame, fn); return nextFrame;},
 cancelAnimationFrame(id) {frames.delete(id);},
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), scope);
const follow = () => scope.backgroundAnimation.followRecordingOutput(() => {reads++; return rms;});
const sampleBurst = () => {
 const properties = {};
 const wave = {style: {setProperty(name, value) {properties[name] = Number(value);}}};
 assert.equal(scope.backgroundAnimation.retain(wave, {latitude: 0, longitude: 0}), false);
 return properties;
};
const level = () => sampleBurst()['--wave-response'] ?? 0;
function frame() {
 assert.equal(frames.size, 1);
 const [id, fn] = frames.entries().next().value;
 frames.delete(id);
 fn(now += 40);
}
follow();
follow(); // Replacing a recording during a crossfade keeps one sampler.
frame();
const attack = level();
const waveResponse = sampleBurst();
assert.ok(attack > 0 && attack < 1);
frame();
assert.ok(level() > attack);
assert.equal(waveResponse['--wave-response'], attack);
const loud = level();
rms = 0;
frame();
assert.ok(level() > 0 && level() < loud);
motion.matches = true;
listeners.get('change')();
assert.equal(level(), 0);
assert.equal(frames.size, 0);
motion.matches = false;
rms = .05;
listeners.get('change')();
frame();
assert.ok(level() > 0);
scope.document.hidden = true;
listeners.get('visibilitychange')();
assert.equal(level(), 0);
assert.equal(frames.size, 0);
scope.document.hidden = false;
listeners.get('visibilitychange')();
frame();
rms = null; // No live player remains.
for (let i = 0; i < 50 && frames.size; i++) frame();
assert.equal(level(), 0);
assert.equal(frames.size, 0);
assert.ok(reads > 6);
inputs[1].change();
const wave = {classList: {add() {}}, dataset: {},
 style: {setProperty() {}, getPropertyValue() {return '';}},
 remove() {this.removed = true;}};
assert.equal(scope.backgroundAnimation.retain(wave, {latitude: 0, longitude: 0}), true);
const paint = layer.child;
assert.equal(paint.wave, wave);
assert.equal(paint.className, 'event-paint-layer');
rms = .05;
follow();
frame();
assert.ok(Number(paint.style.opacity) > .488);
const paintReads = reads;
frame();
frame();
assert.equal(reads, paintReads); // Paint waits at least 100 ms between samples.
frame();
assert.equal(reads, paintReads + 1);
inputs[0].change();
assert.equal(wave.removed, true);
assert.equal(paint.removed, true);
assert.ok(level() > 0); // Burst resumes using the shared level.
''', 'background-animation.js')


def test_paint_rounds_preferences_and_perimeter_positioning():
    """Retain nineteen locations, reset on the twentieth, and restore Burst."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const inputs = ['burst', 'paint'].map(value => ({value, addEventListener(type, fn) {this.change = fn;}}));
const waves = [];
let saved = null, resize, bounds = {left: 100, top: 200, width: 800, height: 400};
const scope = vm.createContext({
 document: {
  documentElement: {dataset: {}},
  querySelectorAll: selector => selector.startsWith('input') ? inputs : waves.filter(w => !w.removed),
  querySelector: () => null,
  body: {classList: {remove() {}}},
  getElementById: id => id === 'displaySettingsData'
   ? {textContent: JSON.stringify({background_animation: saved})}
   : id === "worldMap" ? {getBoundingClientRect: () => bounds} : null,
 },
 window: {innerWidth: 1200, innerHeight: 900,
  addEventListener: (type, fn) => {resize = fn;},
  localStorage: {getItem: () => saved, setItem: (key, value) => {
   assert.equal(key, 'background_animation'); saved = value;
  }},
 },
});
const source = fs.readFileSync(process.argv[1], 'utf8');
vm.runInContext(source, scope);
function wave() {
 const result = {dataset: {}, style: {setProperty(key, value) {this[key] = value;}, getPropertyValue(key) {return this[key] || "";}},
  classList: {add(value) {result.paintClass = value;}}, remove() {this.removed = true;}};
 waves.push(result);
 return result;
}
const event = {latitude: 0, longitude: 180};
assert.equal(inputs[0].checked, true);
assert.equal(scope.backgroundAnimation.retain(wave(), event), false);
inputs[1].change();
assert.equal(saved, null); // Previewing does not save settings.
assert.equal(inputs[1].checked, true);
const firstRound = Array.from({length: 19}, () => {
 const next = wave(); assert.equal(scope.backgroundAnimation.retain(next, event), true); return next;
});
assert.ok(firstRound.every(w => !w.removed));
assert.equal(firstRound[0].paintClass, 'event-wave--paint');
assert.equal(firstRound[0].style['--wave-x'], '924px');
assert.equal(firstRound[0].style['--wave-y'], '400px');
bounds = {left: 50, top: 100, width: 400, height: 200};
resize();
assert.equal(firstRound[0].style['--wave-x'], '462px');
assert.equal(firstRound[0].style['--wave-y'], '200px');
const twentieth = wave();
scope.backgroundAnimation.retain(twentieth, {latitude: 90, longitude: 0});
assert.ok(firstRound.every(w => w.removed));
assert.ok(!twentieth.removed);
assert.equal(twentieth.style['--wave-y'], '94px');
inputs[0].change();
assert.equal(twentieth.removed, true);
assert.equal(saved, null);
assert.equal(scope.backgroundAnimation.retain(wave(), event), false);
saved = 'paint';
vm.runInContext(source, scope);
assert.equal(inputs[1].checked, true); // Restore installation settings from the page.
scope.window.localStorage.getItem = () => {throw new Error('Storage disabled');};
vm.runInContext(source, scope);
assert.equal(inputs[1].checked, true); // Browser storage is never needed.
''', 'background-animation.js')


def test_recording_meter_updates_paint_glow_without_redrawing_trails():
    """Redraw the static trails only when the displayed paint changes."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
let frame, clears = 0, fills = 0, resize;
const properties = () => ({
 setProperty(key, value) {this[key] = value;},
 getPropertyValue(key) {return this[key] || '';},
 removeProperty(key) {delete this[key];},
});
const element = () => ({children: [], style: properties(), dataset: {},
 classList: {add() {}}, append(child) {this.children.push(child);}, remove() {this.removed = true;}});
const pulse = element();
const context = {
 save() {}, restore() {}, translate() {}, rotate() {}, scale() {},
 clearRect() {clears++;}, fillRect() {fills++;},
 createRadialGradient: () => ({addColorStop() {}}),
};
const scope = vm.createContext({
 document: {
  hidden: false, documentElement: {dataset: {}}, querySelectorAll: () => [],
  querySelector: () => null,
  body: {classList: {remove() {}}}, addEventListener() {},
  createElement: tag => tag === 'canvas' ? {...element(), getContext: () => context} : element(),
  getElementById: id => ({eventPulseLayer: pulse, displaySettingsData: {textContent: '{"background_animation":"paint"}'}})[id],
 },
 window: {innerWidth: 1000, innerHeight: 600, addEventListener(name, fn) {if (name === 'resize') resize = fn;},
  matchMedia: () => ({matches: false, addEventListener() {}})},
 Image: class {},
 requestAnimationFrame(fn) {frame = fn; return 1;},
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), scope);
const wave = element();
wave.style.setProperty('--wave-color', '#445566');
wave.style.setProperty('--wave-inner', '#334455');
assert.equal(scope.backgroundAnimation.retain(wave, {latitude: 0, longitude: 180}), true);
const [paint, glow] = pulse.children;
assert.equal(paint.children[0].width, 1000);
assert.equal(glow.style.left, '1000px');
assert.equal(glow.style.color, '#445566');
assert.equal(wave.removed, true);
assert.equal(clears, 1);
assert.equal(fills, 1);
scope.backgroundAnimation.followRecordingOutput(() => .05);
frame(40);
frame(80);
assert.ok(Number(glow.style.opacity) > 0);
assert.equal(clears, 1);
assert.equal(fills, 1);
scope.window.innerWidth = 800;
resize();
assert.equal(paint.children[0].width, 800);
assert.equal(glow.style.left, '800px');
assert.equal(clears, 2);
''', 'background-animation.js')


def test_paint_palette_and_shape_changes_restyle_existing_locations():
    """Apply saved choices, vary colors, and restyle paint without losing a round."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const storage = new Map([
 ['background_animation', 'paint'],
 ['background_palette', 'aurora'],
 ['background_paint_shape', 'watercolor'],
]);
const inputs = ['burst', 'paint'].map(value => ({value, addEventListener(type, fn) {this.change = fn;}}));
const controls = Object.fromEntries(['backgroundPalette', 'backgroundPaintShape', 'backgroundEvents'].map(id =>
 [id, {addEventListener(type, fn) {this.change = fn;}}]));
const scope = vm.createContext({
 document: {
  documentElement: {dataset: {}},
  querySelectorAll: selector => selector.startsWith('input') ? inputs : [],
  querySelector: () => null, body: {classList: {remove() {}}},
  getElementById: id => id === 'displaySettingsData' ? {textContent: JSON.stringify(Object.fromEntries(storage))} : controls[id] || null,
 },
 window: {innerWidth: 1000, innerHeight: 800, addEventListener() {},
  localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
 },
});
const source = fs.readFileSync(process.argv[1], 'utf8');
vm.runInContext(source, scope);
assert.equal(controls.backgroundPalette.value, 'aurora');
assert.equal(controls.backgroundPaintShape.value, 'watercolor');
assert.equal(controls.backgroundEvents.value, 'background');
assert.equal(scope.backgroundAnimation.visible('event'), false);
assert.equal(scope.backgroundAnimation.visible('background'), true);
controls.backgroundEvents.value = 'events';
controls.backgroundEvents.change();
assert.equal(scope.document.documentElement.dataset.animationEvents, 'events');
assert.equal(scope.backgroundAnimation.visible('event'), true);
assert.equal(scope.backgroundAnimation.visible('background'), false);
assert.equal(storage.get('background_events'), undefined);
function wave() {
 return {dataset: {}, classList: {add() {}}, remove() {this.removed = true;},
  style: {'--wave-color': '#123456', '--wave-inner': '#abcdef',
   setProperty(key, value) {this[key] = value;}, getPropertyValue(key) {return this[key];}},
 };
}
const waves = Array.from({length: 19}, (_, index) => {
 const next = wave();
 scope.backgroundAnimation.retain(next, {longitude: index * 10 - 90, latitude: 30});
 return next;
});
assert.equal(new Set(waves.map(w => w.style['--wave-color'])).size, 19);
assert.ok(waves.every(w => w.dataset.paintShape === 'watercolor'));
const aurora = waves[0].style['--wave-color'];
controls.backgroundPalette.value = 'wildflower';
controls.backgroundPalette.change();
assert.notEqual(waves[0].style['--wave-color'], aurora);
assert.equal(storage.get('background_palette'), 'aurora'); // Unsaved previews leave persisted settings alone.
controls.backgroundPaintShape.value = 'spiral';
controls.backgroundPaintShape.change();
assert.ok(waves.every(w => w.dataset.paintShape === 'spiral' && !w.removed));
assert.equal(storage.get('background_paint_shape'), 'watercolor');
controls.backgroundPalette.value = 'natural';
controls.backgroundPalette.change();
assert.equal(waves[0].style['--wave-color'], '#123456');
assert.equal(waves[0].style['--wave-inner'], '#abcdef');
const twentieth = wave();
scope.backgroundAnimation.retain(twentieth, {});
assert.ok(waves.every(w => w.removed)); // Changing choices did not reset the round counter.
assert.equal(twentieth.dataset.paintShape, 'spiral');
controls.backgroundEvents.value = 'background';
controls.backgroundEvents.change();
assert.equal(scope.backgroundAnimation.visible('event'), false);
assert.equal(scope.backgroundAnimation.visible('background'), true);
inputs[0].change();
assert.equal(scope.document.documentElement.dataset.backgroundAnimation, 'burst');
assert.equal(scope.backgroundAnimation.visible('event'), true);
assert.equal(scope.backgroundAnimation.visible('background'), true);
controls.backgroundEvents.value = 'events';
controls.backgroundEvents.change();
assert.equal(scope.backgroundAnimation.visible('event'), true);
assert.equal(scope.backgroundAnimation.visible('background'), true);
controls.backgroundEvents.value = 'background';
controls.backgroundEvents.change();
controls.backgroundPalette.value = 'pastel';
controls.backgroundPalette.change();
const burst = wave();
assert.equal(scope.backgroundAnimation.retain(burst, {}), false);
assert.equal(burst.style['--wave-color'], '#123456');
assert.equal(burst.dataset.paintShape, undefined); // Shapes apply only to retained paint.
inputs[1].change();
controls.backgroundPalette.value = 'random';
controls.backgroundPaintShape.value = 'random';
controls.backgroundPalette.change();
let randomValues = [0.3, 0.4, 0.8, 0.9];
scope.Math = Object.create(Math);
scope.Math.random = () => randomValues.shift();
const randomFirst = wave();
scope.backgroundAnimation.retain(randomFirst, {});
assert.equal(randomFirst.dataset.paintPalette, 'aurora');
assert.equal(randomFirst.dataset.paintShape, 'watercolor');
const randomSecond = wave();
scope.backgroundAnimation.retain(randomSecond, {});
assert.equal(randomSecond.dataset.paintPalette, 'pastel');
assert.equal(randomSecond.dataset.paintShape, 'spiral');
controls.backgroundPaintShape.change();
assert.equal(randomFirst.dataset.paintPalette, 'aurora');
assert.equal(randomFirst.dataset.paintShape, 'watercolor');
assert.equal(randomSecond.dataset.paintPalette, 'pastel');
assert.equal(randomValues.length, 0); // Existing layers never reroll when choices change.
storage.set('background_palette', 'random');
storage.set('background_paint_shape', 'random');
storage.set('background_events', 'both');
vm.runInContext(source, scope);
assert.equal(controls.backgroundPalette.value, 'random');
assert.equal(controls.backgroundPaintShape.value, 'random');
storage.set('background_palette', 'invalid');
storage.set('background_paint_shape', 'invalid');
vm.runInContext(source, scope);
assert.equal(controls.backgroundPalette.value, 'natural');
assert.equal(controls.backgroundPaintShape.value, 'bloom');
assert.equal(controls.backgroundEvents.value, 'both');
assert.equal(scope.backgroundAnimation.visible('event'), true);
assert.equal(scope.backgroundAnimation.visible('background'), true);
storage.set('background_events', 'invalid');
vm.runInContext(source, scope);
assert.equal(controls.backgroundEvents.value, 'background');
assert.equal(scope.backgroundAnimation.visible('event'), false);
assert.equal(scope.backgroundAnimation.visible('background'), true);
''', 'background-animation.js')


def test_murmuration_lifecycle_motion_preferences_and_finite_drawing():
    """Keep one flock loop, pause hidden tabs, and release all resources."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const frames = new Map(), listeners = new Map(), canvases = [];
let nextFrame = 0, strokes = 0;
let nearest = Infinity, farthest = 0;
let centers;
const colors = new Set();
const listen = (type, fn) => listeners.set(type, fn);
const unlisten = type => listeners.delete(type);
const motion = {matches: false, addEventListener: listen, removeEventListener: unlisten};
const context = Object.fromEntries(['setTransform', 'clearRect'].map(name =>
 [name, (...args) => assert.ok(args.every(Number.isFinite), name)]));
Object.assign(context, {beginPath() {}, fill() {strokes++; colors.add(this.fillStyle);},
 clearRect() {centers = Array.from({length: 5}, () => ({x: 0, y: 0}));},
 ellipse(x, y, rx, ry, angle) {
  assert.ok([x, y, rx, ry, angle].every(Number.isFinite));
  const radius = Math.hypot(x - 500, y - 300);
  nearest = Math.min(nearest, radius); farthest = Math.max(farthest, radius);
  const center = centers[strokes % 5];
  center.x += x - 500; center.y += y - 300;
  assert.ok(radius >= 175, 'Cloud overlaps only the edge of the map');
 }});
const scope = vm.createContext({console, getComputedStyle: () => ({color: '#253d40'}),
 requestAnimationFrame(fn) {const id = ++nextFrame; frames.set(id, fn); return id;},
 cancelAnimationFrame(id) {frames.delete(id);},
 window: {innerWidth: 1000, innerHeight: 600, devicePixelRatio: 3,
  matchMedia: () => motion, addEventListener: listen, removeEventListener: unlisten},
 document: {hidden: false, addEventListener: listen, removeEventListener: unlisten,
  getElementById: id => id === 'eventPulseLayer' ? {append(canvas) {canvases.push(canvas);}}
   : id === 'worldMap' ? {getBoundingClientRect: () => ({left: 300, top: 100, width: 400, height: 400})}
   : id === 'mapOceanPath' ? {getTotalLength: () => 2 * Math.PI * 200,
    getScreenCTM: () => ({a: 1, b: 0, c: 0, d: 1, e: 500, f: 300}),
    getPointAtLength: length => ({x: Math.cos(length / 200) * 200, y: Math.sin(length / 200) * 200})} : null,
  createElement: () => ({setAttribute(key, value) {this[key] = value;},
   getContext: () => context, remove() {this.removed = true;}})},
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), scope);
const flock = scope.murmuration;
flock.start(); flock.start();
assert.equal(canvases.length, 1);
assert.equal(canvases[0]['aria-hidden'], 'true');
assert.equal(canvases[0].width, 2000); // Pixel ratio is capped.
assert.equal(frames.size, 1);
const initialAngles = centers.map(center => Math.atan2(center.y, center.x));
for (let now = 0; now < 12000; now += 40) {
 const [id, callback] = frames.entries().next().value;
 frames.delete(id); callback(now);
 assert.equal(frames.size, 1);
}
const turns = centers.map((center, index) => {
 const angle = Math.atan2(center.y, center.x) - initialAngles[index];
 return Math.atan2(Math.sin(angle), Math.cos(angle));
});
assert.ok(turns[0] < -.2 && turns[1] > .2 && turns[2] < -.2 && turns[3] > .2 && turns[4] < -.2,
 'Five flocks travel in opposing directions');
assert.ok(strokes > 5000 * 250);
assert.ok(nearest < 200, 'Some particles drift behind the map edge');
assert.ok(farthest > 300, 'Cloud billows well into the surrounding background');
assert.ok(colors.size > 12, 'Cloud colors evolve over time');
const previousColors = [...colors];
colors.clear(); flock.setPalette('wildflower');
assert.ok([...colors].some(color => !previousColors.includes(color)));
const beforeSlowFrames = strokes;
for (let now = 12080; now < 13500; now += 100) {
 const [id, callback] = frames.entries().next().value;
 frames.delete(id); callback(now);
}
assert.ok(strokes > beforeSlowFrames && strokes - beforeSlowFrames < 20000,
 'A slow renderer keeps animating with less work between input frames');
flock.setVisible(false);
assert.equal(frames.size, 0);
flock.setVisible(true);
assert.equal(frames.size, 1);
const beforePause = strokes;
flock.setPaused(true);
assert.equal(frames.size, 0);
flock.setPalette('aurora');
assert.equal(strokes, beforePause);
flock.setPaused(false);
assert.equal(frames.size, 1);
assert.equal(strokes, beforePause);
scope.document.hidden = true; listeners.get('visibilitychange')();
assert.equal(frames.size, 0);
scope.document.hidden = false; listeners.get('visibilitychange')();
assert.equal(frames.size, 1);
motion.matches = true; listeners.get('change')();
assert.equal(frames.size, 0);
scope.window.innerWidth = 400; listeners.get('resize')();
assert.equal(canvases[0].width, 800);
flock.stop(); flock.stop();
assert.equal(frames.size, 0);
assert.equal(listeners.size, 0);
assert.equal(canvases[0].removed, true);
flock.start();
assert.equal(canvases.length, 2);
assert.equal(frames.size, 0); // Reduced motion also applies at startup.
motion.matches = false; listeners.get('change')();
assert.equal(frames.size, 1);
flock.stop();
''', 'murmuration.js')


def test_murmuration_mode_restores_previews_and_replaces_background_bursts():
    """Restore the saved flock and stop it when another mode is selected."""
    run_node(r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const inputs = ['burst', 'paint', 'murmuration'].map(value =>
 ({value, addEventListener(type, fn) {this.change = fn;}}));
let starts = 0, stops = 0, removed = false;
const scope = vm.createContext({
 murmuration: {start() {starts++;}, stop() {stops++;}},
 document: {documentElement: {dataset: {}}, body: {classList: {remove() {}}},
  querySelectorAll: selector => selector.startsWith('input') ? inputs : [],
  querySelector: () => null,
  getElementById: id => id === 'displaySettingsData'
   ? {textContent: '{"background_animation":"murmuration"}'} : null},
 window: {addEventListener() {}},
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), scope);
assert.equal(starts, 1);
assert.equal(inputs[2].checked, true);
assert.equal(scope.backgroundAnimation.retain({remove() {removed = true;}}, {}), true);
assert.equal(removed, true);
assert.equal(scope.backgroundAnimation.visible('event'), false);
assert.equal(scope.backgroundAnimation.visible('background'), true);
inputs[0].change();
assert.equal(stops, 1);
assert.equal(scope.backgroundAnimation.retain({}, {}), false);
inputs[2].change();
assert.equal(starts, 2);
assert.equal(scope.document.documentElement.dataset.backgroundAnimation, 'murmuration');
''', 'background-animation.js')
