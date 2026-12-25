// Filter panel: accessibility, city and per-mode line filters, their state,
// and how they filter the map's layers.
// Uses: map, HOME_VIEW, stopsMinzoom, MODE_COLORS, ACCESS_COLORS, ACCESS_LABELS (app.js);
// LINES_COPY_IDS, STOPS_COPY_IDS, setMixedStops (highlight.js); updateMapNotice,
// selectionActive, clearSelection (popup.js); collator, BUS_SECTIONS,
// busSection, lineLabels, makeMultiSelect (dropdown.js).

const ACCESS_DEFAULT = { "true": true, "partial": true, "false": false, "unknown": false };
const ACCESS_COUNT_FIELD = {
  "true": "count_accessible",
  "partial": "count_partial",
  "false": "count_inaccessible",
  "unknown": "count_unknown",
};
// A line needs at least this many stops matching the selected accessibility
// criteria to be considered usable — a single matching stop isn't enough to
// board and alight accessibly.
const MIN_MATCHING_STOPS = 2;
document.getElementById("lines-hint").textContent =
  `Une ligne n'est proposée que si au moins ${MIN_MATCHING_STOPS} de ses arrêts ` +
  "correspondent à l'accessibilité choisie (pour pouvoir monter et descendre).";
const MODE_DEFAULT_ON = new Set(["Métro", "RER", "Tramway"]);

// The sidebar starts open in the HTML (so desktop needs no JS at all);
// collapse it where it's stacked above the map (narrow portrait screens,
// same query as style.css) so the map isn't pushed below the fold.
// Keep it in sync on live resizes too (not just at load), in both
// directions — e.g. rotating a tablet from portrait to landscape should
// re-open it, and the reverse should re-collapse it, regardless of
// whatever collapsed/expanded state it happened to be left in (desktop
// also has its own hide/show toggle now, but defaulting to open there
// avoids landing on a collapsed sidebar just by coincidence of whatever
// state the narrower layout left it in).
const sidebarMobileQuery = window.matchMedia(
  "(max-width: 1024px) and (orientation: portrait), (max-width: 1024px) and (min-height: 501px)"
);
function syncSidebarOpenToWidth(isMobile) {
  const sidebar = document.getElementById("sidebar");
  if (isMobile) sidebar.removeAttribute("open");
  else sidebar.setAttribute("open", "");
  // MapLibre ignores the first size change it sees: if this one comes first
  // (Firefox, coming back to the page), the map would keep the open
  // sidebar's height.
  map.resize();
}
syncSidebarOpenToWidth(sidebarMobileQuery.matches);
sidebarMobileQuery.addEventListener("change", e => syncSidebarOpenToWidth(e.matches));


// ── State ────────────────────────────────────────────────────────────────────
let LINES = [];  // records from lines.json
let CITY_LABELS = {};  // INSEE code → "Name (département)", from lines.json
let CITY_BBOXES = {};  // INSEE code → its stops' bounding box, from lines.json
let MIXED_STOPS = {};  // stop_id → {route_id: status}, stops whose lines differ, from lines.json
const accessState = { ...ACCESS_DEFAULT };
const selectedCities = new Set();  // INSEE codes
let cityFilterActive = false;  // whether modes were switched on for it
// A mode on shows its picked lines, or all of them if none is picked.
const modeState = Object.fromEntries(Object.keys(MODE_COLORS).map(mode => [
  mode,
  // lines: the selected labels; labels: route_id → label, of the lines listed.
  { on: MODE_DEFAULT_ON.has(mode), lines: new Set(), labels: new Map() },
]));
// Bus lines left out unless their box at the top of the Bus list is ticked:
// night and evening buses (lines.json's bus_period), which mostly double
// daytime routes, and replacement buses (bus_type), which run only during
// works on the rail line they replace.
const OPTIONAL_BUSES = {
  night: { label: "Inclure les bus de nuit et de soirée", matches: line => Boolean(line.bus_period) },
  replacement: { label: "Inclure les bus de substitution", matches: line => line.bus_type === "replacement" },
};
const includedBuses = new Set();  // OPTIONAL_BUSES keys whose box is ticked

const selectedAccess = () => Object.keys(accessState).filter(k => accessState[k]);

// ── Filtering logic (mirrors apply_filters in the Streamlit app) ─────────────
function lineMatchesAccess(line, access) {
  // Mirror the stops layer: no accessibility criteria selected → nothing matches.
  if (access.length === 0) return false;
  const matchingStops = access.reduce((sum, k) => sum + line[ACCESS_COUNT_FIELD[k]], 0);
  return matchingStops >= MIN_MATCHING_STOPS;
}

// A line serves a city when it has a stop there matching the selected
// accessibility — one stop to board or alight there; it must serve every
// selected city (none selected → any line).
function lineServesCities(line, access, cities = selectedCities) {
  return [...cities].every(code => access.some(k => line.cities[code]?.[k] > 0));
}

const isLeftOut = line => Object.entries(OPTIONAL_BUSES)
  .some(([key, kind]) => !includedBuses.has(key) && kind.matches(line));

function lineMatchesFilters(line, access) {
  return !isLeftOut(line) && lineMatchesAccess(line, access) && lineServesCities(line, access);
}

// Line options offered in a mode's list: filtered by accessibility and
// cities — the map filter then works on selections pruned to these options.
function availableLines(mode) {
  const access = selectedAccess();
  return LINES.filter(l => l.mode === mode && lineMatchesFilters(l, access));
}

function visibleRouteIds() {
  const access = selectedAccess();
  const ids = [];
  for (const line of LINES) {
    const st = modeState[line.mode];
    if (!st?.on) continue;
    if (!lineMatchesFilters(line, access)) continue;
    if (st.lines.size > 0 && !st.lines.has(st.labels.get(line.route_id))) continue;
    ids.push(line.route_id);
  }
  return ids;
}

// The stops whose lines shown on the map (route ids, among the selected
// accessibilities) have different statuses, e.g. Châtelet - Les Halles with
// RER A (partial) and D (not accessible), but not with RER D alone.
// "Inconnu" is ignored: MIXED_STOPS leaves it out (see mixed_stops in
// build_tiles.py).
function mixedStopIds(routeIds, access) {
  const shown = new Set(routeIds);
  return Object.entries(MIXED_STOPS)
    .filter(([, lines]) => new Set(Object.entries(lines)
      .filter(([routeId, status]) => shown.has(routeId) && access.includes(status))
      .map(([, status]) => status)).size > 1)
    .map(([stopId]) => stopId);
}

function applyFilters() {
  // A filter change is a new view of the map: drop any selection, which
  // could otherwise stay highlighted (with its popup and "Revenir à la vue
  // d'ensemble" button) although its line is no longer shown.
  if (selectionActive) clearSelection();
  const ids = visibleRouteIds();
  const access = selectedAccess();
  // Base layers and their highlight copies (highlight.js) share filters.
  for (const id of ["lines", ...LINES_COPY_IDS]) {
    map.setFilter(id, ["in", ["get", "route_id"], ["literal", ids]]);
  }
  for (const id of ["stops", ...STOPS_COPY_IDS]) {
    map.setFilter(id, ["all",
      ["in", ["get", "id"], ["literal", ids]],
      ["in", ["get", "ArRAccessibility"], ["literal", access]],
    ]);
    // Mirror the Streamlit app: no accessibility selected → no stops at all.
    map.setLayoutProperty(id, "visibility", access.length ? "visible" : "none");
  }
  setMixedStops(mixedStopIds(ids, access));
  shownLineCount = ids.length;
  updateMapNotice();  // says so when no line is shown
  syncResetButton();
}

// Lines drawn, for the map notice (none: "Aucune ligne…"); null until the
// first applyFilters, so the notice doesn't show while the page loads.
let shownLineCount = null;
map.on("zoomend", () => updateMapNotice());  // its zoom hint (popup.js, loaded after this file)

// ── Filter panel ─────────────────────────────────────────────────────────────
// One section per filter: build* creates its widgets once, from the state;
// what redraws them is shared by the user's changes and the reset.

// Accessibility ──

const accessBoxes = {};  // status → its checkbox

function buildAccessFilter() {
  const accessDiv = document.getElementById("access");
  for (const [key, color] of Object.entries(ACCESS_COLORS)) {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = accessState[key];
    box.addEventListener("change", () => {
      accessState[key] = box.checked;
      rebuildAllModeOptions();
      applyFilters();
    });
    label.appendChild(box);
    label.insertAdjacentHTML("beforeend",
      ` <span class="swatch" style="background:${color}"></span> ${ACCESS_LABELS[key]}`);
    accessDiv.appendChild(label);
    accessBoxes[key] = box;
  }
}

// Cities ──

// (Re)draws the city filter from selectedCities. Cities match from the
// start of a word, as typing is the way in (~1,300).
function buildCityFilter() {
  const cityCodes = Object.keys(CITY_LABELS)
    .sort((a, b) => collator.compare(CITY_LABELS[a], CITY_LABELS[b]));
  makeMultiSelect(document.getElementById("cities"), cityCodes, selectedCities, onCitiesChange, {
    placeholder: "Filtrer par ville (toutes par défaut)",
    labelOf: code => CITY_LABELS[code],
    wordStart: true,
    closeOnPick: true,
    // Cities combine with "and" (a line must serve them all), unlike lines
    // ("or"): a double arrow between them shows the lines connecting them.
    // An icon, not the "↔" character: its look depends on the fonts, and
    // some lack it.
    separator: '<svg width="14" height="9"><use href="#icon-both-ways" /></svg>',
  });
}

// Selecting a city asks what serves it: every mode is then switched on,
// buses included (off by default only to keep the whole-region view
// readable). Clearing the last city returns to the overview, as the hint
// says — lines picked from a city's list make no sense without it. The
// checkboxes show the change.
function onCitiesChange() {
  const active = selectedCities.size > 0;
  if (active !== cityFilterActive) {
    cityFilterActive = active;
    if (active) for (const st of Object.values(modeState)) st.on = true;
    else resetModes();
  }
  rebuildAllModeOptions();
  applyFilters();
  zoomToCities();
}

// TER lines run far beyond Île-de-France (Normandy, the Loire valley):
// framing them would zoom the map far out.
const ZOOM_EXCLUDED_MODES = new Set(["TER"]);

// The box ([west, south, east, north]) enclosing all the given ones.
function unionBox(boxes) {
  return boxes.reduce((a, b) => [
    Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3]),
  ]);
}

// Frame the map on the lines serving the selected cities — where one can
// go from there, not just the cities — or back to the initial view without
// any. TER lines stay shown, just left out of the framing, unless they're
// all there is. Without any shown line (e.g. only stops of an accessibility
// left unticked), the cities themselves: ticking it then shows their lines
// in place. Never zoomed out so far that stops disappear (stopsMinzoom), as
// a city's network can need on a phone, or for a big city: then centered on
// the cities. Only city changes move the map — a zoom on every click tires.
function zoomToCities() {
  if (selectedCities.size === 0) {
    map.easeTo(HOME_VIEW);
    return;
  }
  const cities = unionBox([...selectedCities].map(code => CITY_BBOXES[code]));
  const shown = new Set(visibleRouteIds());
  const lines = LINES.filter(l => shown.has(l.route_id));
  const framed = lines.filter(l => !ZOOM_EXCLUDED_MODES.has(l.mode));
  const boxes = (framed.length ? framed : lines).map(l => l.bbox);
  const [west, south, east, north] = boxes.length ? unionBox(boxes) : cities;
  const camera = map.cameraForBounds([[west, south], [east, north]], { padding: 40, maxZoom: 14 });
  if (camera.zoom < stopsMinzoom) {
    camera.zoom = stopsMinzoom;
    camera.center = [(cities[0] + cities[2]) / 2, (cities[1] + cities[3]) / 2];
  }
  map.easeTo(camera);
}

// Modes and their lines ──

// Direct references to each mode's row elements (mode names contain
// spaces/accents, so they are not safe to use as DOM ids).
const modeUI = {};  // mode → { row, box, linesDiv }

// One row per mode: its checkbox, then its line list when it's on.
function buildModeRows() {
  const modesDiv = document.getElementById("modes");
  for (const [mode, color] of Object.entries(MODE_COLORS)) {
    const row = document.createElement("div");
    row.className = "mode";
    row.innerHTML =
      `<label class="mode-toggle"><input type="checkbox"><span class="mode-name">${mode}</span>` +
      `<span class="bar" style="background:${color}"></span></label>` +
      '<div class="mode-lines"></div>' +
      '<div class="hint mode-empty">Aucune ligne correspondante</div>';
    const box = row.querySelector("input");
    box.addEventListener("change", () => {
      modeState[mode].on = box.checked;
      syncModeRow(mode);
      applyFilters();
    });
    modeUI[mode] = { row, box, linesDiv: row.querySelector(".mode-lines") };
    modesDiv.appendChild(row);
  }
}

// Show a mode's row as its state: ticked with its line list when on; greyed
// out, with "Aucune ligne correspondante", when no line matches the filters
// (its state is kept for when the filters change again).
function syncModeRow(mode) {
  const { row, box } = modeUI[mode];
  box.checked = modeState[mode].on && !box.disabled;
  row.classList.toggle("on", box.checked);
}

// Rebuild the line list of one mode, pruning selections to the currently
// available options — like Streamlit multiselects. Bus lines are listed in
// sections (busSection: by time of day, night N12 or 4251 whose name may not
// say it, then replacement buses), and a line's name is followed by a badge
// for its service or type, if any (lines.json's bus_service and bus_type).
function rebuildModeOptions(mode, { keepOpen = false } = {}) {
  const st = modeState[mode];
  const lines = availableLines(mode);
  st.labels = lineLabels(lines);
  const names = [...new Set(st.labels.values())].sort(collator.compare);
  for (const name of st.lines) if (!names.includes(name)) st.lines.delete(name);
  const badgeNames = { on_demand: "à la demande", airport: "navette aéroport", seasonal: "ligne saisonnière" };
  const sections = new Map();
  const badges = new Map();
  for (const line of lines) {
    const label = st.labels.get(line.route_id);
    sections.set(label, busSection(line));
    const badge = [line.bus_service, line.bus_type].filter(Boolean).map(key => badgeNames[key]).join(", ");
    if (badge) badges.set(label, badge);
  }
  const header = mode === "Bus" ? optionalBusBoxes() : null;
  makeMultiSelect(modeUI[mode].linesDiv, names, st.lines, applyFilters, {
    placeholder: `Filtrer par ligne (${mode === "Bus" ? "de jour" : "toutes"} par défaut)`,
    badgeOf: name => badges.get(name),
    groups: mode === "Bus" ? Object.values(BUS_SECTIONS) : [],
    groupOf: name => sections.get(name),
    header,
    open: keepOpen,
  });
  const empty = names.length === 0 && !header;
  modeUI[mode].row.classList.toggle("empty", empty);
  modeUI[mode].box.disabled = empty;
  syncModeRow(mode);
}

// At the top of the open Bus list, out of the way until lines are chosen:
// the box including each optional kind of bus, offered only if one of them
// passes the accessibility and city filters (no night bus in Ablis, say).
// Null if none is offered.
function optionalBusBoxes() {
  const access = selectedAccess();
  const boxes = Object.entries(OPTIONAL_BUSES)
    .filter(([, kind]) => LINES.some(l => l.mode === "Bus" && kind.matches(l)
      && lineMatchesAccess(l, access) && lineServesCities(l, access)))
    .map(([key, kind]) => optionalBusBox(key, kind.label));
  if (!boxes.length) return null;
  const header = document.createDocumentFragment();
  header.append(...boxes);
  return header;
}

// Ticking a box rebuilds the list, kept open with the box still focused.
function optionalBusBox(key, text) {
  const label = document.createElement("label");
  label.className = "dropdown-toggle";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = includedBuses.has(key);
  box.addEventListener("change", () => {
    if (box.checked) includedBuses.add(key);
    else includedBuses.delete(key);
    rebuildModeOptions("Bus", { keepOpen: true });
    applyFilters();
    modeUI["Bus"].linesDiv.querySelector(`.dropdown-toggle[data-kind="${key}"] input`).focus();
  });
  label.dataset.kind = key;
  label.append(box, text);  // flex: gap spaces them
  return label;
}

// Every mode's line list follows the accessibility and city filters.
function rebuildAllModeOptions() {
  for (const mode of Object.keys(MODE_COLORS)) rebuildModeOptions(mode);
}

// Reset ──

// The overview's modes: the default ones, no line picked.
function resetModes() {
  for (const [mode, st] of Object.entries(modeState)) {
    st.on = MODE_DEFAULT_ON.has(mode);
    st.lines.clear();
  }
}

function filtersAtDefault() {
  return Object.entries(ACCESS_DEFAULT).every(([key, on]) => accessState[key] === on)
    && selectedCities.size === 0
    && includedBuses.size === 0
    && Object.entries(modeState).every(([mode, st]) =>
      st.on === MODE_DEFAULT_ON.has(mode) && st.lines.size === 0);
}

// "Réinitialiser tous les filtres", at the bottom of the panel: shown only once a
// filter differs from the default view (applyFilters keeps it in sync).
function syncResetButton() {
  document.getElementById("reset-filters").hidden = filtersAtDefault();
}

function resetFilters() {
  const hadCities = selectedCities.size > 0;
  Object.assign(accessState, ACCESS_DEFAULT);
  for (const [key, box] of Object.entries(accessBoxes)) box.checked = accessState[key];
  selectedCities.clear();
  cityFilterActive = false;
  buildCityFilter();
  includedBuses.clear();
  resetModes();
  rebuildAllModeOptions();
  applyFilters();
  if (hadCities) zoomToCities();  // back home, as on removing the last city
}

// ── Page loading ─────────────────────────────────────────────────────────────

function buildSidebar() {
  buildAccessFilter();
  buildCityFilter();
  buildModeRows();
  rebuildAllModeOptions();
  document.getElementById("reset-filters").addEventListener("click", resetFilters);
}
