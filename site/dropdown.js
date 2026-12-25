// Shared by the map's filter panel (sidebar.js) and the problem report
// page (report_problem.js): text helpers for naming lines, sorting and
// searching, and the dropdown list with a search box.

const SEARCH_THRESHOLD = 12;  // add a search box above lists longer than this

const collator = new Intl.Collator("fr", { numeric: true, sensitivity: "base" });

// Text folded for search: case and accents ignored, hyphens and apostrophes
// read as spaces — "l hay" finds "L'Haÿ-les-Roses".
const foldForSearch = text => text.normalize("NFD").replace(/[̀-ͯ]/g, "")
  .toLowerCase().replace(/[-'’]/g, " ");
// Whether a folded text has a word starting with a folded query: "cre"
// finds Créteil, not Vaucresson.
const startsAWord = (text, query) => ` ${text}`.includes(` ${query}`);

// The sections of a bus line list: by time of day (lines.json's bus_period,
// null: day), replacement buses (bus_type) last.
const BUS_SECTIONS = {
  day: "Bus de jour", evening: "Bus de soirée", night: "Bus de nuit", replacement: "Bus de substitution",
};
const busSection = line =>
  BUS_SECTIONS[line.bus_type === "replacement" ? "replacement" : line.bus_period ?? "day"];

// The lines' names in a list, by route_id: a name shared by several of
// them is followed by what tells each apart (lines.json's name_detail),
// e.g. "1 (Terres d'Envol)" and "1 (Titus)".
function lineLabels(lines) {
  const counts = new Map();
  for (const { route_long_name: name } of lines) counts.set(name, (counts.get(name) ?? 0) + 1);
  return new Map(lines.map(({ route_id, route_long_name: name, name_detail: detail }) =>
    [route_id, counts.get(name) > 1 && detail ? `${name} (${detail})` : name]));
}

// ── Dropdown lists ──────────────────────────────────────────────────────────

function closeAllDropdowns() {
  document.querySelectorAll(".dropdown.open").forEach(d => d.classList.remove("open"));
}
// Close any open dropdown when clicking outside of it, or on Escape. The
// event's path, not e.target.closest(): a click on an option or a tag's ×
// removes it from the page before this runs.
document.addEventListener("click", e => {
  if (!e.composedPath().some(el => el.classList?.contains("dropdown"))) closeAllDropdowns();
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape") closeAllDropdowns();
});

// A multiselect, like Streamlit's: a box showing the selected values as
// tags (each removable with its ×), or placeholder while there's none;
// clicking it opens the list of the other values, clicking one adds it.
// Lists longer than SEARCH_THRESHOLD can be typed into: the box is then
// also a search field narrowing the list. Shorter lists are click-only, so
// a phone's keyboard doesn't pop up for nothing. With the keyboard, ↓/↑
// move a highlight through the list and Enter picks the highlighted value
// (the first one until moved). The search matches anywhere in a value, or
// only at the start of a word with wordStart ("cre" finds Créteil, not
// Vaucresson); values starting with the query come first ("paris": Paris
// before Cormeilles-en-Parisis). Values are shown as labelOf(value), followed
// in the list by a grey badge on the right if badgeOf(value) gives one
// (searched too). With groups, the list is split into sections in their order
// (groupOf(value) gives a value's), each under its heading. The list
// stays open after a pick, to pick several values seen in it, or closes
// with closeOnPick, for values searched one at a time (cities). With single,
// one value at most: shown as plain text in the box, not as a tag, and
// replaced by the next pick, which closes the list (a bus line on the
// problem report page). A
// separator (HTML), if any, is shown between tags. A header element or
// fragment, if any, sits at the top of the open list (the Bus list's boxes);
// open: true opens the list at once, when it's rebuilt from inside it.
function makeMultiSelect(container, values, selectionSet, onChange,
                         { placeholder, labelOf = value => value, badgeOf = () => null,
                           groups = [], groupOf = () => null,
                           wordStart = false, single = false, closeOnPick = single, separator = null,
                           header = null, open = false }) {
  const folded = new Map(values.map(value =>
    [value, foldForSearch([labelOf(value), badgeOf(value)].filter(Boolean).join(" "))]));
  const matches = wordStart ? startsAWord : (text, query) => text.includes(query);

  // The panel's × in its top-right corner: the panel stays open while
  // picking values, and clicking outside to close it isn't obvious.
  container.innerHTML =
    '<div class="dropdown"><div class="multiselect-box"><span class="tags"></span></div>' +
    '<div class="dropdown-panel">' +
    '<button type="button" class="dropdown-close" aria-label="Fermer">×</button>' +
    '<div class="options"></div></div></div>';
  const dropdown = container.firstChild;
  const box = dropdown.querySelector(".multiselect-box");
  const tags = box.querySelector(".tags");
  const list = dropdown.querySelector(".options");
  if (header) list.before(header);

  let input = null;
  const empty = document.createElement("span");  // click-only lists' placeholder
  if (values.length > SEARCH_THRESHOLD) {
    input = document.createElement("input");
    input.className = "multiselect-input";
    input.setAttribute("aria-label", placeholder);
    input.addEventListener("input", () => {
      active = 0;  // the best match, first
      setOpen(true);
    });
    box.appendChild(input);
  } else {
    empty.className = "multiselect-placeholder";
    empty.textContent = placeholder;
    box.appendChild(empty);
    box.tabIndex = 0;  // keyboard access, as a button
    box.setAttribute("role", "button");
  }

  // A phone's on-screen Enter key sends the same Enter, picking the
  // highlighted value; it has no arrows. On click-only lists (a button),
  // Enter or Space opens and closes the list.
  box.addEventListener("keydown", e => {
    const open = dropdown.classList.contains("open");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();  // no caret move or page scroll
      if (open) setActive(active + (e.key === "ArrowDown" ? 1 : -1));
      else setOpen(true);
    } else if (e.key === "Enter" && open && shown.length) {
      e.preventDefault();
      pick(shown[active], true);
    } else if (!input && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      setOpen(!open);
    }
  });

  function setOpen(open) {
    if (open && !dropdown.classList.contains("open")) {
      closeAllDropdowns();
      active = 0;
    }
    dropdown.classList.toggle("open", open);
    if (open) showOptions();
  }
  box.addEventListener("click", e => {
    if (e.target.closest(".tag")) return;  // its × handles the click
    const open = dropdown.classList.contains("open");
    if (open && e.target === input) return;  // placing the caret
    setOpen(!open);
    if (!open) input?.focus();
  });
  dropdown.querySelector(".dropdown-close").addEventListener("click", () => {
    setOpen(false);
    (input ?? box).focus();
  });

  function change(value, selected) {
    if (selected && single) selectionSet.clear();
    selected ? selectionSet.add(value) : selectionSet.delete(value);
    showTags();
    showOptions();
    onChange();
  }

  function showTags() {
    const selected = values.filter(value => !single && selectionSet.has(value)).map(value => {
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = labelOf(value);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", `Retirer ${labelOf(value)}`);
      remove.addEventListener("click", () => change(value, false));
      tag.appendChild(remove);
      return tag;
    });
    // Separators are elements of their own, not drawn by CSS around the
    // tags, so they wrap with them.
    tags.replaceChildren(...selected.flatMap((tag, i) => {
      if (i === 0 || !separator) return [tag];
      const sign = document.createElement("span");
      sign.className = "tag-separator";
      sign.innerHTML = separator;
      sign.setAttribute("aria-hidden", "true");
      return [sign, tag];
    }));
    // A single value is the search field's placeholder, in the value's
    // color: typing replaces it.
    const value = single ? values.find(v => selectionSet.has(v)) : undefined;
    box.classList.toggle("has-value", value !== undefined);
    if (input) {
      input.placeholder = value !== undefined ? labelOf(value)
        : selectionSet.size ? "Ajouter…" : placeholder;
    }
    empty.textContent = value !== undefined ? labelOf(value) : placeholder;
    empty.hidden = !single && selectionSet.size > 0;
  }

  let shown = [];  // values listed, in order
  let active = 0;  // index in shown of the highlighted value, Enter's pick
  function showOptions() {
    const query = input ? foldForSearch(input.value).trim() : "";
    const found = values.filter(value => !selectionSet.has(value) && matches(folded.get(value), query));
    const startsWithQuery = value => folded.get(value).startsWith(query);
    const ranked = [...found.filter(startsWithQuery), ...found.filter(v => !startsWithQuery(v))];
    shown = groups.length
      ? groups.flatMap(group => ranked.filter(v => groupOf(v) === group))
      : ranked;
    const options = shown.map((value, i) => {
      const option = document.createElement("button");
      option.type = "button";
      option.className = "option";
      option.textContent = labelOf(value);
      const badgeText = badgeOf(value);
      if (badgeText) {
        const badge = document.createElement("span");
        badge.className = "option-badge";
        badge.textContent = badgeText;
        option.append(badge);
      }
      option.addEventListener("click", () => pick(value));
      // mousemove, not mouseenter: the list scrolling under a still mouse
      // (arrow keys) mustn't take the highlight.
      option.addEventListener("mousemove", () => setActive(i));
      return option;
    });
    // With groups, each section in its own block: its heading, pinned while
    // the section scrolls under it, is then pushed away by the next one
    // instead of piling up under it.
    list.replaceChildren(...!groups.length ? options : groups.flatMap(group => {
      const inGroup = options.filter((_, i) => groupOf(shown[i]) === group);
      if (!inGroup.length) return [];
      const section = document.createElement("div");
      section.className = "options-section";
      const heading = document.createElement("div");
      heading.className = "options-heading";
      heading.textContent = group;
      section.append(heading, ...inGroup);
      return [section];
    }));
    if (!ranked.length) {
      list.innerHTML = `<div class="no-results">${query ? "Aucun résultat" : "Tout est sélectionné"}</div>`;
    }
    setActive(active);  // kept in place after a pick: the next value
  }

  function setActive(i) {
    const options = list.querySelectorAll(".option");
    if (!options.length) return;
    active = Math.max(0, Math.min(i, options.length - 1));
    options.forEach((option, j) => option.classList.toggle("active", j === active));
    options[active].scrollIntoView({ block: "nearest" });
  }

  // A value found by typing is done with: clear the search. Then, keep the
  // focus to go on with the keyboard when picked with Enter, or after
  // typing in a list staying open (a phone's keyboard is then already open,
  // so it never pops up on a tap); else let it go, putting a phone's
  // keyboard away to show the map.
  function pick(value, withEnter = false) {
    const typed = Boolean(input?.value);
    if (input) input.value = "";
    if (closeOnPick) setOpen(false);
    if (withEnter || (typed && !closeOnPick)) (input ?? box).focus();
    else input?.blur();
    change(value, true);
  }

  showTags();
  if (open) setOpen(true);
}
