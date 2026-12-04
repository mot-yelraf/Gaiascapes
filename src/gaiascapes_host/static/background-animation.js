/** Background animation preferences and effects around the map.
 *
 * Paint accumulates for nineteen background location visits; Murmuration flies
 * continuously instead of showing background bursts. Display choices
 * preview immediately and are saved with the installation by the settings form.
 */
(() => {
  const savedSettings = JSON.parse(document.getElementById("displaySettingsData")?.textContent || "{}");
  const inputs = Array.from(document.querySelectorAll('input[name="backgroundAnimation"]'));
  const paletteInput = document.getElementById("backgroundPalette");
  const murmurationPaletteInput = document.getElementById("backgroundMurmurationPalette");
  const shapeInput = document.getElementById("backgroundPaintShape");
  const eventsInput = document.getElementById("backgroundEvents");
  const pulseLayer = document.getElementById("eventPulseLayer");
  const spiralMaskUrl = document.currentScript?.src?.replace(/background-animation\.js.*$/, "paint-spiral.svg");
  const reducedMotion = pulseLayer && window.matchMedia("(prefers-reduced-motion: reduce)");
  const eventChoices = ["background", "events", "both"];
  const palettes = {
    natural: null,
    aurora: ["#269eaa", "#7954bf", "#2aa579", "#dc73aa", "#4289cf"],
    wildflower: ["#e27e6b", "#d7ab42", "#a38bd2", "#cf7194", "#77a36b"],
    pastel: ["#edb59d", "#a8d5bf", "#c5b4e0", "#a7cce7", "#ead798"],
  };
  const shapes = ["bloom", "watercolor", "ribbon", "spiral"];
  let palette = "natural";
  let shape = "bloom";
  const paletteChoices = Object.keys(palettes);
  const paints = [];
  const roundLength = 19;
  let mode = "burst";
  let readRecordingRms = null;
  let recordingFrame = null;
  let lastRecordingSample = null;
  let recordingLevel = 0;
  let paintLayer = null;
  let paintCanvas = null;
  let paintContext = null;
  let paintGlow = null;
  let spiralMask = null;
  let spiralStamp = null;

  function renderRecordingLevel(level) {
    if (mode === "paint") {
      if (paintGlow) {
        const opacity = level ? String(Math.round(level * 70) / 100) : "";
        if (paintGlow.style.opacity !== opacity) paintGlow.style.opacity = opacity;
      } else if (paintLayer) {
        const opacity = level ? String(Math.round((.4 + .42 * level) / .82 * 1000) / 1000) : "";
        if (paintLayer.style.opacity !== opacity) paintLayer.style.opacity = opacity;
      }
    } else if (mode === "murmuration") {
      globalThis.murmuration?.setRecordingLevel?.(level);
    }
  }

  function updateRecordingLevel(now) {
    recordingFrame = null;
    // The Paint glow is already smoothed. Limit its opacity changes to reduce
    // viewport repaint work on desktops that render the page in software.
    const interval = mode === "paint" ? 100 : 1000 / 30;
    const elapsed = lastRecordingSample === null ? interval : now - lastRecordingSample;
    if (elapsed >= interval) {
      lastRecordingSample = now;
      const rms = readRecordingRms();
      // Map -64 to -30 dBFS onto the visual response. Ramp up faster than we fade out.
      const target = rms > 0 ? Math.max(0, Math.min(1, (20 * Math.log10(rms) + 64) / 34)) : 0;
      const timeConstant = target > recordingLevel ? 90 : 300;
      const smoothed = recordingLevel + (target - recordingLevel) * (1 - Math.exp(-elapsed / timeConstant));
      if (!target && smoothed < .005) {
        if (recordingLevel) renderRecordingLevel(0);
        recordingLevel = 0;
        if (rms === null) {
          readRecordingRms = null;
          lastRecordingSample = null;
          return;
        }
      } else {
        recordingLevel = smoothed;
        renderRecordingLevel(recordingLevel);
      }
    }
    recordingFrame = requestAnimationFrame(updateRecordingLevel);
  }

  function syncRecordingResponse() {
    if (document.hidden || reducedMotion.matches) {
      if (recordingFrame !== null) cancelAnimationFrame(recordingFrame);
      recordingFrame = null;
      lastRecordingSample = null;
      recordingLevel = 0;
      renderRecordingLevel(0);
    } else if (readRecordingRms && recordingFrame === null) {
      recordingFrame = requestAnimationFrame(updateRecordingLevel);
    }
  }

  /** Follow the shared recording output until playback and the visual fade finish. */
  function followRecordingOutput(readRms) {
    if (!pulseLayer) return;
    readRecordingRms = readRms;
    syncRecordingResponse();
  }

  if (pulseLayer) {
    document.addEventListener("visibilitychange", syncRecordingResponse);
    reducedMotion.addEventListener("change", syncRecordingResponse);
  }

  function clearPaint() {
    paints.forEach(({wave}) => wave.remove());
    paints.length = 0;
  }

  function applyPalette(wave, index, originalColors, selectedPalette) {
    const colors = palettes[selectedPalette];
    if (!colors) {
      if (originalColors) {
        wave.style.setProperty("--wave-color", originalColors.primary);
        wave.style.setProperty("--wave-inner", originalColors.inner);
      }
      return;
    }
    // Interpolate around the palette to give each of the nineteen visits a shade.
    const position = (index % roundLength) * colors.length / roundLength;
    const lower = Math.floor(position);
    const blend = position - lower;
    const start = parseInt(colors[lower].slice(1), 16);
    const end = parseInt(colors[(lower + 1) % colors.length].slice(1), 16);
    const channels = [16, 8, 0].map(shift => Math.round(
      ((start >> shift) & 255) * (1 - blend) + ((end >> shift) & 255) * blend
    ));
    wave.style.setProperty("--wave-color", `rgb(${channels.join(", ")})`);
    wave.style.setProperty("--wave-inner", colors[(lower + 1) % colors.length]);
  }

  function stylePaint(paint, index) {
    if (palette !== "random") paint.palette = palette;
    if (shape !== "random") paint.shape = shape;
    applyPalette(paint.wave, index, paint.originalColors, paint.palette);
    paint.wave.dataset.paintPalette = paint.palette;
    paint.wave.dataset.paintShape = paint.shape;
    paint.wave.style.setProperty("--paint-angle", `${paint.angle * 180 / Math.PI + 90}deg`);
    // Alternate the irregular outlines and stroke direction between visits.
    paint.wave.style.setProperty("--paint-variation", String(index % 2 ? -1 : 1));
  }

  function drawGradient(context, x, y, radiusX, radiusY, stops) {
    context.save();
    context.translate(x, y);
    context.scale(radiusX, radiusY);
    const gradient = context.createRadialGradient(0, 0, 0, 0, 0, 1);
    stops.forEach(([offset, color]) => gradient.addColorStop(offset, color));
    context.fillStyle = gradient;
    context.fillRect(-1, -1, 2, 2);
    context.restore();
  }

  function drawPaint(paint, index, width, height) {
    const {wave, angle, shape} = paint;
    const color = wave.style.getPropertyValue("--wave-color");
    const inner = wave.style.getPropertyValue("--wave-inner");
    if (!color || !inner) return;
    const scale = Number(wave.style.getPropertyValue("--wave-scale")) || 9;
    const radius = Math.min(width, height) * .075 * scale;
    const context = paintContext;
    context.save();
    context.translate(paint.x, paint.y);
    if (shape !== "bloom") {
      context.rotate(angle + Math.PI / 2);
      if (index % 2) context.scale(-1, 1);
    }
    context.globalAlpha = .82;
    if (shape === "spiral" && spiralStamp && spiralMask.complete && spiralMask.naturalWidth) {
      const stamp = spiralStamp.getContext("2d");
      stamp.clearRect(0, 0, 256, 256);
      drawGradient(stamp, 128, 128, 128, 128, [[0, inner], [.6, color], [1, "transparent"]]);
      stamp.globalCompositeOperation = "destination-in";
      stamp.drawImage(spiralMask, 0, 0, 256, 256);
      stamp.globalCompositeOperation = "source-over";
      context.drawImage(spiralStamp, -radius * .8, -radius * .8, radius * 1.6, radius * 1.6);
    } else if (shape === "watercolor") {
      drawGradient(context, -radius * .28, -radius * .18, radius * .77, radius * .59,
        [[0, inner], [.32, inner], [1, "transparent"]]);
      drawGradient(context, radius * .25, radius * .18, radius * .74, radius * .62,
        [[0, color], [.35, color], [1, "transparent"]]);
    } else if (shape === "ribbon") {
      drawGradient(context, 0, 0, radius, radius / 3.5,
        [[0, inner], [.35, color], [.7, color], [1, "transparent"]]);
    } else {
      drawGradient(context, 0, 0, radius, radius,
        [[0, inner], [.34, color], [.7, color], [1, "transparent"]]);
    }
    context.restore();
  }

  function redrawPaint() {
    if (!paintContext) return;
    // The trail bitmap changes on visits and settings edits. During playback
    // only the small glow under the newest stroke follows the audio.
    const {innerWidth: width, innerHeight: height} = window;
    if (paintCanvas.width !== width) paintCanvas.width = width;
    if (paintCanvas.height !== height) paintCanvas.height = height;
    paintContext.clearRect(0, 0, width, height);
    paintContext.globalCompositeOperation = "screen";
    paints.forEach((paint, index) => drawPaint(paint, index, width, height));
    const latest = paints[paints.length - 1];
    if (latest) {
      paintGlow.style.left = `${Math.max(0, Math.min(width, latest.x))}px`;
      paintGlow.style.top = `${Math.max(0, Math.min(height, latest.y))}px`;
      paintGlow.style.color = latest.wave.style.getPropertyValue("--wave-color");
    }
  }

  function createPaintLayer() {
    paintLayer = document.createElement("div");
    paintLayer.className = "event-paint-layer";
    pulseLayer.append(paintLayer);
    paintCanvas = document.createElement("canvas");
    paintContext = paintCanvas.getContext?.("2d");
    if (paintContext) {
      paintLayer.classList.add("event-paint-layer--raster");
      paintGlow = document.createElement("span");
      paintGlow.className = "event-paint-glow";
      paintLayer.append(paintCanvas);
      pulseLayer.append(paintGlow);
      if (!spiralMask) {
        spiralStamp = document.createElement("canvas");
        spiralStamp.width = spiralStamp.height = 256;
        spiralMask = new Image();
        spiralMask.onload = redrawPaint;
        spiralMask.src = spiralMaskUrl || "/static/paint-spiral.svg";
      }
    }
    renderRecordingLevel(recordingLevel);
  }

  function positionPaint() {
    const bounds = document.getElementById("worldMap")?.getBoundingClientRect();
    const centerX = bounds?.width ? bounds.left + bounds.width / 2 : window.innerWidth / 2;
    const centerY = bounds?.height ? bounds.top + bounds.height / 2 : window.innerHeight / 2;
    const radiusX = (bounds?.width || window.innerWidth) * .53;
    const radiusY = (bounds?.height || window.innerHeight) * .53;
    paints.forEach(paint => {
      paint.x = centerX + Math.cos(paint.angle) * radiusX;
      paint.y = centerY + Math.sin(paint.angle) * radiusY;
      if (!paintContext) {
        paint.wave.style.setProperty("--wave-x", `${paint.x}px`);
        paint.wave.style.setProperty("--wave-y", `${paint.y}px`);
      }
    });
    redrawPaint();
  }

  function applyMode(value) {
    const selected = ["paint", "murmuration"].includes(value) ? value : "burst";
    if (selected !== mode) {
      if (pulseLayer) renderRecordingLevel(0);
      clearPaint();
      paintLayer?.remove();
      paintGlow?.remove();
      paintLayer = null;
      paintCanvas = null;
      paintContext = null;
      paintGlow = null;
      document.querySelectorAll(".event-wave--background").forEach(wave => wave.remove());
      if (!document.querySelector(".event-wave")) {
        document.body.classList.remove("preview-pulse-visible");
      }
    }
    mode = selected;
    if (pulseLayer && recordingLevel) renderRecordingLevel(recordingLevel);
    if (mode === "murmuration") globalThis.murmuration?.start();
    else globalThis.murmuration?.stop();
    document.documentElement.dataset.backgroundAnimation = mode;
    inputs.forEach(input => { input.checked = input.value === mode; });
  }

  /** Consume a background wave for Paint or the continuous flock. */
  function retain(wave, event) {
    if (mode === "murmuration") {
      wave.remove();
      return true;
    }
    if (mode === "burst") {
      // Sample once per wave instead of invalidating its keyframes every frame.
      if (recordingLevel) wave.style.setProperty("--wave-response", recordingLevel.toFixed(3));
      return false;
    }
    if (paints.length === roundLength) clearPaint();
    const longitude = Number(event?.longitude ?? 0);
    const latitude = Number(event?.latitude ?? 0);
    // Stretch each location out to the map's perimeter, leaving its center clear.
    const angle = Math.atan2(-latitude / 90, longitude / 180);
    wave.classList.add("event-wave--paint");
    if (pulseLayer) {
      if (!paintLayer) createPaintLayer();
      if (paintContext) wave.remove();
      else paintLayer.append(wave);
    }
    const paint = {wave, angle,
      palette: palette === "random" ? paletteChoices[Math.floor(Math.random() * paletteChoices.length)] : palette,
      shape: shape === "random" ? shapes[Math.floor(Math.random() * shapes.length)] : shape,
      originalColors: {
      primary: wave.style.getPropertyValue("--wave-color"),
      inner: wave.style.getPropertyValue("--wave-inner"),
    }};
    paints.push(paint);
    stylePaint(paint, paints.length - 1);
    positionPaint();
    return true;
  }

  applyMode(savedSettings.background_animation);
  inputs.forEach(input => input.addEventListener("change", () => applyMode(input.value)));

  function loadChoice(input, key, valid, fallback) {
    const saved = savedSettings[key];
    const selected = valid.includes(saved) ? saved : fallback;
    if (input) input.value = selected;
    return selected;
  }

  palette = loadChoice(paletteInput, "background_palette", [...paletteChoices, "random"], "natural");
  const murmurationPalette = loadChoice(murmurationPaletteInput, "background_murmuration_palette", [...paletteChoices, "random"], "aurora");
  globalThis.murmuration?.setPalette?.(murmurationPalette);
  murmurationPaletteInput?.addEventListener("change", () => {
    globalThis.murmuration?.setPalette?.(murmurationPaletteInput.value);
  });
  shape = loadChoice(shapeInput, "background_paint_shape", [...shapes, "random"], "bloom");
  let eventSelection = loadChoice(eventsInput, "background_events", eventChoices, "background");
  function applyEventSelection() {
    document.documentElement.dataset.animationEvents = eventSelection;
    globalThis.murmuration?.setVisible?.(eventSelection !== "events");
    document.body.classList.remove("preview-pulse-visible");
  }
  applyEventSelection();
  eventsInput?.addEventListener("change", () => {
    eventSelection = eventChoices.includes(eventsInput.value) ? eventsInput.value : "background";
    applyEventSelection();
  });

  /** Whether a cue's color effect is included in the current display filter. */
  function visible(role) {
    return mode === "burst" || eventSelection === "both" || (eventSelection === "background" ? role === "background" : role !== "background");
  }

  function updatePaintChoices() {
    palette = [...paletteChoices, "random"].includes(paletteInput?.value) ? paletteInput.value : "natural";
    shape = [...shapes, "random"].includes(shapeInput?.value) ? shapeInput.value : "bloom";
    paints.forEach(stylePaint);
    redrawPaint();
  }
  paletteInput?.addEventListener("change", updatePaintChoices);
  shapeInput?.addEventListener("change", updatePaintChoices);
  window.addEventListener("resize", positionPaint);
  const map = document.getElementById("worldMap");
  if (map && typeof ResizeObserver !== "undefined") new ResizeObserver(positionPaint).observe(map);
  globalThis.backgroundAnimation = {retain, visible, followRecordingOutput};
})();
