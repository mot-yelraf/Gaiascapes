/* Viewer locale and messages shared with the server-rendered interface. */
const uiLocale = JSON.parse(globalThis.document?.getElementById?.("localeData")?.textContent || "{}");
let uiRegion;
try {
  uiRegion = Intl.getCanonicalLocales(uiLocale.region || "en-US")[0];
} catch {
  uiRegion = "en-US";
}

function uiText(message, values) {
  const translated = Object.hasOwn(uiLocale.messages || {}, message) ? uiLocale.messages[message] : message;
  return values
    ? translated.replace(/\{(\w+)\}/g, (placeholder, key) => Object.hasOwn(values, key) ? values[key] : placeholder)
    : translated;
}

// Keep coordinate storage and map geometry independent of localized display.
const degreeFormats = [0, 2].map(digits => new Intl.NumberFormat(uiRegion, {
  useGrouping: false, minimumFractionDigits: digits, maximumFractionDigits: digits,
}));
function formatDegrees(value, digits, positive, negative) {
  const formatter = degreeFormats[digits ? 1 : 0];
  return `${formatter.format(Math.abs(value))}°${uiText(value >= 0 ? positive : negative)}`;
}

function formatCompassDirection(degrees) {
  const points = uiLocale.compassPoints;
  if (!Number.isFinite(degrees) || !points?.length) return "";
  const bearing = degrees % 360;
  const normalized = bearing < 0 ? bearing + 360 : bearing;
  const sector = Math.floor(normalized / (360 / points.length) + 0.5);
  return points[sector % points.length];
}
