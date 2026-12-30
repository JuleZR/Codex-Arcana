import { applySheetPartials } from "./partial_updates.js";
import { getCsrfToken } from "./utils.js";
import { setPinButtonState } from "./schools_panel.js?v=20261230-spell-pins";

const SPELL_PANEL_STATE_KEY = "charsheet:spell-panel-state";
const SPELL_PIN_PREFIX = "charsheet.spellPins.";

function readSpellPins(characterId) {
  try {
    const ids = JSON.parse(localStorage.getItem(SPELL_PIN_PREFIX + characterId) || "[]");
    return Array.isArray(ids) ? [...new Set(ids.map(String))] : [];
  } catch {
    return [];
  }
}

export function syncNpcSpellPins(root) {
  root.querySelectorAll("[data-npc-spells]").forEach((section) => {
    const pins = readSpellPins(section.dataset.npcSpells);
    const rows = new Map(Array.from(section.querySelectorAll("[data-npc-spell]"), (row) => {
      row.hidden = true;
      return [row.dataset.npcSpell, row];
    }));
    section.hidden = true;
    for (const id of pins) {
      const row = rows.get(id);
      if (!row) continue;
      section.appendChild(row);
      row.hidden = false;
      section.hidden = false;
    }
  });
}

window.addEventListener("storage", (event) => {
  if (event.key !== null && !event.key.startsWith(SPELL_PIN_PREFIX)) return;
  syncNpcSpellPins(document);
  const panel = document.getElementById("sheetSpellPanel");
  if (panel && (!event.key || event.key === SPELL_PIN_PREFIX + panel.dataset.characterId)) {
    panel.dispatchEvent(new Event("spell-pins-changed"));
  }
});

function normalizeText(value) {
  return String(value || "").trim().toLowerCase();
}

function loadSpellPanelState() {
  try {
    const raw = window.sessionStorage.getItem(SPELL_PANEL_STATE_KEY);
    if (!raw) {
      return { filter: "", schoolFilter: "all", expandedGroups: [] };
    }
    const parsed = JSON.parse(raw);
    const hasSchoolFilters = Array.isArray(parsed?.schoolFilters);
    const storedSchools = hasSchoolFilters
      ? parsed.schoolFilters.map((value) => String(value)).filter(Boolean)
      : [];
    return {
      filter: String(parsed?.filter || ""),
      schoolFilter: String(parsed?.schoolFilter || "all") || "all",
      schoolFilters: storedSchools,
      hasSchoolFilters,
      expandedGroups: Array.isArray(parsed?.expandedGroups)
        ? parsed.expandedGroups.map((value) => String(value))
        : [],
    };
  } catch (_error) {
    return { filter: "", schoolFilter: "all", expandedGroups: [] };
  }
}

function saveSpellPanelState({ filterInput = null, schoolFilters = [], groups = [] }) {
  try {
    const expandedGroups = groups
      .map((group) => {
        const button = group.querySelector("[data-spell-group-toggle]");
        const rowList = group.querySelector(".spell_group_rows");
        if (!(button instanceof HTMLElement) || !(rowList instanceof HTMLElement) || rowList.hidden) {
          return "";
        }
        return String(button.getAttribute("data-spell-group-name") || "").trim();
      })
      .filter(Boolean);
    window.sessionStorage.setItem(SPELL_PANEL_STATE_KEY, JSON.stringify({
      filter: filterInput instanceof HTMLInputElement ? String(filterInput.value || "") : "",
      schoolFilters: Array.from(schoolFilters).map((value) => String(value)),
      expandedGroups,
    }));
  } catch (_error) {
    // Ignore storage failures and keep the panel functional.
  }
}

function isAllSchoolsSelected(selectedSchools, schoolNames) {
  return schoolNames.length === 0 || !(selectedSchools instanceof Set) || selectedSchools.size !== 1;
}

function restoreExpandedSpellGroups(groups, expandedGroupNames) {
  groups.forEach((group) => {
    const button = group.querySelector("[data-spell-group-toggle]");
    const rowList = group.querySelector(".spell_group_rows");
    if (!(button instanceof HTMLElement) || !(rowList instanceof HTMLElement)) {
      return;
    }
    const groupName = String(button.getAttribute("data-spell-group-name") || "").trim();
    const shouldOpen = expandedGroupNames.includes(groupName);
    rowList.hidden = !shouldOpen;
    button.setAttribute("aria-expanded", shouldOpen ? "true" : "false");
  });
}

function applySpellFilter(input, rows, groups, selectedSchools = null, schoolNames = []) {
  const needle = normalizeText(input instanceof HTMLInputElement ? input.value : "");
  const selectedSchoolSet = selectedSchools instanceof Set ? selectedSchools : new Set();
  const allSchoolsSelected = isAllSchoolsSelected(selectedSchoolSet, schoolNames);
  const schoolFilterActive = !allSchoolsSelected;

  rows.forEach((row) => {
    const haystack = normalizeText(row.getAttribute("data-spell-search"));
    row.hidden = (schoolFilterActive && !selectedSchoolSet.has(row.dataset.spellSource))
      || !haystack.includes(needle);
  });
  const pinned = input?.closest("#sheetSpellPanel")?.querySelector("[data-pinned-spells]");
  if (pinned) pinned.hidden = !pinned.querySelector("[data-spell-id]:not([hidden])");

  groups.forEach((group) => {
    const btn = group.querySelector("[data-spell-group-toggle]");
    const rowList = group.querySelector(".spell_group_rows");
    if (!(rowList instanceof HTMLElement)) {
      return;
    }
    const groupName = String(btn?.getAttribute("data-spell-group-name") || "").trim();
    const schoolMatches = !schoolFilterActive || selectedSchoolSet.has(groupName);

    if (!schoolMatches || !rowList.childElementCount) {
      group.hidden = true;
      group.classList.remove("is-filter-result");
      if (btn instanceof HTMLElement) {
        btn.hidden = false;
        btn.setAttribute("aria-expanded", "false");
      }
      rowList.hidden = true;
      return;
    }

    if (!needle && allSchoolsSelected) {
      group.hidden = false;
      group.classList.remove("is-filter-result");
      if (btn instanceof HTMLElement) {
        btn.hidden = false;
        btn.setAttribute("aria-expanded", "false");
      }
      rowList.hidden = true;
      return;
    }

    const subRows = Array.from(rowList.querySelectorAll("[data-spell-search]"));
    const anyVisible = subRows.some((row) => !row.hidden);
    if (anyVisible) {
      group.hidden = false;
      group.classList.toggle("is-filter-result", Boolean(needle) || schoolFilterActive);
      if (btn instanceof HTMLElement) {
        btn.hidden = Boolean(needle) || schoolFilterActive;
        btn.setAttribute("aria-expanded", "true");
      }
      rowList.hidden = false;
    } else {
      group.hidden = true;
      group.classList.remove("is-filter-result");
      if (btn instanceof HTMLElement) {
        btn.hidden = false;
        btn.setAttribute("aria-expanded", "false");
      }
      rowList.hidden = true;
    }
  });
}

function readInt(value, fallback = 0) {
  const parsed = Number.parseInt(String(value ?? "").trim(), 10);
  return Number.isNaN(parsed) ? fallback : parsed;
}

function renderOptimisticArcaneMeter(nextValue) {
  const arcaneMeter = document.querySelector("#sheetDamagePanel .arcane_meter");
  const fill = arcaneMeter?.querySelector(".arcane_meter_fill");
  const valueNode = arcaneMeter?.querySelector(".arcane_meter_current");
  if (!(arcaneMeter instanceof HTMLElement) || !(fill instanceof HTMLElement) || !(valueNode instanceof HTMLElement)) {
    return null;
  }
  if (["inf", "∞"].includes(arcaneMeter.dataset.arcaneMax)) {
    valueNode.textContent = "∞";
    fill.style.width = "100%";
    return null;
  }

  const previous = {
    current: readInt(arcaneMeter.dataset.arcaneCurrent, readInt(valueNode.textContent, 0)),
    max: readInt(arcaneMeter.dataset.arcaneMax, 0),
  };
  const safeMax = Math.max(0, previous.max);
  const clampedNext = Math.max(0, Math.min(readInt(nextValue, previous.current), safeMax));
  const ratio = safeMax <= 0 ? 0 : (clampedNext / safeMax) * 100;

  valueNode.textContent = String(clampedNext);
  fill.style.width = `${ratio}%`;
  arcaneMeter.dataset.arcaneCurrent = String(clampedNext);
  return previous;
}

function rollbackOptimisticArcaneMeter(previous) {
  if (!previous || typeof previous !== "object") {
    return;
  }
  renderOptimisticArcaneMeter(readInt(previous.current, 0));
}

export function initSpellPanel() {
  const panel = document.getElementById("sheetSpellPanel");
  if (!panel || panel.dataset.spellPanelBound === "1") {
    return;
  }
  panel.dataset.spellPanelBound = "1";

  const filterInput = document.getElementById("spellFilterInput");
  const schoolFilterButtons = Array.from(panel.querySelectorAll("[data-spell-school-filter]"));
  const schoolNames = schoolFilterButtons
    .map((button) => String(button.getAttribute("data-spell-school-filter") || ""))
    .filter((value) => value && value !== "all");
  const groups = Array.from(panel.querySelectorAll("[data-spell-group]"));
  const rows = Array.from(panel.querySelectorAll("[data-spell-search]"));
  const pinnedList = panel.querySelector("[data-pinned-spells] ul");
  const placeholders = new Map();
  const byId = new Map(rows.map((row) => [row.dataset.spellId, row]));
  let pins = readSpellPins(panel.dataset.characterId);
  const applyPins = () => {
    if (!pinnedList) return;
    for (const row of rows) {
      const pinned = pins.includes(row.dataset.spellId);
      const button = row.querySelector("[data-spell-pin]");
      const name = button.dataset.pinLabel;
      setPinButtonState(button, pinned, `${name} loslösen`, `${name} anheften`);
      if (!pinned && placeholders.has(row)) {
        placeholders.get(row).replaceWith(row);
        placeholders.delete(row);
      }
    }
    for (const id of pins) {
      const row = byId.get(id);
      if (!row) continue;
      if (!placeholders.has(row)) {
        const marker = document.createComment("spell-pin");
        row.before(marker);
        placeholders.set(row, marker);
      }
      pinnedList.appendChild(row);
    }
  };
  applyPins();
  const storedState = loadSpellPanelState();
  const initialSchoolFilters = storedState.hasSchoolFilters
    ? storedState.schoolFilters
    : (storedState.schoolFilter && storedState.schoolFilter !== "all" ? [storedState.schoolFilter] : schoolNames);
  const initialValidSchools = initialSchoolFilters.filter((name) => schoolNames.includes(name));
  let activeSchoolFilters = initialValidSchools.length === 1 ? new Set([initialValidSchools[0]]) : new Set();

  if (filterInput instanceof HTMLInputElement && storedState.filter) {
    filterInput.value = storedState.filter;
  }

  if (filterInput instanceof HTMLInputElement) {
    const runFilter = () => {
      applySpellFilter(filterInput, rows, groups, activeSchoolFilters, schoolNames);
      if (!String(filterInput.value || "").trim() && isAllSchoolsSelected(activeSchoolFilters, schoolNames)) {
        restoreExpandedSpellGroups(groups, storedState.expandedGroups);
      }
      saveSpellPanelState({ filterInput, schoolFilters: activeSchoolFilters, groups });
    };
    filterInput.addEventListener("input", runFilter);
    filterInput.addEventListener("search", runFilter);
    filterInput.addEventListener("change", runFilter);
  }

  const syncSchoolFilterButtons = () => {
    const allSelected = isAllSchoolsSelected(activeSchoolFilters, schoolNames);
    schoolFilterButtons.forEach((button) => {
      if (!(button instanceof HTMLButtonElement)) {
        return;
      }
      const filterName = String(button.getAttribute("data-spell-school-filter") || "all");
      const isActive = allSelected || activeSchoolFilters.has(filterName);
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-pressed", isActive ? "true" : "false");
    });
  };

  const applyCurrentFilters = () => {
    applySpellFilter(filterInput, rows, groups, activeSchoolFilters, schoolNames);
    panel.classList.toggle("spell_panel--single-school-filtered", !isAllSchoolsSelected(activeSchoolFilters, schoolNames));
    if (filterInput instanceof HTMLInputElement && !String(filterInput.value || "").trim() && isAllSchoolsSelected(activeSchoolFilters, schoolNames)) {
      restoreExpandedSpellGroups(groups, storedState.expandedGroups);
    }
    syncSchoolFilterButtons();
    saveSpellPanelState({ filterInput, schoolFilters: activeSchoolFilters, groups });
  };

  const refreshPins = () => {
    if (!filterInput?.value.trim() && isAllSchoolsSelected(activeSchoolFilters, schoolNames)) {
      storedState.expandedGroups = groups
        .filter((group) => !group.querySelector(".spell_group_rows").hidden)
        .map((group) => group.querySelector("[data-spell-group-toggle]").dataset.spellGroupName);
    }
    applyPins();
    applyCurrentFilters();
  };
  panel.addEventListener("spell-pins-changed", () => {
    pins = readSpellPins(panel.dataset.characterId);
    refreshPins();
  });
  panel.querySelectorAll("[data-spell-pin]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      const id = button.closest("[data-spell-id]").dataset.spellId;
      pins = pins.includes(id) ? pins.filter((key) => key !== id) : [id, ...pins];
      try {
        localStorage.setItem(SPELL_PIN_PREFIX + panel.dataset.characterId, JSON.stringify(pins));
      } catch {
        // Keep pins usable until the panel is replaced.
      }
      refreshPins();
    });
  });

  syncSchoolFilterButtons();

  schoolFilterButtons.forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    button.addEventListener("click", () => {
      const filterName = String(button.getAttribute("data-spell-school-filter") || "all");
      if (filterName === "all") {
        activeSchoolFilters = new Set();
      } else if (schoolNames.includes(filterName)) {
        activeSchoolFilters = new Set([filterName]);
      }
      applyCurrentFilters();
    });
  });

  panel.querySelectorAll("[data-spell-group-toggle]").forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    const group = button.closest("[data-spell-group]");
    const rowList = group?.querySelector(".spell_group_rows");
    if (!(rowList instanceof HTMLElement)) {
      return;
    }
    const groupName = String(button.getAttribute("data-spell-group-name") || "").trim();
    const shouldOpen = !storedState.filter && storedState.expandedGroups.includes(groupName);
    rowList.hidden = !shouldOpen;
    button.setAttribute("aria-expanded", shouldOpen ? "true" : "false");
    button.addEventListener("click", () => {
      const willOpen = rowList.hidden;
      rowList.hidden = !willOpen;
      button.setAttribute("aria-expanded", willOpen ? "true" : "false");
      saveSpellPanelState({ filterInput, schoolFilters: activeSchoolFilters, groups });
    });
  });

  if (filterInput instanceof HTMLInputElement) {
    applySpellFilter(filterInput, rows, groups, activeSchoolFilters, schoolNames);
    panel.classList.toggle("spell_panel--single-school-filtered", !isAllSchoolsSelected(activeSchoolFilters, schoolNames));
    if (!String(filterInput.value || "").trim() && isAllSchoolsSelected(activeSchoolFilters, schoolNames)) {
      restoreExpandedSpellGroups(groups, storedState.expandedGroups);
    }
    saveSpellPanelState({ filterInput, schoolFilters: activeSchoolFilters, groups });
  }

  panel.querySelectorAll("[data-spell-card-trigger]").forEach((entry) => {
    entry.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") {
        return;
      }
      const nestedInteractive = event.target instanceof Element
        ? event.target.closest("button, a, input, select, textarea")
        : null;
      if (nestedInteractive && nestedInteractive !== entry) {
        return;
      }
      event.preventDefault();
      entry.click();
    });
  });

  panel.querySelectorAll("[data-cast-spell-trigger]").forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    button.addEventListener("click", async (event) => {
      event.preventDefault();
      event.stopPropagation();
      const url = button.getAttribute("data-cast-url") || "";
      if (!url || button.disabled) {
        return;
      }
      const kpCost = readInt(button.getAttribute("data-spell-kp-cost"), 0);
      const arcaneMeter = document.querySelector("#sheetDamagePanel .arcane_meter");
      const currentArcanePower = readInt(
        arcaneMeter?.dataset.arcaneCurrent,
        readInt(document.querySelector("#sheetDamagePanel .arcane_meter_current")?.textContent, 0),
      );
      saveSpellPanelState({ filterInput, schoolFilters: activeSchoolFilters, groups });
      const costButtons = panel.querySelectorAll("[data-cast-spell-trigger]");
      costButtons.forEach((entry) => { entry.disabled = true; });
      const optimisticArcaneSnapshot = kpCost > 0
        ? renderOptimisticArcaneMeter(currentArcanePower - kpCost)
        : null;
      try {
        const body = new URLSearchParams();
        body.set("cost_type", button.dataset.spellCostType || "kp");
        const response = await fetch(url, {
          method: "POST",
          headers: {
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRFToken": getCsrfToken(),
            Accept: "application/json",
          },
          credentials: "same-origin",
          body,
        });
        const payload = await response.json();
        if (!response.ok || !payload?.ok) {
          rollbackOptimisticArcaneMeter(optimisticArcaneSnapshot);
          window.alert(String(payload?.message || "Zauber konnte nicht gewirkt werden."));
          return;
        }
        if (Array.isArray(payload.partials) && payload.partials.length) {
          applySheetPartials(payload);
        }
        if (payload.reputationPoints) {
          document.dispatchEvent(new CustomEvent("charsheet:reputation-points-updated", {
            detail: payload.reputationPoints,
          }));
        }
      } catch (_error) {
        rollbackOptimisticArcaneMeter(optimisticArcaneSnapshot);
        window.alert("Zauber konnte nicht gewirkt werden.");
      } finally {
        costButtons.forEach((entry) => { entry.disabled = false; });
      }
    });
  });
}
