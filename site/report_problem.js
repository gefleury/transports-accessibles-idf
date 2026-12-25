// Problem report page (signaler-un-probleme.html): asks for the line, and
// where it matters the station ("gare") and where the problem is, then shows
// whom to contact.
// Data: site/data/contacts.json (src/build_contacts.py) for the contacts,
// and site/data/lines.json (src/build_tiles.py) for the lines' names and
// modes.
// Uses: collator, BUS_SECTIONS, busSection, lineLabels, makeMultiSelect (dropdown.js).

const MODES = ["Métro", "RER", "Tramway", "Transilien", "TER", "Bus", "Navette aéroport", "Autre"];
// Where the problem is, asked only where it changes whom to contact: on
// lines whose stations are run by several companies (RER A, B, D), and on
// buses (the stop itself is the road manager's).
const RAIL_PLACES = {
  station: "Dans la gare (ascenseur, accès au quai, espace entre le train et le quai, assistance…)",
  board: "À bord du train",
};
const BUS_PLACES = {
  stop: "À l'arrêt (trottoir impraticable, abribus qui gêne le passage, quai trop bas…)",
  board: "À bord du bus (montée et descente, rampe, conducteur qui ne s'arrête pas…)",
};

const $ = id => document.getElementById(id);

let CONTACTS = {};  // contacts.json
let LINES = [];  // lines.json records
const answers = { mode: null, line: null, station: null, place: null };
// Phone numbers are links to call them only on phones: small touch screens,
// in portrait or landscape (tablets and computers show them as text).
const CAN_CALL = window.matchMedia(
  "(hover: none) and (pointer: coarse) and (max-width: 600px), " +
  "(hover: none) and (pointer: coarse) and (max-height: 500px)"
).matches;

// The operators to contact, in order. On RER A, B and D, a station problem
// (including the gap between train and platform) goes to the station's
// operator; on board, to the companies running the trains (both on RER A and
// B, the station's first).
function operatorsFor(lineId, station, place) {
  const trainOperators = CONTACTS.shared_lines[lineId] ?? [CONTACTS.lines[lineId]];
  const stationOperator = CONTACTS.stations[lineId]?.[station];
  if (!stationOperator) return trainOperators;
  if (place === "station") return [stationOperator];
  if (!CONTACTS.shared_lines[lineId]) return trainOperators;
  return [...new Set([stationOperator, ...trainOperators])];
}

// ── Questions ────────────────────────────────────────────────────────────────

// A list of [value, label] options, after a placeholder shown in the closed
// list only (hidden from the open one).
function fillSelect(select, options, placeholder) {
  const first = new Option(placeholder, "", true, true);
  Object.assign(first, { disabled: true, hidden: true });
  select.replaceChildren(first);
  for (const [value, label] of options) select.append(new Option(label, value));
}

function radios(container, name, choices, onPick) {
  container.replaceChildren();
  for (const [value, label] of Object.entries(choices)) {
    const input = Object.assign(document.createElement("input"), { type: "radio", name, value });
    input.addEventListener("change", () => onPick(value));
    const wrap = document.createElement("label");
    wrap.append(input, label);
    container.append(wrap);
  }
}

function buildModes() {
  const modes = MODES.filter(mode => LINES.some(line => line.mode === mode));
  fillSelect($("mode"), modes.map(mode => [mode, mode]), "Choisir un mode");
}

function pickMode(mode) {
  answers.mode = mode;
  // One entry per label: lines of the same name and network (e.g. TER
  // Normandie's) have the same contacts.
  const lines = LINES.filter(line => line.mode === mode);
  const labelOf = lineLabels(lines);
  const byLabel = new Map();  // label → line
  for (const line of lines) {
    if (!byLabel.has(labelOf.get(line.route_id))) byLabel.set(labelOf.get(line.route_id), line);
  }
  const labels = [...byLabel.keys()].sort(collator.compare);
  // Bus lines, too many to scroll through, in a list that can be typed into
  // (on phones too), in sections as on the map (replacement buses too).
  const isBus = mode === "Bus";
  $("line").hidden = isBus;
  $("bus-line").hidden = !isBus;
  if (isBus) {
    const picked = new Set();
    makeMultiSelect($("bus-line"), labels, picked,
      () => pickLine(byLabel.get([...picked][0])?.route_id ?? null), {
        placeholder: "Choisir ou taper un numéro de ligne",
        groups: Object.values(BUS_SECTIONS),
        groupOf: label => busSection(byLabel.get(label)),
        wordStart: true,
        single: true,
      });
  } else {
    fillSelect($("line"), labels.map(label => [byLabel.get(label).route_id, label]), "Choisir une ligne");
  }
  $("q-line").hidden = !mode;
  pickLine(null);
}

function pickLine(lineId) {
  Object.assign(answers, { line: lineId, station: null, place: null });
  const stations = CONTACTS.stations[lineId];
  $("q-station").hidden = !stations;
  if (stations) {
    fillSelect($("station"), Object.keys(stations).sort(collator.compare).map(name => [name, name]),
      "Choisir une gare");
  }
  // On a line with stations, where the problem is comes after the station.
  const places = stations ? RAIL_PLACES : answers.mode === "Bus" && lineId ? BUS_PLACES : null;
  $("q-where").hidden = !places || Boolean(stations);
  if (places) radios(document.querySelector("#q-where .choices"), "place", places, pickPlace);
  render();
}

function pickStation(station) {
  answers.station = station;
  $("q-where").hidden = false;
  render();
}

function pickPlace(place) {
  answers.place = place;
  render();
}

// Whether the answers are enough to know whom to contact.
function complete() {
  const { mode, line, station, place } = answers;
  if (!line) return false;
  if (CONTACTS.stations[line]) return Boolean(station && place);
  if (mode === "Bus") return Boolean(place);
  return true;
}

// ── Contacts ─────────────────────────────────────────────────────────────────

const IDFM = "Île-de-France Mobilités";
// Why contact Île-de-France Mobilités about a bus stop.
const IDFM_AT_STOP = "Île-de-France Mobilités organise les transports de la région et suit la mise en accessibilité des arrêts de bus.";
const STEP_TITLES = {
  accessibility: "Signalez votre problème au service dédié à l'accessibilité",
  general: "Vous pouvez aussi joindre le service client",
  social: "Faites-vous entendre sur les réseaux sociaux",
  recourse: "Pas de réponse ou une réponse qui ne vous convient pas ?",
};
const DEFENDER = "Défenseur des droits";
const MEDIATION_NOTE = "Si après réclamation écrite aux services concernés, vous n'avez " +
  "pas obtenu de réponse ou si la réponse ne vous convient pas, vous pouvez saisir gratuitement " +
  "le médiateur.";
const DISCRIMINATION_NOTE = "En cas de discrimination liée à votre handicap, vous pouvez " +
  "saisir le Défenseur des droits. L'association APF France handicap peut aussi vous aider à " +
  "faire valoir vos droits.";
// Operator names that take an article in a sentence.
const ARTICLES = { RATP: "la", SNCF: "la" };
// Order of the service client contacts: phone first.
const KIND_ORDER = ["phone", "email", "form", "website"];

// Whose contacts to show, in order, each as {who, accessibility, general,
// mediation, social}: the line (its own social network accounts), the operators' groups
// (RATP, SNCF) and the operators themselves, then Île-de-France Mobilités.
function contactSources(operatorNames) {
  const sources = new Map();
  const add = (who, contacts) => {
    const source = sources.get(who) ?? { who, accessibility: [], general: [], mediation: [], social: [] };
    for (const key of ["accessibility", "general", "mediation", "social"]) {
      source[key].push(...(contacts[key] ?? []));
    }
    sources.set(who, source);
  };
  const line = LINES.find(l => l.route_id === answers.line);
  add(`${line.mode} ${line.route_long_name}`, { social: CONTACTS.line_social[answers.line] });
  for (const name of operatorNames) {
    const operator = CONTACTS.operators[name] ?? {};
    const group = CONTACTS.groups[operator.group];
    if (group && !sources.has(operator.group)) add(operator.group, group);
    add(name, { general: ownContacts(operator), social: operator.social });
  }
  add(IDFM, CONTACTS.fallback);
  return [...sources.values()];
}

// An operator's own contacts (from liste-transporteurs), as hand-written ones.
function ownContacts(operator) {
  return [
    operator.phone && { kind: "phone", label: "Service client", value: operator.phone },
    operator.email && { kind: "email", label: "E-mail", value: operator.email },
    operator.form && { kind: "form", label: "Formulaire de contact", value: operator.form },
    operator.website && { kind: "website", label: "Site web", value: operator.website },
  ].filter(Boolean);
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.append(use);
  return svg;
}

// A link counted by GoatCounter as `contact-<who>-<kind>`: whose contact and
// its kind, nothing about the user.
function contactLink(href, text, who, kind) {
  const link = element("a", "", text);
  link.href = href;
  link.dataset.event = `contact-${who}-${kind}`;
  if (href.startsWith("http")) Object.assign(link, { target: "_blank", rel: "noopener" });
  return link;
}

// A contact as a row: icon, label (the link, for a form or website), the
// address alone (the link, for an email: it speaks for itself) or label and
// number (the link on phones), and note. who: whose contact it is, for
// GoatCounter.
function contactRow(contact, who) {
  const row = element("li", "contact-row");
  const text = element("div", "contact-text");
  if (contact.kind === "form" || contact.kind === "website") {
    text.append(contactLink(contact.value, contact.label, who, contact.kind));
  } else if (contact.kind === "email") {
    text.append(contactLink(`mailto:${contact.value}`, contact.value, who, contact.kind));
  } else {
    // Digits before any note, e.g. "08 92 68 20 66 (0,45€ TTC par minute)".
    const href = CAN_CALL ? `tel:${contact.value.split("(")[0].replace(/\D/g, "")}` : null;
    text.append(`${contact.label} : `,
      href ? contactLink(href, contact.value, who, contact.kind) : element("span", "contact-value", contact.value));
  }
  if (contact.note) text.append(element("span", "contact-note", contact.note));
  row.append(icon(contact.kind), text);
  return row;
}

// Whose social network accounts, as a row of round icon links.
function socialRow(source) {
  const row = element("li", "social-row");
  row.append(element("span", "social-who", source.who));
  for (const account of source.social) {
    const link = contactLink(account.url, "", source.who, account.network);
    link.className = "social-link";
    link.setAttribute("aria-label", `${source.who} sur ${account.network}`);
    link.append(icon(account.network.toLowerCase()));
    row.append(link);
  }
  return row;
}

function contactList(items) {
  const list = element("ul", "contact-rows");
  list.append(...items);
  return list;
}

function step(title, ...content) {
  const item = element("li", "step");
  item.append(element("h4", "", title), ...content.filter(Boolean));
  return item;
}

// Each source's contacts of one kind (accessibility or general) on a card
// under its name; sources without any are left out.
function contactCards(sources, key) {
  const cards = element("div", "who-cards");
  for (const source of sources) {
    let contacts = source[key];
    if (!contacts.length) continue;
    if (key === "general") {
      contacts = contacts.toSorted((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind));
    }
    const card = element("div", "who-card");
    card.append(element("div", "who-label", source.who),
      contactList(contacts.map(contact => contactRow(contact, source.who))));
    cards.append(card);
  }
  return cards;
}

// Who to contact first, in a sentence, e.g. "La RATP exploite cette ligne :
// c'est le contact le plus direct." An operator's group is named when its
// name doesn't say it ("RD Saclay (groupe RATP)", not "RATP Cap Rive Droite
// (groupe RATP)"), since the group's contacts come first. Operators without
// any contact, of their own or of their group, are left out.
function operatorsSentence(names, place) {
  const named = [];
  for (const name of names) {
    const operator = CONTACTS.operators[name] ?? {};
    if (!ownContacts(operator).length && !CONTACTS.groups[operator.group]) continue;
    const group = operator.group && !name.includes(operator.group) ? ` (groupe ${operator.group})` : "";
    named.push([ARTICLES[name] ? `${ARTICLES[name]} ` : "", element("strong", "operator-name", name), group]);
  }
  if (!named.length) return null;
  const several = named.length > 1;
  const does = place === "station" ? "gère cette gare"
    : several ? "exploitent cette ligne" : "exploite cette ligne";
  const direct = several ? "ce sont les contacts les plus directs" : "c'est le contact le plus direct";
  const sentence = element("p", "lead");
  named.forEach((parts, i) => sentence.append(...(i ? [" et "] : []), ...parts.filter(Boolean)));
  sentence.append(` ${does} : ${direct}.`);
  const first = sentence.firstChild;  // capitalize: "La RATP", "Transdev…"
  if (first.nodeType === Node.TEXT_NODE && first.textContent) {
    first.textContent = first.textContent[0].toUpperCase() + first.textContent.slice(1);
  }
  return sentence;
}

// The last step, when the first ones didn't help: the operators' mediators
// (RATP, SNCF), or else the Région's, which takes requests no other mediator
// covers (not for a bus stop: the town's); then the Défenseur des droits and
// an association.
function recourseStep(sources, atStop = false) {
  const mediators = sources.some(source => source.mediation.length) ? sources
    : atStop ? [] : [{ who: "Région Île-de-France", mediation: CONTACTS.region_mediation }];
  const defender = { who: DEFENDER, mediation: CONTACTS.discrimination };
  const association = { who: "APF France handicap", mediation: CONTACTS.association };
  return step(STEP_TITLES.recourse,
    element("p", "step-note", atStop ? DISCRIMINATION_NOTE : `${MEDIATION_NOTE} ${DISCRIMINATION_NOTE}`),
    contactCards([...mediators, defender, association], "mediation"));
}

function render() {
  const out = $("contacts");
  out.replaceChildren();
  if (!complete()) return;
  const atStop = answers.place === "stop";
  const tip = element("p", "tip", atStop
    ? "Pour un traitement plus rapide, précisez la ligne, le nom de l'arrêt, sa direction et " +
      "le problème, avec une photo si possible."
    : "Pour un traitement plus rapide, précisez le jour, l'heure, la ligne, la gare ou la " +
      "station, l'équipement concerné et sa localisation exacte.");
  const steps = element("ol", "steps");
  if (atStop) {
    // The stop itself is the road manager's: the town hall, then
    // Île-de-France Mobilités.
    const fallback = CONTACTS.fallback;
    const rows = [...fallback.accessibility, ...fallback.general]
      .toSorted((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind))
      .map(contact => contactRow(contact, IDFM));
    steps.append(
      step("Signalez votre problème à la mairie", $("bus-stop").content.cloneNode(true)),
      step(`Vous pouvez aussi joindre ${IDFM}`, element("p", "step-note", IDFM_AT_STOP),
        contactList(rows)),
      recourseStep([], true),
    );
    out.append(element("h3", "contacts-title", "Contacts"), tip, steps);
    return;
  }
  const operators = operatorsFor(answers.line, answers.station, answers.place).filter(Boolean);
  const sources = contactSources(operators);
  steps.append(
    step(STEP_TITLES.accessibility, contactCards(sources, "accessibility")),
    step(STEP_TITLES.general, contactCards(sources, "general")),
    step(STEP_TITLES.social, contactList(sources.filter(s => s.social.length).map(socialRow))),
    recourseStep(sources),
  );
  out.append(element("h3", "contacts-title", "Contacts"),
    operatorsSentence(operators, answers.place) ?? "", tip, steps);
}

// ── Page loading ─────────────────────────────────────────────────────────────

$("mode").addEventListener("change", e => pickMode(e.target.value || null));
$("line").addEventListener("change", e => pickLine(e.target.value || null));
$("station").addEventListener("change", e => pickStation(e.target.value));
// Count clicks on contacts (links are added after GoatCounter's own
// data-goatcounter-click binding has run, hence by hand).
$("contacts").addEventListener("click", e => {
  const link = e.target.closest("a[data-event]");
  if (link) window.goatcounter?.count?.({ path: link.dataset.event, event: true });
});

(async () => {
  // "no-cache": check with the server that the browser's copy is current.
  const [contacts, lines] = await Promise.all(["data/contacts.json", "data/lines.json"]
    .map(async url => (await fetch(url, { cache: "no-cache" })).json()));
  CONTACTS = contacts;
  LINES = lines.lines;
  buildModes();
})();
