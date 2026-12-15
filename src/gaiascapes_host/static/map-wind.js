// Advect short trails through the GFS surface wind field in geographic coordinates.
(() => {
  const degrees = Math.PI / 180;
  const latitudeLimit = 88;
  const trailCount = 650;
  const frameInterval = 1000 / 30;

  function sampleWind(field, longitude, latitude) {
    // CoverageJSON provides cell centers west to east and south to north.
    const column = ((longitude + 180) * field.width / 360 + field.width - .5) % field.width;
    const row = Math.max(0, Math.min(field.height - 1, (latitude + 90) * field.height / 180 - .5));
    const x = Math.floor(column), y = Math.floor(row);
    const xNext = (x + 1) % field.width;
    const bottom = y * field.width, top = Math.min(y + 1, field.height - 1) * field.width;
    const fx = column - x, fy = row - y;
    const east = blend(field.east), north = blend(field.north);
    return Number.isFinite(east) && Number.isFinite(north) ? {east, north} : null;

    function blend(component) {
      const a = component[bottom + x], b = component[bottom + xNext];
      const c = component[top + x], d = component[top + xNext];
      if (a === null || b === null || c === null || d === null) return NaN;
      return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
    }
  }

  function advance(field, particle, seconds) {
    const wind = sampleWind(field, particle.longitude, particle.latitude);
    // Exaggerate wind motion for visibility, preserving direction and relative speed.
    if (!wind || Math.abs(wind.east) + Math.abs(wind.north) < .4) return null;
    const step = seconds * .85;
    const latitude = particle.latitude + wind.north * step;
    if (Math.abs(latitude) > latitudeLimit) return null;
    const longitude = particle.longitude + wind.east * step / Math.cos(particle.latitude * degrees);
    return {latitude, longitude: ((longitude + 540) % 360) - 180};
  }

  globalThis.createMapWindTrails = (canvas, project) => {
    const surface = canvas.parentElement;
    const context = canvas.getContext("2d");
    const left = Number(surface.getAttribute("x"));
    const top = Number(surface.getAttribute("y"));
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    let field = null;
    let frame = null;
    let previousTime;
    let particles = [];

    function seed() {
      const latitude = Math.asin(Math.random() * 2 - 1) / degrees * latitudeLimit / 90;
      const longitude = Math.random() * 360 - 180;
      return {latitude, longitude, point: project(longitude, latitude), life: .4 + Math.random() * 2.6};
    }

    function drawSegment(start, end) {
      // Omit segments that cross the active projection's longitude seam.
      if (Math.abs(end.x - start.x) > 50) return false;
      context.moveTo(start.x - left, start.y - top);
      context.lineTo(end.x - left, end.y - top);
      return true;
    }

    function drawArrows() {
      context.beginPath();
      for (let latitude = -75; latitude <= 75; latitude += 15) {
        for (let longitude = -172.5; longitude < 180; longitude += 15) {
          const next = advance(field, {longitude, latitude}, .45);
          if (!next) continue;
          const start = project(longitude, latitude);
          const end = project(next.longitude, next.latitude);
          if (!drawSegment(start, end)) continue;
          const angle = Math.atan2(end.y - start.y, end.x - start.x);
          const tip = Math.min(3, Math.hypot(end.x - start.x, end.y - start.y) * .55);
          for (const side of [-.65, .65]) {
            context.moveTo(end.x - left, end.y - top);
            context.lineTo(end.x - left - tip * Math.cos(angle + side), end.y - top - tip * Math.sin(angle + side));
          }
        }
      }
      context.stroke();
    }

    function animate(now) {
      frame = requestAnimationFrame(animate);
      const elapsed = now - (previousTime ?? now - frameInterval);
      if (elapsed < frameInterval - 1) return;
      previousTime = now;
      const seconds = Math.min(.08, elapsed / 1000);
      context.globalCompositeOperation = "destination-in";
      context.fillStyle = `rgba(0, 0, 0, ${.87 ** (elapsed / frameInterval)})`;
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.globalCompositeOperation = "source-over";
      context.beginPath();
      particles = particles.map((particle) => {
        const next = particle.life > seconds && advance(field, particle, seconds);
        if (!next) return seed();
        const point = project(next.longitude, next.latitude);
        drawSegment(particle.point, point);
        return {...next, point, life: particle.life - seconds};
      });
      context.stroke();
    }

    function restart() {
      if (frame !== null) cancelAnimationFrame(frame);
      frame = null;
      previousTime = undefined;
      context.clearRect(0, 0, canvas.width, canvas.height);
      const visible = Boolean(field) && !document.hidden;
      surface.setAttribute("display", visible ? "inline" : "none");
      if (!visible) return;
      context.strokeStyle = "rgba(233, 252, 255, .78)";
      context.lineWidth = 1;
      context.lineCap = "round";
      if (reducedMotion.matches) {
        drawArrows();
      } else {
        particles = Array.from({length: trailCount}, seed);
        frame = requestAnimationFrame(animate);
      }
    }

    reducedMotion.addEventListener("change", restart);
    document.addEventListener("visibilitychange", restart);
    return {
      setField(next) {
        if (field === next) return;
        field = next;
        restart();
      },
      resetProjection: restart,
    };
  };
})();
