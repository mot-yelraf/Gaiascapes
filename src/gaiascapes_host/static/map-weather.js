// Fetch current weather layers and project them onto the SVG world map.
(() => {
  const radarIndex = "https://api.rainviewer.com/public/weather-maps.json";
  const tileHost = "https://tilecache.rainviewer.com";
  const zoom = 2;
  const tileCount = 2 ** zoom;
  const tileSize = 256;
  const mosaicSize = tileCount * tileSize;
  const maxMercatorLatitude = 85.05112878;
  const maxFrameAge = 30 * 60 * 1000;
  const minute = 60000;
  const rotation = ["radar", "satellite", "rain_thunder", "wind", "temperature"];
  const radarCredit = ["RainViewer", "https://www.rainviewer.com/"];
  const modelCredit = ["NOAA GFS · Unidata", "https://www.nco.ncep.noaa.gov/pmb/products/gfs/"];
  const overlays = {
    radar: {label: "Radar", credit: radarCredit, resource: "radar"},
    satellite: {label: "Satellite", credit: ["NOAA nowCOAST", "https://nowcoast.noaa.gov/"], resource: "satellite"},
    rain_thunder: {label: "Rain/Thunder", credit: radarCredit, resource: "radar"},
    wind: {label: "Wind", credit: modelCredit, resource: "wind",
      scale: {metric: ["0", "30 m/s"], imperial: ["0", "67 mph"], colors: ["#440154", "#414387", "#2a778e", "#22a784", "#77d153", "#fde725"]}},
    temperature: {label: "Temperature", credit: modelCredit, resource: "temperature",
      scale: {metric: ["−40", "50 °C"], imperial: ["−40", "122 °F"], colors: ["#00008f", "#004fff", "#0fffef", "#d7ff27", "#ff6300", "#8c0000"]}},
  };

  async function fetchRadarFrame(previousFrame, signal) {
    const options = {signal, referrerPolicy: "no-referrer"};
    const response = await fetch(radarIndex, options);
    if (!response.ok) throw new Error("Radar index unavailable");
    const index = await response.json();
    const latest = index.radar?.past?.reduce((newest, frame) => {
      if (!Number.isSafeInteger(frame?.time) || !/^\/v2\/radar\/[a-z0-9]+$/i.test(frame.path)) return newest;
      return !newest || frame.time > newest.time ? frame : newest;
    }, null);
    if (index.host !== tileHost || !latest || Date.now() - latest.time * 1000 > maxFrameAge) {
      throw new Error("Recent radar unavailable");
    }
    if (latest.time === previousFrame?.time && latest.path === previousFrame.path) return previousFrame;

    const mosaic = document.createElement("canvas");
    mosaic.width = mosaic.height = mosaicSize;
    const context = mosaic.getContext("2d");
    await Promise.all(Array.from({length: tileCount ** 2}, async (_, index) => {
      const x = index % tileCount;
      const y = Math.floor(index / tileCount);
      const tile = await fetch(`${tileHost}${latest.path}/${tileSize}/${zoom}/${x}/${y}/2/1_1.png`, options);
      if (!tile.ok) throw new Error("Radar tile unavailable");
      const image = await createImageBitmap(await tile.blob());
      try {
        context.drawImage(image, x * tileSize, y * tileSize, tileSize, tileSize);
      } finally {
        image.close();
      }
    }));
    return {...latest, width: mosaicSize, height: mosaicSize, mercator: true,
      pixels: context.getImageData(0, 0, mosaicSize, mosaicSize).data};
  }

  const satelliteWms = "https://nowcoast.noaa.gov/geoserver/observations/satellite/ows";
  const satelliteLayer = "global_longwave_imagery_mosaic";
  const satelliteMaxAge = 180 * minute;

  async function geographicRaster(response, time) {
    if (!Number.isSafeInteger(time)) throw new Error("Missing weather frame time");
    const image = await createImageBitmap(await response.blob());
    try {
      const canvas = document.createElement("canvas");
      canvas.width = image.width;
      canvas.height = image.height;
      const context = canvas.getContext("2d");
      context.drawImage(image, 0, 0);
      return {time, width: canvas.width, height: canvas.height, pixels: context.getImageData(0, 0, canvas.width, canvas.height).data};
    } finally {
      image.close();
    }
  }

  async function fetchSatellite(previous, signal) {
    const options = {signal, referrerPolicy: "no-referrer"};
    const response = await fetch(`${satelliteWms}?service=WMS&version=1.3.0&request=GetCapabilities`, options);
    if (!response.ok) throw new Error("Satellite index unavailable");
    const index = new DOMParser().parseFromString(await response.text(), "application/xml");
    const layer = Array.from(index.getElementsByTagNameNS("*", "Layer")).find((item) =>
      Array.from(item.children).some((child) => child.localName === "Name" && child.textContent === satelliteLayer));
    const dimension = Array.from(layer?.children || []).find((child) =>
      child.localName === "Dimension" && child.getAttribute("name") === "time");
    const stamp = dimension?.getAttribute("default");
    const time = Date.parse(stamp) / 1000;
    if (!Number.isSafeInteger(time) || Date.now() - time * 1000 > satelliteMaxAge) {
      throw new Error("Recent satellite imagery unavailable");
    }
    if (previous?.time === time) return previous;
    const query = new URLSearchParams({service: "WMS", version: "1.1.1", request: "GetMap",
      layers: satelliteLayer, styles: "", srs: "EPSG:4326", bbox: "-180,-90,180,90",
      width: "720", height: "360", format: "image/png", transparent: "true", time: stamp});
    const image = await fetch(`${satelliteWms}?${query}`, options);
    if (!image.ok) throw new Error("Satellite image unavailable");
    return geographicRaster(image, time);
  }

  async function fetchModel(kind, previous, signal) {
    const response = await fetch(`/api/weather/model/${kind}`, {signal});
    const time = Number(response.headers.get("X-Weather-Time"));
    if (!response.ok || time <= 0) throw new Error("Model map unavailable");
    return previous?.time === time ? previous : geographicRaster(response, time);
  }

  async function fetchLightning(previous, signal) {
    const response = await fetch("/api/weather/lightning", {signal});
    if (!response.ok) throw new Error("Lightning observations unavailable");
    const {flashes} = await response.json();
    return {time: Date.now() / 1000, flashes};
  }

  async function fetchWindVectors(previous, signal) {
    const response = await fetch("/api/weather/wind-vectors", {signal});
    if (!response.ok) throw new Error("Wind vectors unavailable");
    return response.json();
  }

  const resources = {
    radar: {load: fetchRadarFrame, interval: 5 * minute, expire: maxFrameAge},
    satellite: {load: fetchSatellite, interval: 10 * minute, expire: satelliteMaxAge},
    wind: {load: fetchModel.bind(null, "wind"), interval: 10 * minute, expire: 8 * 60 * minute},
    windVectors: {load: fetchWindVectors, interval: 10 * minute, expire: 8 * 60 * minute},
    temperature: {load: fetchModel.bind(null, "temperature"), interval: 10 * minute, expire: 8 * 60 * minute},
    lightning: {load: fetchLightning, interval: minute, expire: 3 * minute},
  };

  globalThis.createMapWeather = ({layer, incoming, outgoing, reveal, lightningLayer, windTrails,
    credit, source, status, scale, scaleLow, scaleHigh, selector, inverseProject, projectOffset,
    createSvg, project, imperial, text}) => {
    const canvas = document.createElement("canvas");
    const left = Number(layer.getAttribute("x"));
    const top = Number(layer.getAttribute("y"));
    canvas.width = Number(layer.getAttribute("width"));
    canvas.height = Number(layer.getAttribute("height"));
    const centerX = left + canvas.width / 2;
    const revealRadius = Math.hypot(canvas.width, canvas.height) / 2 + 1;
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    const context = canvas.getContext("2d");
    const timeFormat = new Intl.DateTimeFormat(document.documentElement.lang || undefined, {
      hour: "numeric", minute: "2-digit", timeZoneName: "short",
    });
    const cache = Object.fromEntries(Object.keys(resources).map((name) => [name, {}]));
    let active = "off";
    let displayed = "off";
    let rotationTimer;
    let renderedFrame;
    let revealFrame = null;

    function finishReveal() {
      if (revealFrame === null) return;
      cancelAnimationFrame(revealFrame);
      revealFrame = null;
      incoming.removeAttribute("clip-path");
      outgoing.replaceChildren();
    }

    function startReveal() {
      finishReveal();
      if (reducedMotion.matches || document.hidden) return;
      // Keep the previous weather outside the same circle used to reveal the new layer.
      for (const element of [layer, lightningLayer]) {
        if (!element.hasAttribute("href") && !element.hasChildNodes()) continue;
        const snapshot = element.cloneNode(true);
        snapshot.removeAttribute("id");
        outgoing.append(snapshot);
      }
      reveal.setAttribute("r", "0");
      incoming.setAttribute("clip-path", "url(#mapWeatherRevealClip)");
      let started;
      function step(now) {
        started ??= now;
        const progress = (now - started) / 650;
        if (progress >= 1) {
          finishReveal();
          return;
        }
        const eased = progress * progress * (3 - 2 * progress);
        reveal.setAttribute("r", (eased * revealRadius).toFixed(2));
        revealFrame = requestAnimationFrame(step);
      }
      revealFrame = requestAnimationFrame(step);
    }

    function renderRaster(frame) {
      if (frame === renderedFrame) return;
      renderedFrame = frame;
      if (!frame) {
        layer.removeAttribute("href");
        return;
      }
      const output = context.createImageData(canvas.width, canvas.height);
      for (let y = 0; y < canvas.height; y += 1) {
        const {latitude, longitude} = inverseProject(centerX, top + y + .5);
        if (frame.mercator && Math.abs(latitude) > maxMercatorLatitude) continue;
        const halfWidth = projectOffset(180, latitude).x - centerX;
        const sourceY = frame.mercator
          ? (1 - Math.asinh(Math.tan(latitude * Math.PI / 180)) / Math.PI) / 2
          : (90 - latitude) / 180;
        const sourceRow = Math.min(frame.height - 1, Math.max(0, Math.floor(sourceY * frame.height)));
        const centerTurn = (longitude + 180) / 360;
        for (let x = 0; x < canvas.width; x += 1) {
          const offset = (left + x + .5 - centerX) / halfWidth;
          if (Math.abs(offset) > 1) continue;
          const turn = (centerTurn + offset / 2 + 1) % 1;
          const pixel = (sourceRow * frame.width + Math.floor(turn * frame.width)) * 4;
          const target = (y * canvas.width + x) * 4;
          output.data[target] = frame.pixels[pixel];
          output.data[target + 1] = frame.pixels[pixel + 1];
          output.data[target + 2] = frame.pixels[pixel + 2];
          output.data[target + 3] = frame.pixels[pixel + 3];
        }
      }
      context.putImageData(output, 0, 0);
      layer.setAttribute("href", canvas.toDataURL());
    }

    function renderLightning() {
      const latest = cache.lightning.frame;
      lightningLayer.replaceChildren();
      if (displayed !== "rain_thunder" || !latest) return;
      const cutoff = Date.now() / 1000 - 15 * 60;
      const drawn = new Set();
      const markers = document.createDocumentFragment();
      for (const {latitude, longitude, timestamp} of latest.flashes) {
        if (timestamp < cutoff) continue;
        const {x, y} = project(longitude, latitude);
        const cell = `${Math.round(x / 4)},${Math.round(y / 4)}`;
        if (drawn.has(cell)) continue;
        drawn.add(cell);
        markers.append(createSvg("path", {d: "M1 -4 L-2 1 H0 L-1 4 L3 -1 H1 Z", transform: `translate(${x} ${y})`}));
      }
      lightningLayer.append(markers);
    }

    function render(reproject = false) {
      const overlay = overlays[active];
      credit.hidden = !overlay;
      scale.hidden = true;
      const entry = overlay && cache[overlay.resource];
      const next = entry?.frame;
      if (reproject) {
        finishReveal();
        renderedFrame = null;
      }
      if (!overlay || next || entry.failed) {
        if (!reproject && (active !== displayed || (!renderedFrame && next))
            && (next || renderedFrame || lightningLayer.hasChildNodes())) startReveal();
        displayed = active;
        renderRaster(next);
      } else if (reproject || displayed === active) {
        renderRaster(cache[overlays[displayed]?.resource]?.frame);
      }
      renderLightning();
      const vectors = cache.windVectors;
      const windField = active === "wind" && entry.frame && vectors.frame?.time === entry.frame.time
        ? vectors.frame : null;
      windTrails.setField(windField);
      if (!overlay) return;
      source.textContent = text(overlay.credit[0]);
      source.href = overlay.credit[1];
      const label = text(overlay.label);
      const detail = entry.frame
        ? text(overlay.scale ? "Valid {time}" : "Frame {time}", {time: timeFormat.format(entry.frame.time * 1000)})
        : text(entry.failed ? "Unavailable" : "Loading…");
      const flashes = cache.lightning;
      let lightningStatus = "";
      if (active === "rain_thunder") {
        lightningStatus = flashes.frame ? text("Lightning from this installation (15 min)")
          : text(flashes.failed ? "Lightning unavailable" : "Loading lightning…");
      }
      const windStatus = active === "wind" && !windField && vectors.failed ? text("Wind animation unavailable") : "";
      const description = [label, detail, lightningStatus, windStatus].filter(Boolean).join(" · ");
      if (status.textContent !== description) status.textContent = description;
      if (overlay.scale && entry.frame) {
        const units = imperial() ? overlay.scale.imperial : overlay.scale.metric;
        scaleLow.textContent = units[0];
        scaleHigh.textContent = units[1];
        scale.style.setProperty("--weather-scale", `linear-gradient(to right, ${overlay.scale.colors.join(",")})`);
        scale.hidden = false;
      }
    }

    async function refresh(name) {
      const entry = cache[name];
      const resource = resources[name];
      const now = Date.now();
      if (entry.frame && now - entry.frame.time * 1000 > resource.expire) entry.frame = undefined;
      if (entry.pending || now - (entry.lastAttempt ?? -Infinity) < (entry.failed ? minute : resource.interval)) return;
      const controller = new AbortController();
      entry.pending = controller;
      entry.lastAttempt = now;
      entry.failed = false;
      const timeout = setTimeout(() => controller.abort(), 20000);
      try {
        const next = await resource.load(entry.frame, controller.signal);
        if (entry.pending === controller) entry.frame = next;
      } catch {
        if (entry.pending === controller) entry.failed = true;
      } finally {
        clearTimeout(timeout);
        controller.abort();
        if (entry.pending === controller) {
          entry.pending = null;
          if (overlays[active]?.resource === name || (active === "rain_thunder" && name === "lightning")
              || (active === "wind" && name === "windVectors")) render();
        }
      }
    }

    function updateActive() {
      if (selector.value === "rotate") {
        Object.keys(resources).forEach(refresh);
      } else if (active !== "off") {
        refresh(overlays[active].resource);
        if (active === "wind") refresh("windVectors");
        if (active === "rain_thunder") refresh("lightning");
      }
      render();
    }

    function updateSelection() {
      clearInterval(rotationTimer);
      active = selector.value;
      if (active === "rotate") {
        active = rotation[0];
        rotationTimer = setInterval(() => {
          active = rotation[(rotation.indexOf(active) + 1) % rotation.length];
          updateActive();
        }, 23000);
      }
      if (active === "off") {
        Object.values(cache).forEach((entry) => {
          if (!entry.pending) return;
          entry.pending.abort();
          entry.pending = null;
          entry.lastAttempt = undefined;
        });
      }
      updateActive();
    }

    selector.addEventListener("change", updateSelection);
    reducedMotion.addEventListener("change", finishReveal);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) finishReveal();
    });
    updateSelection();
    setInterval(updateActive, 30000);
    return {render() {
      render(true);
      windTrails.resetProjection();
    }};
  };
})();
