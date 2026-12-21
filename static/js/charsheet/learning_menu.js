import { createChoiceModalController } from "./choice_modal.js?v=20261017-decisions";
import { clamp, escapeHtml, readInt } from "./utils.js?v=20260622a";
import { initLearningChronicle } from "./learning_chronicle.js?v=20261216-totals";

const LANGUAGE_LITERACY_MIN_LEVEL = 3;
const renderOpenSpellSlotMarkup = (remaining) => {
  const count = Math.max(0, readInt(String(remaining), 0));
  if (count <= 0) {
    return "";
  }
  const label = `${count} offener Slot${count === 1 ? "" : "s"}`;
  return `<span class="learn_magic_slot_cell_open" title="${label}" aria-label="${label}">${count}</span>`;
};

function initLearningCart(form, cartBody, budgetEl, spentEl, remainingEl, validationHint, applyBtn) {
  const getBudget = () => readInt(document.getElementById("learnBudgetPanel")?.getAttribute("data-learn-budget") || "0", 0);
  const isNpc = () => document.getElementById("learnBudgetPanel")?.getAttribute("data-is-npc") === "1";
  const getUsedExperience = () => readInt(document.getElementById("learnBudgetPanel")?.getAttribute("data-used-experience") || "0", 0);
  let newSpecCounter = 0;
  const weaponSources = new Map(Array.from(form.querySelectorAll('[data-learn-source][data-kind="advanced-weapon"]'))
    .map((source) => [source.getAttribute("data-key"), source]));
  const getRows = () => Array.from(cartBody.querySelectorAll("[data-learn-cart-item]"));
  const careerSources = Array.from(form.querySelectorAll("[data-career-path]"));
  const syncCareerCart = () => {
    const selected = new Map(getRows().filter((row) => readInt(row.querySelector("[data-learn-value]")?.value, 0) > 0)
      .map((row) => [row.querySelector("[data-learn-hidden]")?.name, row]));
    careerSources.forEach((source) => {
      const name = source.getAttribute("data-input-name");
      const previous = source.getAttribute("data-career-previous");
      const prerequisiteMet = !previous || selected.has(previous);
      if (!prerequisiteMet && selected.has(name)) {
        selected.get(name).remove();
        selected.delete(name);
      }
      const available = prerequisiteMet && !selected.has(name);
      source.dataset.careerAvailable = available ? "1" : "0";
      source.hidden = !available;
    });
    form.dispatchEvent(new CustomEvent("learn:career-updated"));
  };
  const ensureEmptyRow = () => {
    const emptyRow = cartBody.querySelector("[data-learn-empty-row]");
    if (emptyRow) {
      emptyRow.hidden = getRows().length > 0;
    }
  };

  const calcSkillCost = (level, aboveBaseCost = 2) => {
    const rank = Math.max(0, level);
    const regularRank = Math.min(rank, 10);
    const regularCost = regularRank <= 5 ? regularRank : 5 + ((regularRank - 5) * 2);
    return regularCost + Math.max(0, rank - 10) * Math.max(0, aboveBaseCost);
  };
  const calcLanguageCost = (level, write, mother) => (mother ? 0 : Math.max(0, level)) + (write ? 1 : 0);
  const calcTraitCost = (level, pointsPerLevel, pointCurve = "") => {
    const rank = Math.max(0, level);
    const curve = pointCurve.split(",").filter((entry) => entry.trim() !== "").map(Number);
    if (curve.length) return curve.slice(0, rank).reduce((sum, entry) => sum + entry, 0);
    return rank * Math.max(0, pointsPerLevel);
  };
  const calcTraitDeltaCost = (base, value, pointsPerLevel, traitType, pointCurve = "") => (
    Math.abs(calcTraitCost(base + value, pointsPerLevel, pointCurve) - calcTraitCost(base, pointsPerLevel, pointCurve))
  );
  const calcAttributeTotalCost = (targetLevel, maxValue, premiumThreshold = null) => {
    const level = Math.max(0, targetLevel);
    const threshold = premiumThreshold === null ? maxValue - 2 : premiumThreshold;
    if (level <= threshold) {
      return level * 10;
    }
    let cost = threshold * 10;
    for (let value = threshold + 1; value <= level; value += 1) {
      cost += 20;
    }
    return cost;
  };

  const selectedMagicAspectLevels = (exceptRow = null) => {
    let total = 0;
    cartBody.querySelectorAll('[data-learn-cart-item][data-kind="magic-aspect"]').forEach((cartRow) => {
      if (cartRow === exceptRow) {
        return;
      }
      const input = cartRow.querySelector("[data-learn-value]");
      if (input instanceof HTMLInputElement) {
        total += Math.max(0, readInt(input.value, 0));
      }
    });
    return total;
  };

  const selectedSpellSlotsBySourceGrade = () => {
    const selectedBySourceGrade = new Map();
    getRows().forEach((row) => {
      if (!(row instanceof HTMLElement) || row.getAttribute("data-kind") !== "magic-spell") {
        return;
      }
      const sourceKey = row.getAttribute("data-slot-source-key") || "";
      const grade = sourceKey.match(/:level:(\d+)$/)?.[1] || row.getAttribute("data-slot-grade") || "";
      const input = row.querySelector("[data-learn-value]");
      const value = input instanceof HTMLInputElement ? readInt(input.value, 0) : 0;
      const slotCost = readInt(row.getAttribute("data-slot-source-cost") || row.getAttribute("data-slot-cost") || "1", 1);
      if (sourceKey && grade && value > 0) {
        const key = `${sourceKey}::${grade}`;
        selectedBySourceGrade.set(key, (selectedBySourceGrade.get(key) || 0) + (value * slotCost));
      }
    });
    return selectedBySourceGrade;
  };

  const syncSpellSlotTable = () => {
    const cells = document.querySelectorAll("[data-learn-slot-table] [data-learn-slot-cell]");
    if (!cells.length) {
      return;
    }
    const selectedBySourceGrade = selectedSpellSlotsBySourceGrade();
    Array.from(cells).forEach((cell) => {
      if (!(cell instanceof HTMLElement)) {
        return;
      }
      const sourceKey = cell.getAttribute("data-slot-source-key") || "";
      const grade = cell.getAttribute("data-slot-source-grade") || "";
      const baseRemaining = readInt(cell.getAttribute("data-slot-source-remaining") || "0", 0);
      const selected = selectedBySourceGrade.get(`${sourceKey}::${grade}`) || 0;
      const remaining = Math.max(0, baseRemaining - selected);
      cell.innerHTML = renderOpenSpellSlotMarkup(remaining);
      if (remaining > 0) {
        cell.setAttribute("aria-label", `${remaining} offener Slot${remaining === 1 ? "" : "s"}`);
      } else {
        cell.removeAttribute("aria-label");
      }
    });
  };

  const syncSpellSlotCards = (spentSpellSlotsBySource = new Map()) => {
    const cards = Array.from(document.querySelectorAll("[data-learn-school-slot-card]"));
    if (!cards.length) {
      return;
    }
    cards.forEach((card) => {
      if (!(card instanceof HTMLElement)) {
        return;
      }
      const sourceKey = card.getAttribute("data-slot-source-key") || "";
      const baseRemaining = readInt(card.getAttribute("data-slot-source-remaining") || "0", 0);
      const selected = spentSpellSlotsBySource.get(sourceKey) || 0;
      const remainingTotal = Math.max(0, baseRemaining - selected);
      const countEl = card.querySelector("[data-learn-school-slot-count]");
      if (countEl) {
        countEl.textContent = String(remainingTotal);
      }
      card.classList.toggle("is-empty", remainingTotal <= 0);
      card.setAttribute("aria-label", `${remainingTotal} freie Slots`);
    });
  };

  const syncRow = (row) => {
    const kind = row.getAttribute("data-kind") || "";
    const valueInput = row.querySelector("[data-learn-value]");
    const costCell = row.querySelector("[data-learn-cost]");
    const infoEl = row.querySelector("[data-learn-level-info]");
    if (!(valueInput instanceof HTMLInputElement) || !costCell) {
      return { cost: 0, invalidWrite: false };
    }

    let value = readInt(valueInput.value, 0);
    let cost = 0;
    let invalidWrite = false;

    if (kind === "attr") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const min = readInt(row.getAttribute("data-min"), 0);
      const max = readInt(row.getAttribute("data-max"), 0);
      const premiumThreshold = readInt(row.getAttribute("data-premium-threshold"), max - 2);
      const minAdd = Math.min(0, min - base);
      const maxAdd = Math.max(0, max - base);
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = calcAttributeTotalCost(base + value, max, premiumThreshold) - calcAttributeTotalCost(base, max, premiumThreshold);
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = `(${base + value})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (kind === "trait") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const max = readInt(row.getAttribute("data-max"), Infinity);
      const pointsPerLevel = readInt(row.getAttribute("data-ppl"), 0);
      const traitType = row.getAttribute("data-trait-type") || "";
      const minLevel = readInt(row.getAttribute("data-min"), 1);
      const minAdd = -base - (minLevel === 0 ? 1 : 0);
      const maxAdd = Math.max(0, max - base);
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = calcTraitDeltaCost(
        base, Math.max(0, base + value) - base, pointsPerLevel, traitType,
        row.dataset.pointCurve || ""
      );
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = base + value < minLevel ? "(nicht gewählt)" : `(${base + value})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = Number.isFinite(maxAdd) ? String(maxAdd) : "";
      const pointCurve = (row.dataset.pointCurve || "").split(",")
        .filter((entry) => entry.trim() !== "").map(Number);
      const target = Math.max(0, base + value);
      const points = pointCurve.length
        ? pointCurve.slice(0, target).reduce((sum, entry) => sum + entry, 0)
        : target * pointsPerLevel;
      row.querySelectorAll("[data-organization-ranks]").forEach((label) => {
        const ranks = JSON.parse(label.dataset.organizationRanks);
        const rank = ranks.filter((entry) => entry.points <= points).at(-1) || ranks[0];
        const select = label.parentElement.querySelector("[data-organization-rank-choice]");
        const options = [...new Set((rank?.name || "").split(";").map((name) => name.trim()).filter(Boolean))];
        const selected = options.includes(select?.value) ? select.value
          : options.includes(select?.dataset.selectedRank) ? select.dataset.selectedRank : options[0];
        if (select) {
          select.innerHTML = options.map((name) => `<option value="${escapeHtml(name)}"${name === selected ? " selected" : ""}>${escapeHtml(name)}</option>`).join("");
          select.hidden = options.length <= 1 || base + value < minLevel;
          select.disabled = base + value < minLevel || !options.length;
        }
        label.textContent = rank && base + value >= minLevel
          ? `${label.dataset.organizationName} (${selected || ""})` : label.dataset.organizationName;
      });
      row.querySelectorAll("[data-learn-entity-choice]").forEach((select) => {
        const active = base + value >= minLevel;
        select.disabled = !active;
        select.required = active && select.dataset.choiceRequired === "1";
        const nameInput = select.closest("label").querySelector("[data-learn-entity-name]");
        const custom = active && select.selectedOptions[0]?.dataset.requiresSpecification === "1";
        if (nameInput) {
          nameInput.disabled = !custom;
          nameInput.required = custom;
          nameInput.closest("[data-learn-entity-name-wrap]").hidden = !custom;
        }
      });
    } else if (kind === "skill" || kind === "skill-cs" || kind === "skill-new-spec") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const max = readInt(row.getAttribute("data-max"), 10);
      const aboveBaseCost = readInt(row.getAttribute("data-above-base-cost"), 2);
      const minAdd = kind === "skill-new-spec" ? 0 : -base;
      const maxAdd = Math.max(0, max - base);
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = calcSkillCost(base + value, aboveBaseCost) - calcSkillCost(base, aboveBaseCost);
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = `(${base + value})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (kind === "lang") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const freeInput = row.querySelector("[data-learn-lang-free]");
      const free = freeInput instanceof HTMLInputElement && freeInput.checked;
      const minAdd = (free ? 3 : readInt(row.getAttribute("data-min"), 0)) - base;
      const max = readInt(row.getAttribute("data-max"), 0);
      const maxAdd = Math.max(0, (free ? 3 : max) - base);
      const hidden = row.querySelector("[data-learn-hidden]");
      const writeHidden = row.querySelector("[data-learn-lang-write-hidden]");
      const writeInput = row.querySelector("[data-learn-lang-write]");
      const baseWrite = row.getAttribute("data-write") === "1";
      const mother = row.getAttribute("data-mother") === "1";
      value = clamp(value, minAdd, maxAdd);
      const targetLevel = base + value;
      let targetWrite = baseWrite;
      if (writeInput instanceof HTMLInputElement) {
        if (targetLevel < LANGUAGE_LITERACY_MIN_LEVEL) {
          writeInput.checked = false;
          writeInput.disabled = true;
        } else {
          writeInput.disabled = false;
        }
        if (baseWrite && !writeInput.disabled && !writeInput.dataset.learnWriteTouched) {
          writeInput.checked = true;
        }
        targetWrite = writeInput.checked;
      }
      invalidWrite = targetWrite && targetLevel < LANGUAGE_LITERACY_MIN_LEVEL;
      cost = calcLanguageCost(targetLevel, targetWrite, mother) - calcLanguageCost(base, baseWrite, mother);
      if (free) cost -= 3 - base;
      const freeHidden = row.querySelector("[data-learn-lang-free-hidden]");
      if (freeHidden) freeHidden.value = free ? "1" : "0";
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (writeHidden instanceof HTMLInputElement) {
        writeHidden.value = targetWrite === baseWrite ? "0" : targetWrite ? "1" : "-1";
      }
      if (infoEl) {
        infoEl.textContent = `(${targetLevel})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (kind === "school") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const minAdd = -base;
      const max = readInt(row.getAttribute("data-max"), base);
      const maxAdd = Math.max(0, max - base);
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = value * 8;
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = `(${base + value})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (kind === "lesson") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const canUnlearn = row.getAttribute("data-can-unlearn") === "1";
      const minAdd = base > 0 && canUnlearn ? -1 : 0;
      const maxAdd = base > 0 ? 0 : 1;
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = value > 0
        ? readInt(row.getAttribute("data-purchase-cost"), 8)
        : value < 0
          ? -readInt(row.getAttribute("data-paid-ep"), 0)
          : 0;
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      row.classList.add("learn_lesson_cart_row");
      row.classList.toggle("learn_lesson_cart_row--learn", value > 0);
      row.classList.toggle("learn_lesson_cart_row--unlearn", value < 0);
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (["vampire-age", "vampire-capacity", "vampire-power", "vampire-power-remove", "vampire-buyoff", "vampire-trait", "vampire-trait-remove"].includes(kind)) {
      const base = readInt(row.getAttribute("data-base"), 0);
      const max = readInt(row.getAttribute("data-max"), 1);
      const minAdd = kind === "vampire-age" ? Math.min(0, 1 - base) : 0;
      const maxAdd = ["vampire-age", "vampire-capacity", "vampire-power"].includes(kind)
        ? Math.max(0, max - base)
        : max;
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      const weaknessChoice = row.querySelector("[data-vampire-power-weakness-choice]");
      const unitCost = readInt(row.getAttribute("data-unit-cost"), 0);
      cost = value * unitCost;
      if (kind === "vampire-power" && value > 0 && weaknessChoice instanceof HTMLInputElement && weaknessChoice.checked) {
        cost += Math.max(
          0,
          readInt(row.getAttribute("data-cost-without-weakness"), unitCost)
            - readInt(row.getAttribute("data-cost-with-weakness"), unitCost),
        );
      }
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = ["vampire-age", "vampire-capacity", "vampire-power"].includes(kind)
          ? `(${base + value})`
          : value > 1 ? `(Rang ${value})` : "";
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    } else if (kind === "magic-spell") {
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, 0, 1);
      cost = value * readInt(row.getAttribute("data-unit-cost"), 0);
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
    } else if (["brew", "advanced-buy", "advanced-remove", "advanced-bonus", "advanced-weapon"].includes(kind)) {
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, 0, readInt(row.getAttribute("data-max"), 1));
      cost = value * readInt(row.getAttribute("data-unit-cost"), 0);
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (kind === "advanced-weapon" && infoEl) {
        const sideChoice = row.querySelector("[data-advanced-weapon-side]");
        const side = sideChoice
          ? (sideChoice.checked ? "damage" : "maneuver")
          : row.getAttribute("data-first-bonus");
        const steps = readInt(row.getAttribute("data-maneuver"), 0)
          + readInt(row.getAttribute("data-damage"), 0) + value;
        const first = Math.ceil(steps / 2);
        const second = Math.floor(steps / 2);
        const bonus = side === "damage"
          ? `+${second} / +${first}`
          : `+${first} / +${second}`;
        infoEl.textContent = bonus;
        const sourceBonus = weaponSources.get(row.getAttribute("data-key"))
          ?.querySelector("[data-advanced-weapon-bonus]");
        if (sourceBonus) {
          sourceBonus.textContent = bonus;
        }
      }
    } else if (kind === "magic-aspect") {
      const base = readInt(row.getAttribute("data-base"), 0);
      const minAdd = -base;
      const max = readInt(row.getAttribute("data-max"), base);
      const remaining = readInt(row.getAttribute("data-remaining"), max);
      const maxAdd = Math.max(0, Math.min(max - base, remaining - selectedMagicAspectLevels(row)));
      const hidden = row.querySelector("[data-learn-hidden]");
      value = clamp(value, minAdd, maxAdd);
      cost = value * readInt(row.getAttribute("data-cost-per-level"), 4);
      if (hidden instanceof HTMLInputElement) {
        hidden.value = String(value);
      }
      if (infoEl) {
        infoEl.textContent = `(${base + value})`;
      }
      valueInput.min = String(minAdd);
      valueInput.max = String(maxAdd);
    }

    valueInput.value = String(value);
    if (kind === "magic-spell") {
      const slotCost = readInt(row.getAttribute("data-slot-cost"), 1);
      const costLabel = row.getAttribute("data-cost-label") || `${slotCost} Slot${slotCost === 1 ? "" : "s"}`;
      costCell.textContent = value > 0 ? costLabel : "0";
    } else {
      costCell.textContent = `${cost} EP`;
    }
    return {
      cost,
      invalidWrite,
      spellSlots: kind === "magic-spell" ? value * readInt(row.getAttribute("data-slot-cost"), 1) : 0,
      spellSlotSourceCost: kind === "magic-spell"
        ? value * readInt(row.getAttribute("data-slot-source-cost"), readInt(row.getAttribute("data-slot-cost"), 1))
        : 0,
      spellSlotSourceKey: kind === "magic-spell" ? row.getAttribute("data-slot-source-key") || "" : "",
      spellSlotSourceName: kind === "magic-spell" ? row.getAttribute("data-slot-source-name") || "" : "",
      spellSlotSourceRemaining: kind === "magic-spell"
        ? readInt(row.getAttribute("data-slot-source-remaining"), Number.MAX_SAFE_INTEGER)
        : Number.MAX_SAFE_INTEGER,
      brewSlots: kind === "brew" ? value : 0,
    };
  };

  const refreshTotals = () => {
    syncCareerCart();
    weaponSources.forEach((source) => {
      const bonus = source.querySelector("[data-advanced-weapon-bonus]");
      if (bonus) {
        bonus.textContent = `+${readInt(source.getAttribute("data-maneuver"), 0)} / +${readInt(source.getAttribute("data-damage"), 0)}`;
      }
    });
    let spent = 0;
    let spentSpellSlots = 0;
    let spentBrewSlots = 0;
    let invalidWrite = false;
    const spentSpellSlotsBySource = new Map();
    const spellSlotSourceLimits = new Map();
    getRows().sort((a, b) => (
      readInt(b.getAttribute("data-slot-grade"), 0) - readInt(a.getAttribute("data-slot-grade"), 0)
    )).forEach((row) => {
      const freeSourceKey = row.getAttribute("data-free-source-key") || "";
      if (freeSourceKey) {
        const choices = JSON.parse(row.getAttribute("data-free-sources") || "null") || [{
          key: freeSourceKey,
          remaining: readInt(row.getAttribute("data-slot-source-remaining"), 0),
          input_name: row.getAttribute("data-free-input-name"),
          label: row.getAttribute("data-free-source-label"),
          name: row.getAttribute("data-slot-source-name"),
        }];
        const choice = choices.find((option) => (spentSpellSlotsBySource.get(option.key) || 0) < option.remaining);
        const paid = !choice;
        row.setAttribute("data-unit-cost", paid ? "2" : "0");
        row.setAttribute("data-slot-cost", paid ? "0" : "1");
        row.setAttribute("data-slot-source-cost", paid ? "0" : "1");
        row.setAttribute("data-slot-source-key", choice?.key || "");
        if (choice) {
          row.setAttribute("data-slot-source-remaining", String(choice.remaining));
          row.setAttribute("data-slot-source-name", choice.name || "");
        }
        row.setAttribute("data-cost-label", paid ? "2 EP" : "1 Slot");
        const hidden = row.querySelector("[data-learn-hidden]");
        if (hidden instanceof HTMLInputElement) {
          hidden.name = paid
            ? `learn_arcane_extra_spell_${row.getAttribute("data-spell-id")}`
            : choice.input_name;
        }
        const label = row.querySelector("[data-learn-spell-source-label]");
        if (label) {
          label.textContent = paid ? "Zusatzzauber" : choice.label;
        }
      }
      const result = syncRow(row);
      spent += result.cost;
      spentSpellSlots += result.spellSlots;
      spentBrewSlots += result.brewSlots || 0;
      invalidWrite = invalidWrite || result.invalidWrite;
      if (result.spellSlotSourceCost > 0 && result.spellSlotSourceKey) {
        spentSpellSlotsBySource.set(
          result.spellSlotSourceKey,
          (spentSpellSlotsBySource.get(result.spellSlotSourceKey) || 0) + result.spellSlotSourceCost,
        );
        spellSlotSourceLimits.set(result.spellSlotSourceKey, {
          name: result.spellSlotSourceName || result.spellSlotSourceKey,
          remaining: result.spellSlotSourceRemaining,
        });
      }
    });
    document.querySelectorAll('[data-learn-source][data-input-name^="learn_arcane_free_spell_"]').forEach((source) => {
      const sourceKey = source.getAttribute("data-slot-source-key") || "";
      const remaining = readInt(source.getAttribute("data-slot-source-remaining"), 0);
      const choices = JSON.parse(source.getAttribute("data-free-sources") || "null");
      const paid = choices?.length
        ? !choices.some((choice) => (spentSpellSlotsBySource.get(choice.key) || 0) < choice.remaining)
        : (spentSpellSlotsBySource.get(sourceKey) || 0) >= remaining;
      const cost = source.querySelector("[data-learn-spell-offer-cost]");
      if (cost) {
        cost.textContent = paid ? "2 EP" : "1 Slot";
      }
    });
    const budget = getBudget();
    const npc = isNpc();
    const remaining = npc ? getUsedExperience() + spent : budget - spent;
    const spellSlotBudget = readInt(document.getElementById("learnBudgetPanel")?.getAttribute("data-learn-spell-slot-budget") || "0", 0);
    const magicBudgetPanel = document.querySelector("[data-learn-magic-budget]");
    const spellSlotSpentBase = readInt(
      magicBudgetPanel?.getAttribute("data-base-spent-slots")
        || document.getElementById("learnSpellSlotSpentValue")?.getAttribute("data-base-spent-slots")
        || "0",
      0,
    );
    const spellSlotSpentTotal = spellSlotSpentBase + spentSpellSlots;
    const spellSlotRemaining = spellSlotBudget - spellSlotSpentTotal;
    const liveBudgetEl = document.getElementById("learnBudgetValue");
    const liveSpentEl = document.getElementById("learnSpentValue");
    const liveRemainingEl = document.getElementById("learnRemainingValue");
    const liveSpellSlotBudgetEl = document.getElementById("learnSpellSlotBudgetValue");
    const liveSpellSlotSpentEl = document.getElementById("learnSpellSlotSpentValue");
    const liveSpellSlotRemainingEl = document.getElementById("learnSpellSlotRemainingValue");
    const liveValidationHint = document.getElementById("learnValidationHint");
    const brewBudgetPanel = document.querySelector("[data-learn-brew-budget]");
    const brewSlotRemainingEl = document.querySelector("[data-learn-brew-slot-remaining]");
    const brewSlotBudget = readInt(brewBudgetPanel?.getAttribute("data-brew-slot-remaining") || "0", 0);
    const brewSlotRemaining = brewSlotBudget - spentBrewSlots;
    const freeLanguageBudget = readInt(document.getElementById("learnBudgetPanel")?.getAttribute("data-free-language-budget"), 0);
    const freeLanguageRemaining = freeLanguageBudget - getRows().filter((row) => row.querySelector("[data-learn-lang-free]")?.checked).length;
    if (liveBudgetEl) {
      liveBudgetEl.textContent = `${npc ? getUsedExperience() : budget} EP`;
    }
    if (liveSpentEl) {
      liveSpentEl.textContent = `${spent} EP`;
    }
    if (liveRemainingEl) {
      liveRemainingEl.textContent = `${remaining} EP`;
      liveRemainingEl.classList.toggle("is-negative", remaining < 0);
    }
    if (liveSpellSlotBudgetEl) {
      liveSpellSlotBudgetEl.textContent = `${spellSlotBudget}`;
    }
    if (liveSpellSlotSpentEl) {
      liveSpellSlotSpentEl.textContent = `${spellSlotSpentTotal}`;
      liveSpellSlotSpentEl.classList.toggle("is-negative", spellSlotRemaining < 0);
    }
    if (liveSpellSlotRemainingEl) {
      liveSpellSlotRemainingEl.textContent = `${spellSlotRemaining}`;
      liveSpellSlotRemainingEl.classList.toggle("is-negative", spellSlotRemaining < 0);
    }
    if (brewSlotRemainingEl) {
      brewSlotRemainingEl.textContent = String(brewSlotRemaining);
      brewSlotRemainingEl.classList.toggle("is-negative", brewSlotRemaining < 0);
    }
    Array.from(document.querySelectorAll("[data-learn-slot-source-chip]")).forEach((chip) => {
      if (!(chip instanceof HTMLElement)) {
        return;
      }
      const sourceKey = chip.getAttribute("data-slot-source-key") || "";
      const baseRemaining = readInt(chip.getAttribute("data-slot-source-remaining"), 0);
      const selected = spentSpellSlotsBySource.get(sourceKey) || 0;
      const sourceRemaining = baseRemaining - selected;
      const countEl = chip.querySelector("[data-learn-slot-source-count]");
      if (countEl) {
        countEl.textContent = String(sourceRemaining);
      }
      chip.setAttribute("data-slot-source-current-remaining", String(sourceRemaining));
      chip.classList.toggle("is-negative", sourceRemaining < 0);
      chip.classList.toggle("is-empty", sourceRemaining === 0);
    });
    syncSpellSlotTable();
    syncSpellSlotCards(spentSpellSlotsBySource);
    if (liveValidationHint) {
      const messages = [];
      if (!npc && remaining < 0) {
        messages.push("Zu wenig EP fuer die ausgewaehlten Lernschritte.");
      }
      if (spellSlotRemaining < 0) {
        messages.push("Zu viele Zauber-Slots ausgewaehlt.");
      }
      if (brewSlotRemaining < 0) {
        messages.push("Zu viele Gebraeue fuer die freien Almanach-Slots ausgewaehlt.");
      }
      Array.from(spentSpellSlotsBySource.entries()).forEach(([sourceKey, selected]) => {
        const limit = spellSlotSourceLimits.get(sourceKey);
        if (limit && selected > limit.remaining) {
          messages.push(`${limit.name}: Zu viele gebundene Zauber-Slots ausgewaehlt.`);
        }
      });
      if (invalidWrite) {
        messages.push("Lesen und Schreiben benoetigt Sprachlevel 3.");
      }
      if (freeLanguageRemaining < 0) {
        messages.push("Zu viele kostenlose Sprachen für den natürlichen INT-Mod ausgewählt.");
      }
      liveValidationHint.hidden = messages.length === 0;
      liveValidationHint.textContent = messages.join(" ");
    }
    applyBtn.disabled = (
      (getRows().length === 0 && !form.querySelector("#learnPendingChoiceInputs input"))
      || (!npc && remaining < 0)
      || invalidWrite
      || freeLanguageRemaining < 0
      || spellSlotRemaining < 0
      || brewSlotRemaining < 0
      || Array.from(spentSpellSlotsBySource.entries()).some(([sourceKey, selected]) => {
        const limit = spellSlotSourceLimits.get(sourceKey);
        return Boolean(limit) && selected > limit.remaining;
      })
    );
    form.dispatchEvent(new CustomEvent("learn:plan-updated", {
      detail: { spent, remaining, spellSlotRemaining, brewSlotRemaining, freeLanguageRemaining },
    }));
  };

  const bindRow = (row) => {
    row.querySelectorAll("[data-learn-entity-choice], [data-organization-rank-choice]").forEach((select) => {
      select.addEventListener("change", refreshTotals);
    });
    const valueInput = row.querySelector("[data-learn-value]");
    const removeBtn = row.querySelector("[data-learn-remove]");
    const writeInput = row.querySelector("[data-learn-lang-write]");
    const freeLanguageInput = row.querySelector("[data-learn-lang-free]");
    if (freeLanguageInput instanceof HTMLInputElement) {
      freeLanguageInput.addEventListener("change", refreshTotals);
    }
    const decBtn = row.querySelector("[data-learn-step-dec]");
    const incBtn = row.querySelector("[data-learn-step-inc]");
    const vampirePowerWeaknessChoice = row.querySelector("[data-vampire-power-weakness-choice]");
    const weaponSide = row.querySelector("[data-advanced-weapon-side]");
    if (weaponSide instanceof HTMLInputElement) {
      weaponSide.addEventListener("change", refreshTotals);
    }

    if (valueInput instanceof HTMLInputElement) {
      valueInput.addEventListener("input", refreshTotals);
      valueInput.addEventListener("change", refreshTotals);
    }
    if (valueInput instanceof HTMLInputElement && decBtn instanceof HTMLButtonElement) {
      decBtn.addEventListener("click", () => {
        const current = readInt(valueInput.value, 0);
        const min = readInt(valueInput.min, 0);
        const max = valueInput.max ? readInt(valueInput.max, Number.MAX_SAFE_INTEGER) : Number.MAX_SAFE_INTEGER;
        valueInput.value = String(clamp(current - 1, min, max));
        refreshTotals();
      });
    }
    if (valueInput instanceof HTMLInputElement && incBtn instanceof HTMLButtonElement) {
      incBtn.addEventListener("click", () => {
        const current = readInt(valueInput.value, 0);
        const min = readInt(valueInput.min, 0);
        const max = valueInput.max ? readInt(valueInput.max, Number.MAX_SAFE_INTEGER) : Number.MAX_SAFE_INTEGER;
        valueInput.value = String(clamp(current + 1, min, max));
        refreshTotals();
      });
    }
    if (writeInput instanceof HTMLInputElement) {
      writeInput.addEventListener("change", () => {
        writeInput.dataset.learnWriteTouched = "1";
        refreshTotals();
      });
    }
    if (vampirePowerWeaknessChoice instanceof HTMLInputElement) {
      vampirePowerWeaknessChoice.addEventListener("change", refreshTotals);
    }
    if (removeBtn instanceof HTMLButtonElement) {
      removeBtn.addEventListener("click", () => {
        row.remove();
        ensureEmptyRow();
        refreshTotals();
      });
    }
  };

  const createRowFromSource = (source, specification = "") => {
    const kind = source.getAttribute("data-kind") || "";
    const key = source.getAttribute("data-key") || "";
    const name = source.getAttribute("data-name") || key;
    const safeName = escapeHtml(name);
    if (!kind || (!key && kind !== "skill-new-spec")) {
      return null;
    }

    const row = document.createElement("tr");
    row.setAttribute("data-learn-cart-item", "");
    row.setAttribute("data-kind", kind);
    row.setAttribute("data-key", key);

    if (kind === "attr") {
      const shortName = source.getAttribute("data-short") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const min = readInt(source.getAttribute("data-min"), 0);
      const max = readInt(source.getAttribute("data-max"), 0);
      const premiumThreshold = readInt(source.getAttribute("data-premium-threshold"), max - 2);
      const minAdd = Math.min(0, min - base);
      const maxAdd = Math.max(0, max - base);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = maxAdd > 0 ? 1 : 0;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-min", String(min));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-premium-threshold", String(premiumThreshold));
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>(${base + startAdd})</span><input type="hidden" name="learn_attr_add_${shortName}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "skill") {
      const slug = source.getAttribute("data-slug") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const max = readInt(source.getAttribute("data-max"), 10);
      const aboveBaseCost = readInt(source.getAttribute("data-above-base-cost"), 2);
      const minAdd = -base;
      const maxAdd = Math.max(0, max - base);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = maxAdd > 0 ? 1 : 0;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-above-base-cost", String(aboveBaseCost));
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>(${base + startAdd})</span><input type="hidden" name="learn_skill_add_${slug}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "skill-cs") {
      const csId = source.getAttribute("data-cs-id") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const max = readInt(source.getAttribute("data-max"), 10);
      const aboveBaseCost = readInt(source.getAttribute("data-above-base-cost"), 2);
      const minAdd = -base;
      const maxAdd = Math.max(0, max - base);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = maxAdd > 0 ? 1 : 0;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-above-base-cost", String(aboveBaseCost));
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>(${base + startAdd})</span><input type="hidden" name="learn_skill_cs_${csId}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "skill-new-spec") {
      const slug = source.getAttribute("data-slug") || "";
      const max = readInt(source.getAttribute("data-max"), 10);
      const aboveBaseCost = readInt(source.getAttribute("data-above-base-cost"), 2);
      const spec = specification;
      if (!spec || !spec.trim()) {
        return null;
      }
      const specTrimmed = spec.trim();
      const uniqueKey = `skill-new-spec:${slug}:${specTrimmed}`;
      const existingInCart = getRows().find((entry) => entry.getAttribute("data-key") === uniqueKey);
      if (existingInCart) {
        const input = existingInCart.querySelector("[data-learn-value]");
        if (input instanceof HTMLInputElement) {
          input.focus();
        }
        return null;
      }
      const idx = newSpecCounter;
      newSpecCounter += 1;
      const startAdd = 1;
      row.setAttribute("data-key", uniqueKey);
      row.setAttribute("data-base", "0");
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-above-base-cost", String(aboveBaseCost));
      row.innerHTML = `
        <td>
          <span>${escapeHtml(name)}: ${escapeHtml(specTrimmed)}</span>
          <span data-learn-level-info>(${startAdd})</span>
          <input type="hidden" name="learn_new_skill_slug_${idx}" value="${escapeHtml(slug)}">
          <label class="learn_spec_name">Bezeichnung <input type="text" name="learn_new_skill_spec_${idx}" value="${escapeHtml(specTrimmed)}" required aria-label="Bezeichnung der Spezialisierung"></label>
          <input type="hidden" name="learn_new_skill_level_${idx}" value="${startAdd}" data-learn-hidden>
        </td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="0" max="${max}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "trait") {
      const slug = source.getAttribute("data-slug") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const max = readInt(source.getAttribute("data-max"), Infinity);
      const pointsPerLevel = readInt(source.getAttribute("data-ppl"), 0);
      const traitType = source.getAttribute("data-trait-type") || "";
      const minLevel = readInt(source.getAttribute("data-min"), 1);
      const minAdd = -base - (minLevel === 0 ? 1 : 0);
      const maxAdd = Math.max(0, max - base);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = minLevel === 0 ? 0 : (maxAdd > 0 ? 1 : 0);
      let specificationOptions = [];
      try {
        specificationOptions = JSON.parse(
          source.getAttribute("data-specification-options") || "[]"
        );
      } catch (_error) {
        specificationOptions = [];
      }
      const currentOption = source.getAttribute("data-specification-option") || "";
      const currentSpecification = source.getAttribute("data-specification") || "";
      const ownedZero = source.dataset.owned === "1" && base === 0;
      let specificationInput = "";
      let entityChoices = [];
      try {
        entityChoices = JSON.parse(source.getAttribute("data-entity-choices") || "[]");
      } catch (_error) {
        entityChoices = [];
      }
      const entityInputs = entityChoices.map((choice) => {
        if ((choice.selected_label || ownedZero) && !choice.editable) {
          const rankData = choice.organization_ranks?.length
            ? ` data-organization-name="${escapeHtml(choice.organization_name)}" data-organization-ranks="${escapeHtml(JSON.stringify(choice.organization_ranks))}"` : "";
          const rankInput = rankData && choice.rank_field_name
            ? `<select class="learn_trait_spec_select" name="${escapeHtml(choice.rank_field_name)}" data-organization-rank-choice data-selected-rank="${escapeHtml(choice.selected_rank)}" aria-label="Rang"></select>` : "";
          return `<label class="learn_trait_spec_control"><span class="learn_trait_spec_label">${escapeHtml(choice.name)}</span><span class="learn_trait_spec_field"${rankData}>${escapeHtml(choice.selected_label || "Auswahl noch offen")}</span>${rankInput}</label>`;
        }
        const options = ['<option value="">Bitte wählen</option>'].concat(
          choice.options.map((option) => `<option value="${escapeHtml(option.value)}"${String(option.value) === String(choice.selected_value) ? " selected" : ""} data-requires-specification="${option.requires_specification ? "1" : "0"}">${escapeHtml(option.label)}${option.meta ? ` – ${escapeHtml(option.meta)}` : ""}</option>`),
        ).join("");
        return `<label class="learn_trait_spec_control">
          <span class="learn_trait_spec_label">${escapeHtml(choice.name)}</span>
          <span class="learn_trait_spec_field">
            <select class="learn_trait_spec_select" name="${escapeHtml(choice.field_name)}" data-learn-entity-choice data-choice-required="${choice.required ? "1" : "0"}">${options}</select>
            <span data-learn-entity-name-wrap hidden><input class="learn_trait_spec_input" name="${escapeHtml(choice.field_name)}_specification" value="${escapeHtml(choice.custom_name || "")}" maxlength="200" placeholder="Name der Organisation" aria-label="Name der Organisation" data-learn-entity-name disabled></span>
          </span>
        </label>`;
      }).join("");
      if (ownedZero) {
        const option = specificationOptions.find((entry) => String(entry.id) === currentOption);
        specificationInput = `
          <span class="learn_trait_spec_field">${escapeHtml(option?.name || currentSpecification)}</span>
          <input type="hidden" name="learn_trait_spec_option_${slug}" value="${escapeHtml(currentOption)}">
          <input type="hidden" name="learn_trait_spec_text_${slug}" value="${escapeHtml(currentSpecification)}">`;
      } else if (Array.isArray(specificationOptions) && specificationOptions.length) {
        const optionMarkup = ['<option value="">Bitte wählen</option>'].concat(
          specificationOptions.map((entry) => {
            const selected = String(entry.id) === currentOption ? " selected" : "";
            return `<option value="${entry.id}"${selected}>${escapeHtml(entry.name)}</option>`;
          })
        ).join("");
        specificationInput = `
          <label class="learn_trait_spec_control">
            <span class="learn_trait_spec_label">Spezifikation</span>
            <span class="learn_trait_spec_field">
              <select class="learn_trait_spec_select" name="learn_trait_spec_option_${slug}" required aria-label="Spezifikation für ${safeName}">${optionMarkup}</select>
            </span>
          </label>`;
      } else if (source.getAttribute("data-has-specification") === "1") {
        specificationInput = `
          <label class="learn_trait_spec_control">
            <span class="learn_trait_spec_label">Spezifikation</span>
            <input class="learn_trait_spec_input" name="learn_trait_spec_text_${slug}" value="${escapeHtml(currentSpecification)}" aria-label="Spezifikation für ${safeName}">
          </label>`;
      }
      row.classList.add("learn_trait_cart_row");
      row.setAttribute("data-min", String(minLevel));
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", Number.isFinite(max) ? String(max) : "");
      row.setAttribute("data-ppl", String(pointsPerLevel));
      row.setAttribute("data-trait-type", traitType);
      row.dataset.pointCurve = source.dataset.pointCurve || "";
      row.innerHTML = `
        <td>
          <div class="learn_cart_entry">
            <div class="learn_cart_entry_title"><span>${safeName}</span><span class="learn_cart_entry_level" data-learn-level-info>(${base + startAdd})</span></div>
            <input type="hidden" name="learn_trait_add_${slug}" value="${startAdd}" data-learn-hidden>
            ${entityInputs}${specificationInput}
          </div>
        </td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" ${Number.isFinite(maxAdd) ? `max="${maxAdd}"` : ""} value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "lang") {
      const slug = source.getAttribute("data-slug") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const freeAvailable = source.getAttribute("data-free-language") === "1";
      const min = readInt(source.getAttribute("data-min"), 0);
      const minAdd = min - base;
      const max = readInt(source.getAttribute("data-max"), 0);
      const maxAdd = Math.max(0, max - base);
      const baseWrite = source.getAttribute("data-write") === "1";
      const mother = source.getAttribute("data-mother") === "1";
      if (maxAdd < 1 && minAdd === 0 && max < LANGUAGE_LITERACY_MIN_LEVEL && !baseWrite) {
        return null;
      }
      const startAdd = freeAvailable ? 3 - base : maxAdd > 0 ? 1 : 0;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-min", String(min));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-write", baseWrite ? "1" : "0");
      row.setAttribute("data-mother", mother ? "1" : "0");
      row.innerHTML = `
        <td>
          <div class="learn_lang_name_wrap">
            <span>${safeName}</span>
            <span data-learn-level-info>(${base + startAdd})</span>
            <label class="learn_lang_write"><input type="checkbox" data-learn-lang-write ${baseWrite ? "checked" : ""}> Schreiben</label>
            ${freeAvailable ? '<label class="learn_lang_write"><input type="checkbox" data-learn-lang-free checked> Kostenlos auf Fließend</label>' : ""}
          </div>
          <input type="hidden" name="learn_lang_add_${slug}" value="${startAdd}" data-learn-hidden>
          <input type="hidden" name="learn_lang_write_${slug}" value="0" data-learn-lang-write-hidden>
          ${freeAvailable ? `<input type="hidden" name="learn_lang_free_${slug}" value="1" data-learn-lang-free-hidden>` : ""}
        </td>
        <td>
          <div class="learn_lang_value_wrap">
            <div class="shop_qty_stepper">
              <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
              <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
              <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
            </div>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "school") {
      const schoolId = source.getAttribute("data-id") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const minAdd = -base;
      const max = readInt(source.getAttribute("data-max"), base);
      const maxAdd = Math.max(0, max - base);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = maxAdd > 0 ? 1 : 0;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", String(max));
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>(${base + startAdd})</span><input type="hidden" name="learn_school_add_${schoolId}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "lesson") {
      const lessonId = source.getAttribute("data-id") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const purchaseCost = readInt(source.getAttribute("data-purchase-cost"), 8);
      const paidEp = readInt(source.getAttribute("data-paid-ep"), 0);
      const canUnlearn = source.getAttribute("data-can-unlearn") === "1";
      if (base > 0 && !canUnlearn) {
        return null;
      }
      const minAdd = base > 0 ? -1 : 0;
      const maxAdd = base > 0 ? 0 : 1;
      const startAdd = base > 0 ? -1 : 1;
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-purchase-cost", String(purchaseCost));
      row.setAttribute("data-paid-ep", String(paidEp));
      row.setAttribute("data-can-unlearn", canUnlearn ? "1" : "0");
      row.innerHTML = `
        <td><span>${safeName}</span><input type="hidden" name="learn_lesson_add_${lessonId}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value readonly>
          </div>
        </td>
        <td data-learn-cost>${startAdd > 0 ? purchaseCost : -paidEp} EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (["vampire-age", "vampire-capacity", "vampire-power", "vampire-power-remove", "vampire-buyoff", "vampire-trait", "vampire-trait-remove"].includes(kind)) {
      const id = source.getAttribute("data-id") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const max = readInt(source.getAttribute("data-max"), 1);
      const minAdd = kind === "vampire-age" ? Math.min(0, 1 - base) : 0;
      const unitCost = readInt(source.getAttribute("data-unit-cost"), 0);
      const costWithWeakness = readInt(source.getAttribute("data-cost-with-weakness"), unitCost);
      const costWithoutWeakness = readInt(source.getAttribute("data-cost-without-weakness"), unitCost);
      const inputName = kind === "vampire-age"
        ? "learn_vampire_age_add"
        : kind === "vampire-capacity"
          ? "learn_vampire_capacity_add"
          : kind === "vampire-power"
            ? `learn_vampire_power_${id}`
            : kind === "vampire-power-remove"
              ? `learn_vampire_power_remove_${id}`
            : kind === "vampire-buyoff"
              ? `learn_vampire_buyoff_${id}`
              : kind === "vampire-trait-remove"
                ? `learn_vampire_trait_remove_${id}`
                : `learn_vampire_trait_${id}`;
      const maxAdd = ["vampire-age", "vampire-capacity", "vampire-power"].includes(kind)
        ? Math.max(0, max - base)
        : max;
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const fixed = ["vampire-power-remove", "vampire-buyoff", "vampire-trait", "vampire-trait-remove"].includes(kind) || (kind === "vampire-power" && maxAdd === 1);
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-unit-cost", String(unitCost));
      row.setAttribute("data-cost-with-weakness", String(costWithWeakness));
      row.setAttribute("data-cost-without-weakness", String(costWithoutWeakness));
      const weaknessChoice = kind === "vampire-power" && source.getAttribute("data-can-choose-without-weakness") === "1"
        ? `<label class="learn_vampire_weakness_choice"><input type="checkbox" name="learn_vampire_power_weakness_${id}" value="without" data-vampire-power-weakness-choice> Schwäche entfernen: ${safeName}</label>`
        : "";
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>${["vampire-age", "vampire-capacity", "vampire-power"].includes(kind) ? `(${base + 1})` : ""}</span><input type="hidden" name="${inputName}" value="1" data-learn-hidden></td>
        <td><div class="shop_qty_stepper">
          ${fixed ? "" : '<button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>'}
          <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="1" data-learn-value ${fixed ? "readonly" : ""}>
          ${fixed ? "" : '<button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhöhen">+</button>'}
        </div>${weaknessChoice}</td>
        <td data-learn-cost>${unitCost} EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "magic-spell") {
      const spellId = source.getAttribute("data-id") || "";
      row.setAttribute("data-spell-id", spellId);
      const sourceLabel = source.getAttribute("data-source-label") || "";
      const ownerName = source.getAttribute("data-owner-name") || "";
      const ownerSymbol = source.getAttribute("data-owner-symbol") || "*";
      const ownerSymbolImageUrl = source.getAttribute("data-owner-symbol-image-url") || "";
      const inputName = source.getAttribute("data-input-name") || `learn_magic_spell_${spellId}`;
      const level = readInt(source.getAttribute("data-level"), 1);
      const gradeLabel = source.getAttribute("data-grade-label") || String(level);
      const slotCost = readInt(source.getAttribute("data-slot-cost"), 1);
      row.setAttribute("data-unit-cost", source.getAttribute("data-unit-cost") || "0");
      const costLabel = source.getAttribute("data-cost-label") || `${slotCost} Slot${slotCost === 1 ? "" : "s"}`;
      const slotSourceKey = source.getAttribute("data-slot-source-key") || "";
      const slotSourceName = source.getAttribute("data-slot-source-name") || ownerName;
      const slotSourceRemaining = source.getAttribute("data-slot-source-remaining") || "0";
      const slotSourceCost = source.getAttribute("data-slot-source-cost") || String(slotCost);
      if (inputName.startsWith("learn_arcane_free_spell_")) {
        row.setAttribute("data-free-source-key", slotSourceKey);
        const freeSources = source.getAttribute("data-free-sources");
        if (freeSources && freeSources !== "[]") {
          row.setAttribute("data-free-sources", freeSources);
        }
        row.setAttribute("data-free-input-name", inputName);
        row.setAttribute("data-free-source-label", sourceLabel);
      }
      const symbolMarkup = ownerSymbolImageUrl
        ? `<img class="learn_spell_symbol__image" src="${escapeHtml(ownerSymbolImageUrl)}" alt="" width="18" height="18">`
        : escapeHtml(ownerSymbol);
      row.setAttribute("data-slot-cost", String(slotCost));
      row.setAttribute("data-cost-label", costLabel);
      row.setAttribute("data-slot-source-key", slotSourceKey);
      row.setAttribute("data-slot-source-name", slotSourceName);
      row.setAttribute("data-slot-source-remaining", slotSourceRemaining);
      row.setAttribute("data-slot-source-cost", slotSourceCost);
      row.setAttribute("data-slot-grade", String(level));
      row.innerHTML = `
        <td>
          <span>${safeName}</span>
          <span class="learn_meta_value learn_cart_spell_meta" aria-label="${escapeHtml(ownerName)}, Grad ${escapeHtml(gradeLabel)}">
            <span class="learn_spell_symbol" title="${escapeHtml(ownerName)}" aria-hidden="true">${symbolMarkup}</span>
            <span class="learn_spell_grade">Grad ${escapeHtml(gradeLabel)}</span>
            ${sourceLabel ? `<span data-learn-spell-source-label>${escapeHtml(sourceLabel)}</span>` : ""}
          </span>
          <input type="hidden" name="${escapeHtml(inputName)}" value="1" data-learn-hidden>
        </td>
        <td>
          <div class="shop_qty_stepper">
            <input class="shop_cart_qty_input" type="number" min="0" max="1" value="1" data-learn-value>
          </div>
        </td>
        <td data-learn-cost>${escapeHtml(costLabel)}</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (["brew", "advanced-buy", "advanced-remove", "advanced-bonus", "advanced-weapon"].includes(kind)) {
      const itemId = source.getAttribute("data-id") || "";
      const unitCost = readInt(source.getAttribute("data-unit-cost"), 0);
      const max = readInt(source.getAttribute("data-max"), 1);
      const inputName = source.getAttribute("data-input-name") || `learn_brew_${itemId}`;
      row.setAttribute("data-unit-cost", String(unitCost));
      row.setAttribute("data-max", String(max));
      let sideChoice = "";
      if (kind === "advanced-weapon") {
        for (const attribute of ["data-maneuver", "data-damage", "data-first-bonus"]) {
          row.setAttribute(attribute, source.getAttribute(attribute) || "");
        }
        if (source.getAttribute("data-new") === "1") {
          sideChoice = `
            <label class="learn_weapon_side_switch" title="Startbonus wählen">
              <input type="checkbox" name="${escapeHtml(source.getAttribute("data-side-name") || "")}" value="damage" data-advanced-weapon-side aria-label="Schaden zuerst">
              <span class="learn_weapon_side_switch__track" aria-hidden="true"><span>Manöver</span><span>Schaden</span></span>
            </label>`;
        }
      }
      const displayName = source.hasAttribute("data-career-path")
        ? `<strong>${escapeHtml(source.getAttribute("data-career-name") || "")}:</strong> ${escapeHtml(source.getAttribute("data-career-technique") || "")}`
        : `<span>${safeName}</span>`;
      row.innerHTML = `
        <td>${displayName}${kind === "advanced-weapon" ? `<div class="learn_weapon_cart_bonus"><span data-learn-level-info></span>${sideChoice}</div>` : ""}<input type="hidden" name="${escapeHtml(inputName)}" value="1" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            ${max > 1 ? '<button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Anzahl verringern">-</button>' : ""}
            <input class="shop_cart_qty_input" type="number" min="0" max="${max}" value="1" data-learn-value ${max > 1 ? "" : "readonly"}>
            ${max > 1 ? '<button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Anzahl erhöhen">+</button>' : ""}
          </div>
        </td>
        <td data-learn-cost>${unitCost} EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    if (kind === "magic-aspect") {
      const aspectId = source.getAttribute("data-id") || "";
      const base = readInt(source.getAttribute("data-base"), 0);
      const minAdd = -base;
      const max = readInt(source.getAttribute("data-max"), base);
      const remaining = readInt(source.getAttribute("data-remaining"), max);
      const maxAdd = Math.max(0, Math.min(max - base, remaining - selectedMagicAspectLevels()));
      const costPerLevel = readInt(source.getAttribute("data-cost-per-level"), 4);
      if (maxAdd < 1 && minAdd === 0) {
        return null;
      }
      const startAdd = maxAdd > 0 ? 1 : Math.max(minAdd, -1);
      row.setAttribute("data-base", String(base));
      row.setAttribute("data-max", String(max));
      row.setAttribute("data-remaining", String(remaining));
      row.setAttribute("data-cost-per-level", String(costPerLevel));
      row.innerHTML = `
        <td><span>${safeName}</span> <span data-learn-level-info>(${base + startAdd})</span><input type="hidden" name="learn_magic_aspect_${aspectId}" value="${startAdd}" data-learn-hidden></td>
        <td>
          <div class="shop_qty_stepper">
            <button type="button" class="shop_step_btn" data-learn-step-dec aria-label="Wert verringern">-</button>
            <input class="shop_cart_qty_input" type="number" min="${minAdd}" max="${maxAdd}" value="${startAdd}" data-learn-value>
            <button type="button" class="shop_step_btn" data-learn-step-inc aria-label="Wert erhoehen">+</button>
          </div>
        </td>
        <td data-learn-cost>0 EP</td>
        <td><button type="button" class="shop_cart_remove_btn" data-learn-remove aria-label="Eintrag entfernen">x</button></td>
      `;
      return row;
    }

    return null;
  };

  const addFromSource = (source, specification = "") => {
    if (source.dataset.careerAvailable === "0") {
      return;
    }
    const originalSource = source;
    if (source.dataset.kind === "trait" && source.dataset.repeatable === "1"
        && source.dataset.owned !== "1") {
      source = source.cloneNode(true);
      const instance = `new-${crypto.randomUUID()}`;
      source.dataset.slug += `:instance:${instance}`;
      source.dataset.key = `trait:${source.dataset.slug}`;
      const choices = JSON.parse(source.dataset.entityChoices || "[]");
      choices.forEach(choice => {
        choice.field_name = choice.field_name.replace(/_trait_\d+_/, `_trait_${instance}_`);
      });
      source.dataset.entityChoices = JSON.stringify(choices);
    }
    const key = source.getAttribute("data-key") || "";
    const kind = source.getAttribute("data-kind") || "";
    if (!key && kind !== "skill-new-spec") {
      return;
    }
    if (kind === "skill-new-spec") {
      const existing = getRows().find((entry) => entry.learningSource === source
        && entry.querySelector('input[name^="learn_new_skill_spec_"]')?.value.trim() === specification.trim());
      if (existing) return existing;
    }
    if (key) {
      const existing = kind === "magic-spell"
        ? cartBody.querySelector(`[data-learn-cart-item][data-spell-id="${source.getAttribute("data-id")}"]`)
        : getRows().find((entry) => entry.getAttribute("data-key") === key);
      if (existing) {
        const input = existing.querySelector("[data-learn-value]");
        if (input instanceof HTMLInputElement) {
          input.focus();
        }
        return existing;
      }
    }
    const row = createRowFromSource(source, specification);
    if (!row) {
      return;
    }
    cartBody.appendChild(row);
    row.learningSource = originalSource;
    bindRow(row);
    ensureEmptyRow();
    refreshTotals();
    return row;
  };

  const getOfferCost = (source) => {
    const kind = source.dataset.kind;
    if (source.getAttribute("aria-disabled") === "true") return "";
    if (kind === "magic-spell") {
      return source.querySelector("[data-learn-spell-offer-cost]")?.textContent || source.dataset.costLabel || "";
    }
    if (kind === "skill-new-spec") return `${calcSkillCost(1)} EP`;
    if (kind === "advanced-weapon") return `${readInt(source.dataset.unitCost, 0)} EP`;
    const preview = createRowFromSource(source);
    if (!preview) return "";
    syncRow(preview);
    return preview.querySelector("[data-learn-cost]")?.textContent || "";
  };

  Array.from(document.querySelectorAll("[data-learn-source]")).forEach((source) => {
    source.addEventListener("click", () => {
      if (document.getElementById("learnInspector")) {
        form.dispatchEvent(new CustomEvent("learn:select-source", { detail: source }));
      } else {
        addFromSource(source);
      }
    });
    source.addEventListener("keydown", (event) => {
      if (event.target !== source) return;
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        source.click();
      }
    });
  });

  if (form.dataset.learnTotalsBound !== "1") {
    document.addEventListener("learn:refresh-totals", refreshTotals, form.learningListeners);
    form.dataset.learnTotalsBound = "1";
  }

  const clearCart = () => {
    getRows().forEach((row) => row.remove());
    ensureEmptyRow();
    refreshTotals();
  };

  return { clearCart, refreshTotals, addFromSource, getOfferCost };
}

function fitSpellSlotTable(form) {
  const table = form.querySelector("[data-learn-slot-table]");
  if (!table || typeof ResizeObserver === "undefined") return;
  const rows = Array.from(table.rows);
  const bonus = table.tHead.querySelector(".learn_bonus_slots");
  const columns = rows[0].cells.length - 1 - (bonus ? 1 : 0);
  if (columns < 2) return;
  let second = null;
  const observer = new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (!width) return;
    // 34px for the school symbol, 28px per counter plus 6px padding.
    const split = width < 36 + columns * 34 + (bonus?.offsetWidth || 0);
    if (split === Boolean(second)) return;
    if (split) {
      second = table.cloneNode(false);
      const head = second.createTHead();
      const body = second.createTBody();
      const start = 1 + Math.ceil(columns / 2);
      for (const row of rows) {
        const copy = row.cloneNode(false);
        copy.append(row.cells[0].cloneNode(true), ...Array.from(row.cells).slice(start));
        (row.parentElement === table.tHead ? head : body).append(copy);
      }
      table.after(second);
    } else {
      rows.forEach((row, index) => row.append(...Array.from(second.rows[index].cells).slice(1)));
      second.remove();
      second = null;
    }
  });
  observer.observe(table.parentElement);
  form.learningListeners.signal.addEventListener("abort", () => observer.disconnect(), { once: true });
}

let activeLearningListeners;

export function initLearningMenu({ choiceWindowController = null } = {}) {
  const form = document.getElementById("learnForm");
  const cartBody = document.getElementById("learnCartBody");
  const budgetEl = document.getElementById("learnBudgetValue");
  const spentEl = document.getElementById("learnSpentValue");
  const remainingEl = document.getElementById("learnRemainingValue");
  const validationHint = document.getElementById("learnValidationHint");
  const applyBtn = document.getElementById("learnApplyBtn");
  const filterInput = document.getElementById("learnFilterInput");
  const hiddenInputContainer = document.getElementById("learnPendingChoiceInputs");
  if (!form || !cartBody || !budgetEl || !spentEl || !remainingEl || !applyBtn || !hiddenInputContainer) {
    return null;
  }
  if (form.dataset.learningMenuBound === "1") {
    return null;
  }
  form.dataset.learningMenuBound = "1";
  activeLearningListeners?.abort();
  activeLearningListeners = new form.ownerDocument.defaultView.AbortController();
  form.learningListeners = { signal: activeLearningListeners.signal };

  fitSpellSlotTable(form);
  const cartController = initLearningCart(form, cartBody, budgetEl, spentEl, remainingEl, validationHint, applyBtn);
  // Calculate once after both the plan and the pending choices are bound.
  initLearningChronicle(form, cartBody, cartController, { refresh: false });
  const entityDialog = document.getElementById("learnDivineEntityDialog");
  const entityForm = document.getElementById("learnDivineEntityForm");
  if (entityDialog instanceof HTMLDialogElement && entityForm instanceof HTMLFormElement) {
    const entityOptions = Array.from(entityDialog.querySelectorAll("[data-entity-school]"));
    let entitySubmitter = null;
    form.addEventListener("submit", (event) => {
      if (form.dataset.selectedDivineEntity) return;
      const schoolInput = Array.from(form.querySelectorAll('input[name^="learn_school_add_"]'))
        .find((input) => readInt(input.value, 0) > 0 && entityOptions.some((option) =>
          option.dataset.entitySchool === input.name.replace("learn_school_add_", "")));
      const entityInput = form.querySelector('input[name="learn_divine_entity_id"]');
      const schoolId = schoolInput?.name.replace("learn_school_add_", "");
      if (!schoolId) {
        entityInput?.remove();
        return;
      }
      if (entityInput && entityOptions.some((option) =>
        option.dataset.entitySchool === schoolId && option.querySelector("input").value === entityInput.value)) return;
      entityInput?.remove();
      event.preventDefault();
      event.stopImmediatePropagation();
      entitySubmitter = event.submitter;
      entityOptions.forEach((option) => {
        const available = option.dataset.entitySchool === schoolId;
        option.hidden = !available;
        const radio = option.querySelector("input");
        radio.disabled = !available;
        radio.checked = false;
      });
      const source = form.querySelector(`[data-learn-source][data-kind="school"][data-id="${schoolId}"]`);
      entityDialog.querySelector("[data-entity-school-name]").textContent = source?.dataset.name || "Gottheit deiner Schule";
      entityDialog.showModal();
    }, { capture: true });
    entityForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const selected = entityForm.querySelector('input[name="divine_entity"]:checked');
      if (!selected) return;
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "learn_divine_entity_id";
      input.value = selected.value;
      form.appendChild(input);
      entityDialog.close();
      form.requestSubmit(entitySubmitter || applyBtn);
    });
    entityDialog.querySelectorAll("[data-entity-cancel]").forEach((button) => {
      button.addEventListener("click", () => entityDialog.close());
    });
    entityDialog.addEventListener("close", () => {
      entityDialog.querySelectorAll(".learn_entity_description:popover-open").forEach((description) => {
        description.hidePopover();
      });
    });
    form.addEventListener("learn:applied", () => {
      form.querySelector('input[name="learn_divine_entity_id"]')?.remove();
    });
  }
  const choiceController = createChoiceModalController({
    hiddenInputContainer,
    windowController: choiceWindowController,
  });

  const getRenderedPendingChoiceCount = () => Array.from(
    document.querySelectorAll("#learnChoicePanelList [data-choice-decision-id]"),
  ).filter((section) => {
    if (!(section instanceof HTMLElement)) {
      return false;
    }
    return section.dataset.choiceSaved !== "1"
      && (section.dataset.choiceInputType || "options") !== "unsupported";
  }).length;

  const syncPendingNotice = (event = null) => {
    const pendingNotices = Array.from(document.querySelectorAll("[data-pending-choice-notice]"));
    const centerPendingNotice = document.getElementById("learnPendingChoiceCenterNotice");
    const sidebarPendingNotice = document.getElementById("learnPendingChoiceNotice");
    if (!pendingNotices.length) {
      if (!event) cartController.refreshTotals();
      return;
    }
    const hasPending = choiceController
      ? choiceController.hasPendingChoices()
      : getRenderedPendingChoiceCount() > 0;
    pendingNotices.forEach((notice) => {
      if (!(notice instanceof HTMLElement)) {
        return;
      }
      notice.hidden = !hasPending;
    });
    if (sidebarPendingNotice instanceof HTMLElement) {
      sidebarPendingNotice.style.display = hasPending ? "" : "none";
    }
    if (centerPendingNotice instanceof HTMLElement) {
      centerPendingNotice.hidden = true;
      centerPendingNotice.style.display = "none";
    }
    pendingNotices.forEach((notice) => {
      const count = notice.querySelector("[data-pending-choice-count]");
      if (count) count.textContent = String(event?.detail?.pendingCount ?? getRenderedPendingChoiceCount());
    });
    cartController.refreshTotals();
  };

  form.openPendingChoices = () => {
    if (!choiceController?.openNextPendingChoice()) choiceWindowController?.open();
  };
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-pending-choice-trigger]")) form.openPendingChoices();
  }, form.learningListeners);
  document.addEventListener("learn:choices-updated", syncPendingNotice, form.learningListeners);
  syncPendingNotice();

  form.addEventListener("learn:applied", (event) => {
    const level = String(event.detail?.level || "");
    if (level !== "error") {
      cartController.clearCart();
    } else {
      cartController.refreshTotals();
      if (validationHint && event.detail?.message) {
        validationHint.textContent = String(event.detail.message);
        validationHint.hidden = false;
        validationHint.setAttribute("role", "alert");
      }
    }
  });

  const sourceFilterMenu = document.querySelector("[data-learn-magic-source-filter-menu]");
  const sourceFilterTrigger = document.querySelector("[data-learn-magic-source-filter-trigger]");
  const sourceFilterTriggerIcon = document.querySelector("[data-learn-magic-source-filter-trigger-icon]");
  const sourceFilterPopover = document.querySelector("[data-learn-magic-source-filter-popover]");
  const sourceFilterButtons = Array.from(document.querySelectorAll("[data-learn-magic-source-filter]"));
  const gradeFilterMenu = document.querySelector("[data-learn-magic-grade-filter-menu]");
  const gradeFilterTrigger = document.querySelector("[data-learn-magic-grade-filter-trigger]");
  const gradeFilterTriggerLabel = document.querySelector("[data-learn-magic-grade-filter-trigger-label]");
  const gradeFilterPopover = document.querySelector("[data-learn-magic-grade-filter-popover]");
  const gradeFilterButtons = Array.from(document.querySelectorAll("[data-learn-magic-grade-filter]"));
  const defaultSourceFilterIcon = sourceFilterTriggerIcon instanceof HTMLElement
    ? sourceFilterTriggerIcon.innerHTML
    : "";
  let activeMagicSourceFilter = "";
  let activeMagicGradeFilter = "";

  const closeMagicFilterMenus = () => {
    if (sourceFilterPopover instanceof HTMLElement) {
      sourceFilterPopover.hidden = true;
    }
    if (sourceFilterTrigger instanceof HTMLButtonElement) {
      sourceFilterTrigger.setAttribute("aria-expanded", "false");
    }
    if (gradeFilterPopover instanceof HTMLElement) {
      gradeFilterPopover.hidden = true;
    }
    if (gradeFilterTrigger instanceof HTMLButtonElement) {
      gradeFilterTrigger.setAttribute("aria-expanded", "false");
    }
  };

  const syncMagicFilterButtons = () => {
    sourceFilterButtons.forEach((button) => {
      if (!(button instanceof HTMLButtonElement)) {
        return;
      }
      const value = String(button.getAttribute("data-learn-magic-source-filter") || "all");
      const isActive = activeMagicSourceFilter ? value === activeMagicSourceFilter : value === "all";
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-pressed", isActive ? "true" : "false");
    });
    gradeFilterButtons.forEach((button) => {
      if (!(button instanceof HTMLButtonElement)) {
        return;
      }
      const value = String(button.getAttribute("data-learn-magic-grade-filter") || "all");
      const isActive = activeMagicGradeFilter ? value === activeMagicGradeFilter : value === "all";
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-pressed", isActive ? "true" : "false");
    });
    if (sourceFilterTrigger instanceof HTMLButtonElement) {
      sourceFilterTrigger.classList.toggle("is-filtered", Boolean(activeMagicSourceFilter));
    }
    if (sourceFilterTriggerIcon instanceof HTMLElement) {
      if (!activeMagicSourceFilter) {
        sourceFilterTriggerIcon.innerHTML = defaultSourceFilterIcon;
      } else {
        const selectedButton = sourceFilterButtons.find((button) => (
          button instanceof HTMLButtonElement
          && String(button.getAttribute("data-learn-magic-source-filter") || "") === activeMagicSourceFilter
        ));
        const selectedSymbol = selectedButton?.querySelector(".learn_magic_filter_symbol");
        sourceFilterTriggerIcon.innerHTML = selectedSymbol instanceof HTMLElement
          ? selectedSymbol.innerHTML
          : defaultSourceFilterIcon;
      }
    }
    if (gradeFilterTrigger instanceof HTMLButtonElement) {
      gradeFilterTrigger.classList.toggle("is-filtered", Boolean(activeMagicGradeFilter));
    }
    if (gradeFilterTriggerLabel instanceof HTMLElement) {
      gradeFilterTriggerLabel.textContent = activeMagicGradeFilter || "*";
    }
  };

  const applyLearningFilters = () => {
    const groupKey = form.querySelector("#learnGroupFilter")?.value || "";
    const activePanel = form.querySelector('[data-tab-panel]:not([hidden])');
    const needle = filterInput instanceof HTMLInputElement
      ? String(filterInput.value || "").trim().toLowerCase()
      : "";
    const rows = Array.from(document.querySelectorAll("[data-learn-source]"));
    rows.forEach((row) => {
      if (!(row instanceof HTMLElement)) {
        return;
      }
      const haystack = String(row.getAttribute("data-learn-search") || "").toLowerCase();
      const kind = row.getAttribute("data-kind") || "";
      const matchesText = needle.length === 0 || haystack.includes(needle);
      const matchesSource = !activeMagicSourceFilter
        || kind !== "magic-spell"
        || String(row.getAttribute("data-filter-source-key") || row.getAttribute("data-slot-source-key") || "") === activeMagicSourceFilter;
      const matchesGrade = !activeMagicGradeFilter
        || kind !== "magic-spell"
        || String(row.getAttribute("data-level") || "") === activeMagicGradeFilter;
      const matchesGroup = !groupKey || !activePanel?.contains(row)
        || (row.dataset.groupKey || row.closest("[data-learn-group]")?.dataset.collapseKey) === groupKey;
      row.hidden = !(matchesText && matchesSource && matchesGrade && matchesGroup && row.dataset.careerAvailable !== "0");
    });
    Array.from(document.querySelectorAll("[data-learn-group]")).forEach((group) => {
      const visible = Array.from(group.querySelectorAll("tr[data-learn-source]")).some((row) => !row.hidden);
      group.hidden = !visible;
      const count = group.querySelector(".shop_group_count");
      if (count) count.textContent = String(Array.from(group.querySelectorAll("[data-learn-source]")).filter((row) => !row.hidden).length);
    });
    syncMagicFilterButtons();
    form.dispatchEvent(new CustomEvent("learn:filters-updated"));
  };

  if (filterInput instanceof HTMLInputElement) {
    filterInput.addEventListener("input", applyLearningFilters);
  }
  form.querySelector("#learnGroupFilter")?.addEventListener("change", applyLearningFilters);
  form.addEventListener("learn:category-updated", applyLearningFilters);

  if (sourceFilterTrigger instanceof HTMLButtonElement && sourceFilterPopover instanceof HTMLElement) {
    sourceFilterTrigger.addEventListener("click", (event) => {
      event.stopPropagation();
      const willOpen = sourceFilterPopover.hidden;
      closeMagicFilterMenus();
      sourceFilterPopover.hidden = !willOpen;
      sourceFilterTrigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
    });
    sourceFilterPopover.addEventListener("click", (event) => {
      event.stopPropagation();
    });
  }

  if (gradeFilterTrigger instanceof HTMLButtonElement && gradeFilterPopover instanceof HTMLElement) {
    gradeFilterTrigger.addEventListener("click", (event) => {
      event.stopPropagation();
      const willOpen = gradeFilterPopover.hidden;
      closeMagicFilterMenus();
      gradeFilterPopover.hidden = !willOpen;
      gradeFilterTrigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
    });
    gradeFilterPopover.addEventListener("click", (event) => {
      event.stopPropagation();
    });
  }

  sourceFilterButtons.forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    button.addEventListener("click", () => {
      const value = String(button.getAttribute("data-learn-magic-source-filter") || "all");
      activeMagicSourceFilter = value === "all" ? "" : value;
      closeMagicFilterMenus();
      applyLearningFilters();
    });
  });

  gradeFilterButtons.forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    button.addEventListener("click", () => {
      const value = String(button.getAttribute("data-learn-magic-grade-filter") || "all");
      activeMagicGradeFilter = value === "all" ? "" : value;
      closeMagicFilterMenus();
      applyLearningFilters();
    });
  });

  document.addEventListener("click", (event) => {
    const target = event.target;
    const clickedSourceMenu = sourceFilterMenu instanceof HTMLElement && sourceFilterMenu.contains(target);
    const clickedGradeMenu = gradeFilterMenu instanceof HTMLElement && gradeFilterMenu.contains(target);
    if (!clickedSourceMenu && !clickedGradeMenu) {
      closeMagicFilterMenus();
    }
  }, form.learningListeners);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeMagicFilterMenus();
    }
  }, form.learningListeners);
  form.addEventListener("learn:career-updated", applyLearningFilters);
  applyLearningFilters();

  return { cartController, choiceController };
}





