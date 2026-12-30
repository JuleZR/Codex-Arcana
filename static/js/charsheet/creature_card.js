import { applyCardEdgeColors, initGodCards } from "./god_card.js?v=20261018-image-edges";
import { openCardImageCropper } from "./card_image_cropper.js";
import { initCreatureBuilder } from "./creature_builder_bridge.js?v=20261121-instance-name";
import { syncNpcSchoolPins } from "./schools_panel.js?v=20261230-spell-pins";
import { syncNpcSpellPins } from "./spell_panel.js?v=20261230-spell-pins";

export function initCreatureCards() {
  initCreatureBuilder();
  const getCsrfToken = () => {
    const tokenInput = document.querySelector("input[name='csrfmiddlewaretoken']");
    if (tokenInput instanceof HTMLInputElement && tokenInput.value) {
      return tokenInput.value;
    }
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  };

  const syncKraftbestieTemplateChoice = (form) => {
    if (!(form instanceof HTMLFormElement)) return;
    const checkbox = form.querySelector("input[name='is_kraftbestie']");
    const select = form.querySelector("select[name='creature_id']");
    if (!(checkbox instanceof HTMLInputElement) || !(select instanceof HTMLSelectElement)) return;
    const tierTypeId = checkbox.dataset.kraftbestieTierTypeId || "";
    const restrictToTier = checkbox.checked && tierTypeId;
    let firstAllowedOption = null;
    Array.from(select.options).forEach((option) => {
      const isAllowed = !restrictToTier || option.dataset.creatureTypeId === tierTypeId;
      option.disabled = !isAllowed;
      option.hidden = !isAllowed;
      if (isAllowed && firstAllowedOption === null) {
        firstAllowedOption = option;
      }
    });
    if (select.selectedOptions[0]?.disabled) {
      select.value = firstAllowedOption?.value || "";
    }
    const submitButton = form.querySelector("button[type='submit']");
    if (submitButton instanceof HTMLButtonElement) {
      submitButton.disabled = Boolean(restrictToTier && !firstAllowedOption);
    }
  };

  const fitCreatureRuleText = (card) => {
    if (!(card instanceof HTMLElement)) {
      return;
    }
    card.style.setProperty("--creature-rules-font-scale", "1");
    syncNpcSchoolPins(card);
    syncNpcSpellPins(card);
    applyCardEdgeColors(card);
  };

  const setCreatureCardUnlocked = (card, isUnlocked) => {
    if (!(card instanceof HTMLElement)) {
      return;
    }
    card.classList.toggle("is-edit-unlocked", isUnlocked);
    const toggle = card.querySelector("[data-creature-card-edit-toggle]");
    if (toggle instanceof HTMLButtonElement) {
      toggle.setAttribute("aria-pressed", isUnlocked ? "true" : "false");
      toggle.title = isUnlocked ? "Karte sperren" : "Karte freigeben";
    }
    const floatingCard = card.closest(".card-hand__floating-card");
    const drawer = floatingCard?.querySelector("[data-creature-training-drawer]");
    if (!isUnlocked && drawer instanceof HTMLElement) {
      drawer.classList.remove("is-open");
      const panel = drawer.querySelector("[data-creature-training-form]");
      const drawerToggle = drawer.querySelector("[data-creature-training-toggle]");
      if (panel instanceof HTMLElement) {
        panel.hidden = true;
      }
      if (drawerToggle instanceof HTMLButtonElement) {
        drawerToggle.setAttribute("aria-expanded", "false");
      }
    }
  };

  const bindCreatureCardEditor = (card) => {
    if (!(card instanceof HTMLElement) || card.dataset.creatureCardEditorBound === "1") {
      return;
    }
    if (!card.hasAttribute("data-creature-card-editor")) {
      return;
    }
    card.dataset.creatureCardEditorBound = "1";
    const toggle = card.querySelector("[data-creature-card-edit-toggle]");
    if (!(toggle instanceof HTMLButtonElement)) {
      return;
    }
    const imageTrigger = card.querySelector("[data-creature-card-image-trigger]");
    const removeImageButton = card.querySelector("[data-creature-card-remove-image]");
    const resetChoiceButton = card.querySelector("[data-creature-reset-choice]");
    const npcLink = card.querySelector("a[data-npc-window]");
    npcLink?.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const sheet = window.open("", "_blank", "popup,width=1440,height=960,resizable=yes,scrollbars=yes");
      if (!sheet) return;
      event.preventDefault();
      sheet.opener = null;
      sheet.location.replace(npcLink.href);
    });
    const appearanceForm = card.querySelector("[data-npc-appearance]");
    if (appearanceForm instanceof HTMLFormElement) {
      card.querySelectorAll("[data-creature-card-field]").forEach((field) => {
        field.setAttribute("form", appearanceForm.id);
      });
    }
    const imageInput = imageTrigger instanceof HTMLElement
      ? imageTrigger.querySelector('input[type="file"]')
      : null;
    const qualitySelect = card.querySelector(".creature-card-quality-select");
    let resetToastTimer = 0;

    const showResetToast = (message, kind = "hint") => {
      let toast = card.querySelector("[data-creature-reset-toast]");
      if (!(toast instanceof HTMLElement)) {
        toast = document.createElement("div");
        toast.className = "creature-card__reset-toast";
        toast.dataset.creatureResetToast = "";
        toast.setAttribute("role", "status");
        toast.setAttribute("aria-live", "polite");
        toast.setAttribute("aria-atomic", "true");
        card.append(toast);
      }
      window.clearTimeout(resetToastTimer);
      toast.textContent = message;
      toast.classList.toggle("creature-card__reset-toast--error", kind === "error");
      toast.classList.remove("is-visible");
      window.requestAnimationFrame(() => {
        toast.classList.add("is-visible");
      });
      resetToastTimer = window.setTimeout(() => {
        toast.classList.remove("is-visible");
      }, 2800);
    };

    const previewQualityPoints = () => {
      if (!(qualitySelect instanceof HTMLSelectElement)) {
        return;
      }
      const option = qualitySelect.selectedOptions?.[0];
      const floatingCard = card.closest(".card-hand__floating-card");
      const drawer = floatingCard?.querySelector("[data-creature-training-drawer]");
      if (!(option instanceof HTMLOptionElement) || !(drawer instanceof HTMLElement)) {
        return;
      }
      const qualityPoints = Number.parseInt(option.dataset.advantagePoints || "0", 10) || 0;
      const weaknessEl = drawer.querySelector("[data-creature-training-weakness-points]");
      const consumedEl = drawer.querySelector("[data-creature-training-consumed-points]");
      const qualityEl = drawer.querySelector("[data-creature-training-quality-points]");
      const openEl = drawer.querySelector("[data-creature-training-open-points]");
      const weaknessPoints = Number.parseInt(weaknessEl?.textContent || "0", 10) || 0;
      const consumedPoints = Number.parseInt(consumedEl?.textContent || "0", 10) || 0;
      if (qualityEl instanceof HTMLElement) {
        qualityEl.textContent = String(qualityPoints);
      }
      if (openEl instanceof HTMLElement) {
        openEl.textContent = String(qualityPoints + weaknessPoints - consumedPoints);
      }
    };

    if (qualitySelect instanceof HTMLSelectElement) {
      qualitySelect.addEventListener("change", (event) => {
        event.stopPropagation();
        previewQualityPoints();
        const floatingCard = card.closest(".card-hand__floating-card");
        const form = floatingCard?.querySelector("[data-creature-training-form]");
        if (form instanceof HTMLFormElement) {
          form.requestSubmit();
        }
      });
    }

    if (resetChoiceButton instanceof HTMLButtonElement) {
      resetChoiceButton.addEventListener("click", async (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (!event.shiftKey) {
          showResetToast("Zum Zurücksetzen Shift gedrückt halten und erneut klicken.");
          return;
        }
        const resetUrl = String(resetChoiceButton.dataset.resetUrl || "");
        if (!resetUrl || resetChoiceButton.disabled) {
          return;
        }
        resetChoiceButton.disabled = true;
        try {
          const response = await fetch(resetUrl, {
            method: "POST",
            headers: {
              "X-CSRFToken": getCsrfToken(),
              "X-Requested-With": "XMLHttpRequest",
              Accept: "application/json",
            },
            credentials: "same-origin",
          });
          const payload = await response.json();
          if (!response.ok || !payload?.ok) {
            throw new Error(payload?.message || `Auswahl konnte nicht zurückgesetzt werden (${response.status}).`);
          }
          if (payload.cardHtml || payload.miniCardHtml) {
            replaceCreatureCardFragments(resetChoiceButton, payload);
          } else {
            window.location.assign(String(payload.redirectUrl || window.location.href));
          }
        } catch (error) {
          resetChoiceButton.disabled = false;
          showResetToast(
            error instanceof Error
              ? error.message
              : "Auswahl konnte nicht zurückgesetzt werden.",
            "error",
          );
        }
      });
    }

    if (imageTrigger instanceof HTMLElement && imageInput instanceof HTMLInputElement) {
      imageTrigger.addEventListener("click", (event) => {
        if (!card.classList.contains("is-edit-unlocked")) {
          event.preventDefault();
          return;
        }
        if (event.target === imageInput) {
          return;
        }
        event.preventDefault();
        imageInput.click();
      });
      imageInput.addEventListener("change", async () => {
        if (!card.classList.contains("is-edit-unlocked")) {
          return;
        }
        const file = imageInput.files?.[0] || null;
        if (!file) {
          return;
        }
        try {
          const croppedData = await openCardImageCropper(file);
          if (!croppedData) {
            imageInput.value = "";
            return;
          }
          const croppedInput = card.querySelector('input[name="custom_creature_image_cropped_data"]');
          if (croppedInput instanceof HTMLInputElement) {
            croppedInput.value = croppedData;
          }
          imageInput.value = "";
          const art = card.querySelector(".card-art");
          if (!(art instanceof HTMLElement)) {
            return;
          }
          let image = art.querySelector("img");
          if (!(image instanceof HTMLImageElement)) {
            image = document.createElement("img");
            image.alt = card.querySelector(".card-title")?.textContent?.trim() || "";
            art.appendChild(image);
          }
          image.src = croppedData;
          art.classList.remove("card-art--empty");
        } catch (_error) {
          imageInput.value = "";
        }
      });
    }

    if (removeImageButton instanceof HTMLButtonElement) {
      removeImageButton.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (!card.classList.contains("is-edit-unlocked")) {
          return;
        }
        const floatingCard = card.closest(".card-hand__floating-card");
        const form = appearanceForm || floatingCard?.querySelector("[data-creature-training-form]");
        if (!(form instanceof HTMLFormElement)) {
          return;
        }
        const croppedInput = card.querySelector('input[name="custom_creature_image_cropped_data"]');
        if (croppedInput instanceof HTMLInputElement) {
          croppedInput.value = "";
        }
        let input = form.querySelector('input[name="remove_custom_creature_image"]');
        if (!(input instanceof HTMLInputElement)) {
          input = document.createElement("input");
          input.type = "hidden";
          input.name = "remove_custom_creature_image";
          form.appendChild(input);
        }
        input.value = "1";
        const art = card.querySelector(".card-art");
        const image = art?.querySelector("img");
        const defaultImageUrl = card.getAttribute("data-creature-card-default-image") || "";
        if (image instanceof HTMLImageElement && defaultImageUrl) {
          image.src = defaultImageUrl;
          art?.classList.remove("card-art--empty");
        } else {
          image?.remove();
          art?.classList.add("card-art--empty");
        }
      });
    }

    toggle.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const wasUnlocked = card.classList.contains("is-edit-unlocked");
      setCreatureCardUnlocked(card, !wasUnlocked);
      if (wasUnlocked) {
        const floatingCard = card.closest(".card-hand__floating-card");
        const form = appearanceForm || floatingCard?.querySelector("[data-creature-training-form]");
        if (form instanceof HTMLFormElement) {
          form.requestSubmit();
        }
      }
    });
  };

  const bindTrainingDrawer = (drawer) => {
    if (!(drawer instanceof HTMLElement) || drawer.dataset.creatureTrainingBound === "1") {
      return;
    }
    drawer.dataset.creatureTrainingBound = "1";
    const toggle = drawer.querySelector("[data-creature-training-toggle]");
    const panel = drawer.querySelector("[data-creature-training-form]");
    const normalizeFilterText = (value) => String(value || "")
      .toLocaleLowerCase("de-DE")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
    const applyTrainingFilter = (input) => {
      if (!(input instanceof HTMLInputElement) || !(panel instanceof HTMLElement)) {
        return;
      }
      const targetKey = input.getAttribute("data-filter-target") || "";
      const list = panel.querySelector(`[data-creature-training-filter-list="${CSS.escape(targetKey)}"]`);
      if (!(list instanceof HTMLElement)) {
        return;
      }
      const query = normalizeFilterText(input.value.trim());
      list.querySelectorAll("[data-filter-text]").forEach((item) => {
        if (!(item instanceof HTMLElement)) {
          return;
        }
        const haystack = normalizeFilterText(item.getAttribute("data-filter-text") || item.textContent);
        item.hidden = query.length > 0 && !haystack.includes(query);
      });
    };
    const formatAttributeModifier = (value) => {
      const parsed = Number.parseInt(String(value ?? "").trim(), 10);
      if (Number.isNaN(parsed)) {
        return "-";
      }
      const modifier = parsed - 5;
      return modifier >= 0 ? `+${modifier}` : String(modifier);
    };
    const refreshAttributeModifier = (input) => {
      if (!(input instanceof HTMLInputElement)) {
        return;
      }
      const row = input.closest(".creature-training-attributes__row");
      const modifierCell = row?.querySelector("[data-creature-attribute-mod]");
      if (modifierCell instanceof HTMLElement) {
        modifierCell.textContent = formatAttributeModifier(input.value);
      }
    };
    const refreshCoreOverrideInput = (toggleInput) => {
      if (!(toggleInput instanceof HTMLInputElement)) {
        return;
      }
      const row = toggleInput.closest("label");
      const valueInput = row?.querySelector("[data-creature-core-value]");
      if (
        !(valueInput instanceof HTMLInputElement)
        && !(valueInput instanceof HTMLTextAreaElement)
      ) {
        return;
      }
      const overrideEnabled = toggleInput.checked;
      valueInput.disabled = !overrideEnabled;
      if (!overrideEnabled) {
        valueInput.value = valueInput.dataset.calculatedValue || "";
      }
    };
    const readInteger = (value, fallback = 0) => {
      const parsed = Number.parseInt(String(value ?? "").trim(), 10);
      return Number.isNaN(parsed) ? fallback : parsed;
    };
    const formatSignedModifier = (value) => {
      const parsed = readInteger(value, 0);
      return parsed > 0 ? `+${parsed}` : String(parsed);
    };
    const skillFormulaText = ({ baseValue, deviation, attributeCode, attributeModifier, gkModifier, skillModifier, woundPenalty }) => {
      const parts = [String(baseValue)];
      if (deviation) {
        parts.push(`${formatSignedModifier(deviation)} Abw.`);
      }
      if (attributeModifier) {
        parts.push(`${formatSignedModifier(attributeModifier)} ${attributeCode}`);
      }
      if (gkModifier) {
        parts.push(`${formatSignedModifier(gkModifier)} GK`);
      }
      if (skillModifier) {
        parts.push(`${formatSignedModifier(skillModifier)} Mod.`);
      }
      if (woundPenalty) {
        parts.push(`${formatSignedModifier(woundPenalty)} Wunde`);
      }
      return parts.join(" ");
    };
    const skillFormulaTitle = ({ total, baseValue, deviation, attributeCode, attributeModifier, gkModifier, skillModifier, woundPenalty }) => {
      const parts = [`Basis ${baseValue}`];
      if (deviation) {
        parts.push(`Abweichung ${formatSignedModifier(deviation)}`);
      }
      if (attributeModifier) {
        parts.push(`${attributeCode} ${formatSignedModifier(attributeModifier)}`);
      }
      if (gkModifier) {
        parts.push(`GK ${formatSignedModifier(gkModifier)}`);
      }
      if (skillModifier) {
        parts.push(`Modifikatoren ${formatSignedModifier(skillModifier)}`);
      }
      if (woundPenalty) {
        parts.push(`Wundmalus ${formatSignedModifier(woundPenalty)}`);
      }
      return `${parts.join(" + ")} ergibt ${total}`;
    };
    const currentSizeModifier = () => {
      const select = panel.querySelector("[data-creature-size-class]");
      if (!(select instanceof HTMLSelectElement)) {
        return 0;
      }
      return readInteger(select.selectedOptions?.[0]?.dataset.sizeModifier, 0);
    };
    const currentAttributeModifier = (attributeCode, fallback) => {
      const input = panel.querySelector(`[name="attribute_${CSS.escape(String(attributeCode || ""))}"]`);
      if (input instanceof HTMLInputElement) {
        return readInteger(input.value, 5) - 5;
      }
      return readInteger(fallback, 0);
    };
    const refreshSkillEffectiveValues = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const sizeModifier = currentSizeModifier();
      panel.querySelectorAll("[data-creature-training-skill-row]").forEach((row) => {
        if (!(row instanceof HTMLElement)) {
          return;
        }
        const output = row.querySelector("[data-creature-skill-effective]");
        const formula = row.querySelector("[data-creature-skill-formula]");
        const input = row.querySelector("[data-creature-skill-base-value]");
        if (!(output instanceof HTMLElement) || !(input instanceof HTMLInputElement)) {
          return;
        }
        const baseValue = readInteger(input.value, 0);
        const attributeModifier = currentAttributeModifier(row.dataset.creatureSkillAttribute, row.dataset.creatureSkillAttributeMod);
        const deviation = readInteger(row.dataset.creatureSkillDeviation, 0);
        const gkMultiplier = readInteger(row.dataset.creatureSkillGkMultiplier, 0);
        const skillModifier = readInteger(row.dataset.creatureSkillModifier, 0);
        const woundPenalty = readInteger(row.dataset.creatureSkillWoundPenalty, 0);
        const gkModifier = sizeModifier * gkMultiplier;
        const total = baseValue + deviation + attributeModifier + gkModifier + skillModifier + woundPenalty;
        output.textContent = String(total);
        const formulaPayload = {
          total,
          baseValue,
          deviation,
          attributeCode: row.dataset.creatureSkillAttribute || "Eig.",
          attributeModifier,
          gkModifier,
          skillModifier,
          woundPenalty,
        };
      if (formula instanceof HTMLElement) {
        formula.textContent = skillFormulaText(formulaPayload);
      }
        const effective = row.querySelector(".creature-training-skill__effective");
        if (effective instanceof HTMLElement) {
          effective.title = skillFormulaTitle(formulaPayload);
        }
      });
    };
    const refreshSizeModifier = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const select = panel.querySelector("[data-creature-size-class]");
      const target = panel.querySelector("[data-creature-size-modifier]");
      if (!(select instanceof HTMLSelectElement) || !(target instanceof HTMLElement)) {
        return;
      }
      const option = select.selectedOptions?.[0];
      target.textContent = formatSignedModifier(option?.dataset.sizeModifier || "0");
      refreshSkillEffectiveValues();
    };
    const refreshCommandPrerequisites = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      let selectedCommandIds = new Set(
        Array.from(panel.querySelectorAll("[data-creature-command-input]:checked"))
          .filter((input) => input instanceof HTMLInputElement)
          .map((input) => String(input.value)),
      );
      const commandChoices = Array.from(panel.querySelectorAll("[data-creature-command-choice]"))
        .filter((choice) => choice instanceof HTMLElement);
      let changed = true;
      while (changed) {
        changed = false;
        commandChoices.forEach((choice) => {
          const input = choice.querySelector("[data-creature-command-input]");
          if (!(input instanceof HTMLInputElement) || !input.checked) {
            return;
          }
          let groups = [];
          try {
            groups = JSON.parse(choice.getAttribute("data-prerequisite-groups") || "[]");
          } catch (_error) {
            groups = [];
          }
          const hasUnmetPrerequisites = groups.some((group) => (
            Array.isArray(group)
            && group.length > 0
            && !group.some((commandId) => selectedCommandIds.has(String(commandId)))
          ));
          if (hasUnmetPrerequisites) {
            input.checked = false;
            selectedCommandIds.delete(String(input.value));
            changed = true;
          }
        });
      }
      commandChoices.forEach((choice) => {
        const input = choice.querySelector("[data-creature-command-input]");
        let groups = [];
        try {
          groups = JSON.parse(choice.getAttribute("data-prerequisite-groups") || "[]");
        } catch (_error) {
          groups = [];
        }
        const hasUnmetPrerequisites = groups.some((group) => (
          Array.isArray(group)
          && group.length > 0
          && !group.some((commandId) => selectedCommandIds.has(String(commandId)))
        ));
        if (input instanceof HTMLInputElement) {
          input.disabled = hasUnmetPrerequisites;
        }
        choice.classList.toggle("creature-training-choice--unmet", hasUnmetPrerequisites);
      });
    };
    const refreshFlySpeedInputs = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const checkbox = panel.querySelector("[data-creature-can-fly]");
      const movement = panel.querySelector("[data-creature-training-movement]");
      const canFly = checkbox instanceof HTMLInputElement && checkbox.checked;
      if (movement instanceof HTMLElement) {
        movement.classList.toggle("is-flight-disabled", !canFly);
      }
      panel.querySelectorAll("[data-creature-fly-speed]").forEach((input) => {
        if (input instanceof HTMLInputElement) {
          input.disabled = !canFly;
        }
      });
    };
    const refreshSwimSpeedInputs = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const checkbox = panel.querySelector("[data-creature-can-swim]");
      const movement = panel.querySelector("[data-creature-training-movement]");
      const canSwim = checkbox instanceof HTMLInputElement && checkbox.checked;
      if (movement instanceof HTMLElement) {
        movement.classList.toggle("is-swim-disabled", !canSwim);
      }
      panel.querySelectorAll("[data-creature-swim-speed]").forEach((input) => {
        if (input instanceof HTMLInputElement) {
          input.disabled = !canSwim;
        }
      });
    };
    const refreshManaInputs = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const checkbox = panel.querySelector("[data-creature-can-mana]");
      const movement = panel.querySelector("[data-creature-training-movement]");
      const canMana = checkbox instanceof HTMLInputElement && checkbox.checked;
      if (movement instanceof HTMLElement) {
        movement.classList.toggle("is-mana-disabled", !canMana);
      }
      panel.querySelectorAll("[data-creature-mana-field]").forEach((input) => {
        if (input instanceof HTMLInputElement) {
          input.disabled = !canMana;
        }
      });
    };
    const resetDrawerShift = () => {
      const floating = drawer.closest(".card-hand__floating");
      if (floating instanceof HTMLElement) {
        floating.style.removeProperty("--creature-training-shift");
      }
    };
    const fitDrawerInViewport = () => {
      const floating = drawer.closest(".card-hand__floating");
      if (!(floating instanceof HTMLElement) || !drawer.classList.contains("is-open")) {
        return;
      }
      floating.style.setProperty("--creature-training-shift", "0px");
      const drawerRect = drawer.getBoundingClientRect();
      const viewportPadding = 12;
      const overflowRight = drawerRect.right - (window.innerWidth - viewportPadding);
      const overflowLeft = viewportPadding - drawerRect.left;
      let shift = 0;
      if (overflowRight > 0) {
        shift -= overflowRight;
      }
      if (drawerRect.left + shift < viewportPadding) {
        shift += viewportPadding - (drawerRect.left + shift);
      }
      floating.style.setProperty("--creature-training-shift", `${Math.round(shift)}px`);
    };
    const registerRemovedSkill = (skillId) => {
      if (!(panel instanceof HTMLElement) || !skillId) {
        return;
      }
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "remove_skill_ids";
      input.value = String(skillId);
      panel.appendChild(input);
    };
    const registerRemovedLanguage = (languageId) => {
      if (!(panel instanceof HTMLElement) || !languageId) {
        return;
      }
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "remove_language_ids";
      input.value = String(languageId);
      panel.appendChild(input);
    };
    const registerRemovedAttack = (attackId) => {
      if (!(panel instanceof HTMLElement) || !attackId) {
        return;
      }
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "remove_attack_ids";
      input.value = String(attackId);
      panel.appendChild(input);
    };
    const registerRestoredAttack = (attackId) => {
      if (!(panel instanceof HTMLElement) || !attackId) {
        return;
      }
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "restore_attack_ids";
      input.value = String(attackId);
      panel.appendChild(input);
    };
    let nextLanguageKey = Math.max(
      0,
      ...Array.from(panel?.querySelectorAll("[data-creature-training-language-key]") || [])
        .map((field) => readInteger(field.getAttribute("value"), 0)),
    ) + 1;
    let nextAttackKey = Math.max(
      0,
      ...Array.from(panel?.querySelectorAll("[data-creature-training-attack-key]") || [])
        .map((field) => readInteger(field.getAttribute("value"), 0)),
    ) + 1;
    const syncNewSkillSpecification = (select) => {
      if (!(select instanceof HTMLSelectElement)) {
        return;
      }
      const row = select.closest("[data-creature-training-new-skill-row]");
      const input = row?.querySelector('[name="new_skill_specification"]');
      if (!(row instanceof HTMLElement) || !(input instanceof HTMLInputElement)) {
        return;
      }
      const requiresSpecification = select.selectedOptions[0]?.dataset.requiresSpecification === "true";
      input.hidden = !requiresSpecification;
      row.classList.toggle("creature-training-skill--specified", requiresSpecification);
      if (!requiresSpecification) {
        input.value = "";
      }
    };
    const addSkillRow = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const list = panel.querySelector(".creature-training-skill-list");
      const template = panel.querySelector("[data-creature-training-new-skill-row]");
      const addButton = panel.querySelector("[data-creature-training-add-skill]");
      if (!(list instanceof HTMLElement) || !(template instanceof HTMLElement)) {
        return;
      }
      const clone = template.cloneNode(true);
      if (!(clone instanceof HTMLElement)) {
        return;
      }
      clone.querySelectorAll("select, input").forEach((field) => {
        if (field instanceof HTMLSelectElement) {
          field.selectedIndex = 0;
        } else if (field instanceof HTMLInputElement) {
          field.value = field.type === "number" ? "0" : "";
        }
      });
      syncNewSkillSpecification(clone.querySelector('select[name="new_skill_id"]'));
      list.insertBefore(clone, addButton instanceof HTMLElement ? addButton : null);
    };
    const addLanguageRow = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const list = panel.querySelector(".creature-training-language-list");
      const template = panel.querySelector("[data-creature-training-new-language-row]");
      const addButton = panel.querySelector("[data-creature-training-add-language]");
      if (!(list instanceof HTMLElement) || !(template instanceof HTMLElement)) {
        return;
      }
      const clone = template.cloneNode(true);
      if (!(clone instanceof HTMLElement)) {
        return;
      }
      const key = String(nextLanguageKey);
      nextLanguageKey += 1;
      const select = clone.querySelector('select[name="new_language_id"]');
      if (select instanceof HTMLSelectElement) {
        select.selectedIndex = 0;
      }
      const keyInput = clone.querySelector("[data-creature-training-language-key]");
      if (keyInput instanceof HTMLInputElement) {
        keyInput.value = key;
      }
      const writeInput = clone.querySelector("[data-creature-training-language-write-key]");
      if (writeInput instanceof HTMLInputElement) {
        writeInput.checked = false;
        writeInput.value = key;
      }
      list.insertBefore(clone, addButton instanceof HTMLElement ? addButton : null);
    };
    const addAttackRow = () => {
      if (!(panel instanceof HTMLElement)) {
        return;
      }
      const list = panel.querySelector(".creature-training-attack-list");
      const template = panel.querySelector("[data-creature-training-new-attack-row]");
      const addButton = panel.querySelector("[data-creature-training-add-attack]");
      if (!(list instanceof HTMLElement) || !(template instanceof HTMLElement)) {
        return;
      }
      const clone = template.cloneNode(true);
      if (!(clone instanceof HTMLElement)) {
        return;
      }
      const key = String(nextAttackKey);
      nextAttackKey += 1;
      clone.querySelectorAll("select, input").forEach((field) => {
        if (field instanceof HTMLSelectElement) {
          field.selectedIndex = 0;
        } else if (field instanceof HTMLInputElement) {
          if (field.type === "checkbox") {
            field.checked = false;
          } else {
            field.value = field.type === "number" ? "0" : "";
          }
        }
      });
      const keyInput = clone.querySelector("[data-creature-training-attack-key]");
      if (keyInput instanceof HTMLInputElement) {
        keyInput.value = key;
      }
      const showNotesInput = clone.querySelector("[data-creature-training-attack-show-key]");
      if (showNotesInput instanceof HTMLInputElement) {
        showNotesInput.value = key;
      }
      const appendNotesInput = clone.querySelector("[data-creature-training-attack-append-key]");
      if (appendNotesInput instanceof HTMLInputElement) {
        appendNotesInput.value = key;
      }
      list.insertBefore(clone, addButton instanceof HTMLElement ? addButton : null);
    };
    drawer.addEventListener("pointerdown", (event) => {
      event.stopPropagation();
    }, true);
    drawer.querySelectorAll("[data-creature-training-section-toggle]").forEach((sectionToggle) => {
      if (!(sectionToggle instanceof HTMLButtonElement)) {
        return;
      }
      sectionToggle.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const section = sectionToggle.closest("[data-creature-training-section]");
        const body = section?.querySelector("[data-creature-training-section-body]");
        if (!(section instanceof HTMLElement) || !(body instanceof HTMLElement)) {
          return;
        }
        const isCollapsed = !section.classList.contains("is-collapsed");
        section.classList.toggle("is-collapsed", isCollapsed);
        body.hidden = isCollapsed;
        sectionToggle.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
      });
    });
    if (toggle instanceof HTMLButtonElement && panel instanceof HTMLElement) {
      toggle.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const floatingCard = drawer.closest(".card-hand__floating-card");
        const card = floatingCard?.querySelector(".creature-card");
        if (!(card instanceof HTMLElement) || !card.classList.contains("is-edit-unlocked")) {
          return;
        }
        const isOpen = !drawer.classList.contains("is-open");
        if (isOpen) {
          panel.hidden = false;
          window.requestAnimationFrame(() => {
            drawer.classList.add("is-open");
            fitDrawerInViewport();
          });
        } else {
          drawer.classList.remove("is-open");
          resetDrawerShift();
          window.setTimeout(() => {
            if (!drawer.classList.contains("is-open")) {
              panel.hidden = true;
            }
          }, 190);
        }
        toggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
      });
      window.addEventListener("resize", fitDrawerInViewport);
    }
    if (panel instanceof HTMLFormElement) {
      panel.querySelectorAll("[data-creature-training-filter]").forEach((filterInput) => {
        if (!(filterInput instanceof HTMLInputElement)) {
          return;
        }
        filterInput.addEventListener("input", () => applyTrainingFilter(filterInput));
        applyTrainingFilter(filterInput);
      });
      panel.querySelectorAll("[data-creature-attribute-value]").forEach((attributeInput) => {
        if (!(attributeInput instanceof HTMLInputElement)) {
          return;
        }
        attributeInput.addEventListener("input", () => {
          refreshAttributeModifier(attributeInput);
          refreshSkillEffectiveValues();
        });
        refreshAttributeModifier(attributeInput);
      });
      panel.querySelectorAll("[data-creature-skill-base-value]").forEach((skillInput) => {
        if (!(skillInput instanceof HTMLInputElement)) {
          return;
        }
        skillInput.addEventListener("input", refreshSkillEffectiveValues);
      });
      refreshSkillEffectiveValues();
      panel.addEventListener("change", (event) => {
        const target = event.target instanceof Element ? event.target : null;
        if (target?.matches("[data-creature-core-override-toggle]")) {
          refreshCoreOverrideInput(target);
        }
        if (target?.matches("[data-creature-command-input]")) {
          refreshCommandPrerequisites();
        }
        if (target?.matches("[data-creature-can-fly]")) {
          refreshFlySpeedInputs();
        }
        if (target?.matches("[data-creature-can-swim]")) {
          refreshSwimSpeedInputs();
        }
        if (target?.matches("[data-creature-can-mana]")) {
          refreshManaInputs();
        }
        if (target?.matches("[data-creature-size-class]")) {
          refreshSizeModifier();
        }
        if (target?.matches('select[name="new_skill_id"]')) {
          syncNewSkillSpecification(target);
        }
      });
      panel.addEventListener("click", (event) => {
        const target = event.target instanceof Element ? event.target : null;
        const addButton = target?.closest("[data-creature-training-add-skill]");
        if (addButton instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          addSkillRow();
          return;
        }
        const addLanguageButton = target?.closest("[data-creature-training-add-language]");
        if (addLanguageButton instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          addLanguageRow();
          return;
        }
        const addAttackButton = target?.closest("[data-creature-training-add-attack]");
        if (addAttackButton instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          addAttackRow();
          return;
        }
        const removeExisting = target?.closest("[data-creature-training-remove-skill]");
        if (removeExisting instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          registerRemovedSkill(removeExisting.getAttribute("data-skill-id") || "");
          removeExisting.closest("[data-creature-training-skill-row]")?.remove();
          return;
        }
        const removeExistingLanguage = target?.closest("[data-creature-training-remove-language]");
        if (removeExistingLanguage instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          registerRemovedLanguage(removeExistingLanguage.getAttribute("data-language-id") || "");
          removeExistingLanguage.closest("[data-creature-training-language-row]")?.remove();
          return;
        }
        const removeExistingAttack = target?.closest("[data-creature-training-remove-attack]");
        if (removeExistingAttack instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          registerRemovedAttack(removeExistingAttack.getAttribute("data-attack-id") || "");
          removeExistingAttack.closest("[data-creature-training-attack-row]")?.remove();
          return;
        }
        const restoreAttack = target?.closest("[data-creature-training-restore-attack]");
        if (restoreAttack instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          const attackId = restoreAttack.getAttribute("data-attack-id") || "";
          panel.querySelectorAll('input[name="remove_attack_ids"]').forEach((input) => {
            if (input instanceof HTMLInputElement && input.value === attackId) {
              input.remove();
            }
          });
          registerRestoredAttack(attackId);
          restoreAttack.closest("[data-creature-training-attack-row]")?.remove();
          return;
        }
        const removeNew = target?.closest("[data-creature-training-remove-new-skill]");
        if (removeNew instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          const row = removeNew.closest("[data-creature-training-new-skill-row]");
          const rows = panel.querySelectorAll("[data-creature-training-new-skill-row]");
          if (row instanceof HTMLElement && rows.length > 1) {
            row.remove();
          } else if (row instanceof HTMLElement) {
            row.querySelectorAll("select, input").forEach((field) => {
              if (field instanceof HTMLSelectElement) {
                field.selectedIndex = 0;
              } else if (field instanceof HTMLInputElement) {
                field.value = field.type === "number" ? "0" : "";
              }
            });
            syncNewSkillSpecification(row.querySelector('select[name="new_skill_id"]'));
          }
          return;
        }
        const removeNewLanguage = target?.closest("[data-creature-training-remove-new-language]");
        if (removeNewLanguage instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          const row = removeNewLanguage.closest("[data-creature-training-new-language-row]");
          const rows = panel.querySelectorAll("[data-creature-training-new-language-row]");
          if (row instanceof HTMLElement && rows.length > 1) {
            row.remove();
          } else if (row instanceof HTMLElement) {
            const select = row.querySelector('select[name="new_language_id"]');
            const writeInput = row.querySelector("[data-creature-training-language-write-key]");
            if (select instanceof HTMLSelectElement) {
              select.selectedIndex = 0;
            }
            if (writeInput instanceof HTMLInputElement) {
              writeInput.checked = false;
            }
          }
        }
        const removeNewAttack = target?.closest("[data-creature-training-remove-new-attack]");
        if (removeNewAttack instanceof HTMLButtonElement) {
          event.preventDefault();
          event.stopPropagation();
          const row = removeNewAttack.closest("[data-creature-training-new-attack-row]");
          const rows = panel.querySelectorAll("[data-creature-training-new-attack-row]");
          if (row instanceof HTMLElement && rows.length > 1) {
            row.remove();
          } else if (row instanceof HTMLElement) {
            row.querySelectorAll("select, input").forEach((field) => {
              if (field instanceof HTMLSelectElement) {
                field.selectedIndex = 0;
              } else if (field instanceof HTMLInputElement) {
                if (field.type === "checkbox") {
                  field.checked = false;
                } else {
                  field.value = field.type === "number" ? "0" : "";
                }
              }
            });
            const keyInput = row.querySelector("[data-creature-training-attack-key]");
            if (keyInput instanceof HTMLInputElement) {
              keyInput.value = "0";
            }
            const showNotesInput = row.querySelector("[data-creature-training-attack-show-key]");
            if (showNotesInput instanceof HTMLInputElement) {
              showNotesInput.value = "0";
            }
            const appendNotesInput = row.querySelector("[data-creature-training-attack-append-key]");
            if (appendNotesInput instanceof HTMLInputElement) {
              appendNotesInput.value = "0";
            }
          }
        }
      });
      panel.querySelectorAll("[data-creature-core-override-toggle]").forEach((toggleInput) => {
        if (toggleInput instanceof HTMLInputElement) {
          refreshCoreOverrideInput(toggleInput);
        }
      });
      refreshCommandPrerequisites();
      refreshSwimSpeedInputs();
      refreshFlySpeedInputs();
      refreshManaInputs();
      refreshSizeModifier();
      panel.addEventListener("pointerdown", (event) => {
        event.stopPropagation();
      }, true);
      panel.addEventListener("submit", async (event) => {
        event.preventDefault();
        const saveButton = panel.querySelector("[data-creature-training-save]");
        if (saveButton instanceof HTMLButtonElement && saveButton.disabled) {
          return;
        }
        if (saveButton instanceof HTMLButtonElement) {
          saveButton.disabled = true;
          saveButton.textContent = "Speichert…";
          saveButton.removeAttribute("title");
        }
        try {
          const formData = new FormData(panel);
          const floatingCard = drawer.closest(".card-hand__floating-card");
          floatingCard?.querySelectorAll("[data-creature-card-field]").forEach((field) => {
            if (
              !(field instanceof HTMLInputElement)
              && !(field instanceof HTMLTextAreaElement)
              && !(field instanceof HTMLSelectElement)
            ) {
              return;
            }
            if (field instanceof HTMLInputElement && field.type === "file") {
              if (field.files && field.files.length > 0) {
                formData.append(field.name, field.files[0]);
              }
              return;
            }
            formData.append(field.name, field.value);
          });
          const response = await fetch(panel.action, {
            method: "POST",
            body: formData,
            headers: {
              "X-CSRFToken": getCsrfToken(),
              "X-Requested-With": "XMLHttpRequest",
              Accept: "application/json",
            },
            credentials: "same-origin",
          });
          if (!response.ok) {
            throw new Error(`Ausbildung konnte nicht gespeichert werden (${response.status}).`);
          }
          const payload = await response.json();
          if (!payload?.ok) {
            throw new Error(payload?.message || "Ausbildung konnte nicht gespeichert werden.");
          }
          replaceCreatureCardFragments(drawer, payload);
        } catch (error) {
          if (saveButton instanceof HTMLButtonElement) {
            saveButton.textContent = "Fehler";
            saveButton.title = error instanceof Error ? error.message : "Ausbildung konnte nicht gespeichert werden.";
          }
        } finally {
          if (saveButton instanceof HTMLButtonElement && saveButton.isConnected) {
            saveButton.disabled = false;
            if (saveButton.textContent !== "Fehler") {
              saveButton.textContent = "Speichern";
            }
          }
        }
      });
    }
  };

  const woundMotionEnabled = () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const fadeWoundText = (element) => {
    if (!(element instanceof HTMLElement) || !woundMotionEnabled()) {
      return;
    }
    element.getAnimations().filter((animation) => animation.id === "creature-wound-text")
      .forEach((animation) => animation.cancel());
    element.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: 400, easing: "ease-out", id: "creature-wound-text",
    });
  };

  const captureWoundTransition = (card) => {
    const properties = ["filter", "opacity", "color", "border-color", "box-shadow"];
    const active = woundMotionEnabled() && card.getAnimations({ subtree: true }).some(
      (animation) => properties.includes(animation.transitionProperty)
        || animation.transitionProperty?.startsWith("--creature-panel-")
        || animation.id === "creature-wound-text",
    );
    if (!active) {
      return () => {};
    }
    const snapshots = [
      ["", ["--creature-panel-light", "--creature-panel-tone"]],
      [".card-art img", ["filter"]],
      [".creature-card__death-mark", ["opacity"]],
      [".creature-card__wound-caption", ["color"]],
      ["[data-creature-wound-caption-label]", ["opacity"]],
      [".creature-card__epitaph", ["opacity"]],
      ...[".card-typebar", ".creature-card__rules", ".creature-card__damage-cluster", ".creature-card__damage-badge"]
        .map((selector) => [selector, ["color", "border-color", "box-shadow"]]),
    ].flatMap(([selector, keys]) => {
      const element = selector ? card.querySelector(selector) : card;
      if (!(element instanceof HTMLElement)) {
        return [];
      }
      const style = getComputedStyle(element);
      return [[selector, Object.fromEntries(keys.map((key) => [key, style.getPropertyValue(key)]))]];
    });
    return (nextCard) => snapshots.forEach(([selector, frame]) => {
      const element = selector ? nextCard.querySelector(selector) : nextCard;
      element?.animate([frame, {}], { duration: 600, easing: "ease-out", id: "creature-wound-text" });
    });
  };

  const replaceCreatureCardFragments = (drawer, payload) => {
    const floating = drawer.closest("[data-card-hand-floating]");
    const hand = floating?.closest("[data-card-hand]")
      || document.querySelector("[data-card-hand]");
    const nextCardKey = String(payload.cardKey || floating?.getAttribute("data-card-key") || "");
    const cardKey = String(payload.replaceCardKey || nextCardKey || "");
    const sourceCharacterItemId = String(payload.sourceCharacterItemId || "");
    if (sourceCharacterItemId) {
      document
        .querySelectorAll(`[data-inventory-row][data-character-item-id="${CSS.escape(sourceCharacterItemId)}"]`)
        .forEach((inventoryRow) => {
          const nameElement = inventoryRow.querySelector(".inv_name");
          if (!(nameElement instanceof HTMLElement)) {
            return;
          }
          const nameNode = Array.from(nameElement.childNodes)
            .find((node) => node.nodeType === Node.TEXT_NODE);
          if (nameNode && payload.inventoryItemName) {
            nameNode.nodeValue = String(payload.inventoryItemName);
          } else if (payload.inventoryItemName) {
            nameElement.prepend(document.createTextNode(String(payload.inventoryItemName)));
          }
          const qualityColor = String(payload.inventoryItemQualityColor || "");
          inventoryRow.classList.toggle("quality_tinted_row", Boolean(qualityColor));
          if (qualityColor) {
            inventoryRow.style.setProperty("--row-quality-color", qualityColor);
            inventoryRow.dataset.tooltipAccent = qualityColor;
          } else {
            inventoryRow.style.removeProperty("--row-quality-color");
            delete inventoryRow.dataset.tooltipAccent;
          }
        });
    }
    if (hand instanceof HTMLElement && cardKey && payload.miniCardHtml) {
      const mini = hand.querySelector(`[data-card-hand-open-card][data-card-key="${CSS.escape(cardKey)}"]`);
      if (mini instanceof HTMLElement) {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = payload.miniCardHtml;
        const nextMiniCard = wrapper.querySelector(".creature-card");
        const currentMiniCard = mini.querySelector(".creature-card");
        if (nextMiniCard instanceof HTMLElement && currentMiniCard instanceof HTMLElement) {
          currentMiniCard.replaceWith(nextMiniCard);
          fitCreatureRuleText(nextMiniCard);
        }
        if (payload.cardTitle) {
          mini.title = String(payload.cardTitle);
        }
        if (nextCardKey) {
          mini.setAttribute("data-card-key", nextCardKey);
        }
      }
    }
    const containers = [floating].filter(Boolean);
    containers.forEach((container) => {
      if (!(container instanceof HTMLElement)) {
        return;
      }
      const previousCard = container.querySelector(".creature-card");
      const wasUnlocked = previousCard instanceof HTMLElement && previousCard.classList.contains("is-edit-unlocked");
      if (nextCardKey) {
        container.setAttribute("data-card-key", nextCardKey);
      }
      if (payload.cardHtml) {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = payload.cardHtml;
        const nextCard = wrapper.querySelector(".creature-card");
        const currentCard = container.querySelector(".creature-card");
        if (nextCard instanceof HTMLElement && currentCard instanceof HTMLElement) {
          const continueTransition = captureWoundTransition(currentCard);
          currentCard.replaceWith(nextCard);
          continueTransition(nextCard);
          if (wasUnlocked) {
            setCreatureCardUnlocked(nextCard, true);
          }
          bindCreatureCardEditor(nextCard);
          fitCreatureRuleText(nextCard);
        }
      }
      if (Object.prototype.hasOwnProperty.call(payload, "drawerHtml")) {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = String(payload.drawerHtml || "");
        const nextDrawer = wrapper.querySelector("[data-creature-training-drawer]");
        const currentDrawer = container.querySelector("[data-creature-training-drawer]");
        const drawerHost = container.querySelector(".card-hand__floating-card") || container;
        if (!(nextDrawer instanceof HTMLElement)) {
          currentDrawer?.remove();
          return;
        }
        const wasOpen = currentDrawer instanceof HTMLElement
          && currentDrawer.classList.contains("is-open");
        if (currentDrawer instanceof HTMLElement) {
          currentDrawer.replaceWith(nextDrawer);
        } else {
          drawerHost.append(nextDrawer);
        }
        if (wasOpen) {
          nextDrawer.classList.add("is-open");
          const panel = nextDrawer.querySelector("[data-creature-training-form]");
          const toggle = nextDrawer.querySelector("[data-creature-training-toggle]");
          if (panel instanceof HTMLElement) {
            panel.hidden = false;
          }
          if (toggle instanceof HTMLButtonElement) {
            toggle.setAttribute("aria-expanded", "true");
          }
        }
        bindTrainingDrawer(nextDrawer);
        const nextCard = container.querySelector(".creature-card");
        if (nextCard instanceof HTMLElement && (wasOpen || wasUnlocked)) {
          setCreatureCardUnlocked(nextCard, true);
        }
        bindCreatureCardEditor(nextCard);
        fitCreatureRuleText(nextCard);
      }
      initGodCards(container);
    });
  };

  document.querySelectorAll("[data-creature-card-editor]").forEach(bindCreatureCardEditor);
  document.querySelectorAll("[data-creature-training-drawer]").forEach(bindTrainingDrawer);
  document.querySelectorAll(".creature-card").forEach(fitCreatureRuleText);

  if (document.documentElement.dataset.creatureCardsBound === "1") {
    return;
  }
  document.documentElement.dataset.creatureCardsBound = "1";

  const npcId = document.getElementById("charsheetApp")?.dataset.npcSheetId;
  const npcChangeKey = "charsheet.npcChanged";
  if (npcId) {
    let timer;
    const notifyLinkedCards = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        try {
          window.localStorage.setItem(npcChangeKey, `${npcId}:${Date.now()}`);
        } catch {
          // A tab can still refresh when it regains focus.
        }
      }, 150);
    };
    for (const event of ["charsheet:action-saved", "charsheet:resources-saved",
      "charsheet:partials-applied", "charsheet:battle-calculator-data-updated"]) {
      document.addEventListener(event, notifyLinkedCards);
    }
    notifyLinkedCards();
  }

  const pendingCards = new WeakMap();
  const npcResourceTimers = new Map();
  const notifyNpcResourceChange = (id) => {
    window.clearTimeout(npcResourceTimers.get(id));
    npcResourceTimers.set(id, window.setTimeout(() => {
      npcResourceTimers.delete(id);
      refreshLinkedCards(id);
      try {
        window.localStorage.setItem(npcChangeKey, `${id}:${Date.now()}:card`);
      } catch {
        // Local card updates still work without cross-window storage.
      }
    }, 150));
  };
  const refreshLinkedCards = (changedId) => {
    document.querySelectorAll("[data-linked-npc]").forEach(async (card) => {
      if (changedId && card.dataset.linkedNpc !== changedId) return;
      if (card.querySelector("[data-resource-pending]")) return;
      pendingCards.get(card)?.abort();
      const controller = new AbortController();
      pendingCards.set(card, controller);
      try {
        const response = await fetch(card.dataset.npcRefreshUrl, {
          signal: controller.signal, cache: "no-store",
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (!response.ok) return;
        const payload = await response.json();
        if (!payload.ok || controller.signal.aborted || !card.isConnected) return;
        const host = card.closest("[data-card-hand-floating]");
        const top = card.querySelector(".npc-sheet")?.scrollTop;
        const left = card.querySelector(".npc-sheet__weapon-scroll")?.scrollLeft;
        if (card.classList.contains("is-edit-unlocked")) {
          // Keep the unsaved portrait and editor controls intact.
          const next = document.createElement("template");
          next.innerHTML = payload.cardHtml;
          for (const selector of ["[data-creature-damage-cluster]", "[data-creature-kp-cluster]", ".npc-sheet"]) {
            const replacement = next.content.querySelector(selector);
            if (replacement) card.querySelector(selector)?.replaceWith(replacement);
          }
          syncNpcSchoolPins(card);
          syncNpcSpellPins(card);
          replaceCreatureCardFragments(card, { ...payload, cardHtml: "" });
        } else {
          replaceCreatureCardFragments(card, payload);
        }
        host?.querySelector(".npc-sheet")?.scrollTo(0, top || 0);
        host?.querySelector(".npc-sheet__weapon-scroll")?.scrollTo(left || 0, 0);
      } catch (error) {
        if (error.name !== "AbortError") console.warn("NPC-Karte konnte nicht aktualisiert werden.", error);
      } finally {
        if (pendingCards.get(card) === controller) pendingCards.delete(card);
      }
    });
  };
  window.addEventListener("focus", () => refreshLinkedCards());

  document.addEventListener("sheet:action-success", (event) => {
    const form = event.target instanceof HTMLElement
      ? event.target.closest(".creature-creation-card__form")
      : null;
    if (!(form instanceof HTMLFormElement)) {
      return;
    }
    replaceCreatureCardFragments(form, event.detail || {});
  });

  document.addEventListener("submit", async (event) => {
    const form = event.target instanceof HTMLFormElement
      ? event.target.closest("[data-creature-swarm-form]")
      : null;
    if (!(form instanceof HTMLFormElement)) {
      return;
    }
    event.preventDefault();
    const submitter = event.submitter instanceof HTMLElement ? event.submitter : null;
    const buttons = Array.from(form.querySelectorAll("button"));
    buttons.forEach((button) => { button.disabled = true; });
    try {
      const data = new FormData(form);
      if (submitter instanceof HTMLButtonElement && submitter.name) {
        data.set(submitter.name, submitter.value);
      }
      const response = await fetch(form.action, {
        method: "POST",
        body: data,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const payload = await response.json();
      if (!response.ok || !payload.ok) {
        throw new Error(payload.message || "Schwarmdarstellung konnte nicht gespeichert werden.");
      }
      replaceCreatureCardFragments(form, payload);
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "Schwarmdarstellung konnte nicht gespeichert werden.");
      buttons.forEach((button) => { button.disabled = false; });
    }
  });

  document.addEventListener("click", (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("[data-swarm-count-adjust]")
      : null;
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    const form = button.closest("[data-creature-swarm-form]");
    const input = form?.querySelector("[data-swarm-count-input]");
    if (!(form instanceof HTMLFormElement) || !(input instanceof HTMLInputElement)) {
      return;
    }
    const delta = Number.parseInt(button.dataset.swarmCountAdjust || "0", 10) || 0;
    const current = Number.parseInt(input.value || "1", 10) || 1;
    input.value = String(Math.max(1, current + delta));
    form.requestSubmit();
  });

  document.addEventListener("change", (event) => {
    const input = event.target instanceof HTMLInputElement
      && event.target.matches("[data-swarm-count-input]")
      ? event.target
      : null;
    const form = input?.closest("[data-creature-swarm-form]");
    if (input instanceof HTMLInputElement && form instanceof HTMLFormElement) {
      form.requestSubmit();
    }
  });

  let creatureRuleFitTimer = 0;
  window.addEventListener("resize", () => {
    window.clearTimeout(creatureRuleFitTimer);
    creatureRuleFitTimer = window.setTimeout(() => {
      document.querySelectorAll(".creature-card").forEach(fitCreatureRuleText);
    }, 120);
  });

  document.addEventListener("pointerdown", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target?.closest(".creature-card__damage-cluster")) {
      return;
    }
    event.stopPropagation();
  }, true);

  const damageRequestQueues = new WeakMap();

  const submitCreatureDamageForm = (form) => {
    if (!(form instanceof HTMLFormElement)) {
      return;
    }
    const cluster = form.closest("[data-creature-damage-cluster], [data-creature-kp-cluster]");
    if (!(cluster instanceof HTMLElement)) {
      form.submit();
      return;
    }

    const isKp = cluster.hasAttribute("data-creature-kp-cluster");
    const linkedCard = cluster.closest("[data-linked-npc]");
    if (linkedCard) {
      pendingCards.get(linkedCard)?.abort();
      cluster.dataset.resourcePending = "1";
    }
    let state = damageRequestQueues.get(cluster);
    if (!state) {
      state = { queue: Promise.resolve(), pending: [], confirmedDamage: readInt(isKp ? cluster.dataset.currentKp : cluster.dataset.creatureCurrentDamage, 0) };
      damageRequestQueues.set(cluster, state);
    }
    const body = new FormData(form);
    body.set("wound_penalty", cluster.closest(".creature-card")?.dataset.creatureWoundPenalty || "0");
    const action = String(body.get("action") || "");
    const requestUrl = form.getAttribute("action") || window.location.href;
    state.pending.push(action);
    applyPreviewDamageAction(cluster, action);

    const renderPendingDamage = () => {
      if (isKp) {
        renderPreviewKp(cluster, state.confirmedDamage);
      } else {
        renderPreviewDamage(cluster, state.confirmedDamage);
      }
      state.pending.forEach((pendingAction) => applyPreviewDamageAction(cluster, pendingAction));
    };
    const request = async () => {
      const response = await fetch(requestUrl, {
        method: "POST",
        body,
        headers: {
          "X-Requested-With": "XMLHttpRequest",
          Accept: "application/json",
        },
        credentials: "same-origin",
      });
      if (!response.ok) {
        throw new Error("creature damage update failed");
      }
      const payload = await response.json();
      if (payload.npcId) notifyNpcResourceChange(String(payload.npcId));
      state.confirmedDamage = readInt(isKp ? payload.current_kp : payload.current_damage, state.confirmedDamage);
      state.pending.shift();
      if (!state.pending.length && payload?.cardHtml) {
        replaceCreatureCardFragments(cluster, payload);
        return;
      }
      renderPendingDamage();
    };

    state.queue = state.queue
      .then(request)
      .catch(() => {
        state.pending.shift();
        renderPendingDamage();
      })
      .finally(() => {
        if (linkedCard && !state.pending.length) delete cluster.dataset.resourcePending;
      });
  };

  const readInt = (value, fallback = 0) => {
    const parsed = Number.parseInt(String(value ?? "").trim(), 10);
    return Number.isNaN(parsed) ? fallback : parsed;
  };

  const woundPenaltyForLabel = (label) => {
    if (label === "-2" || label === "-4" || label === "-6") {
      return readInt(label, 0);
    }
    return 0;
  };

  const formatPenalty = (penalty) => (
    penalty ? `${penalty > 0 ? `+${penalty}` : penalty}` : ""
  );

  const applyPreviewWoundPenalty = (card, nextPenalty) => {
    if (!(card instanceof HTMLElement)) {
      return;
    }
    const previousPenalty = readInt(card.dataset.creatureWoundPenalty, 0);
    const penaltyDelta = nextPenalty - previousPenalty;
    if (penaltyDelta) {
      card.querySelectorAll("[data-creature-wound-adjusted-value]").forEach((valueEl) => {
        if (!(valueEl instanceof HTMLElement)) {
          return;
        }
        const currentValue = readInt(valueEl.textContent, 0);
        valueEl.textContent = String(currentValue + penaltyDelta);
      });
    }
    card.dataset.creatureWoundPenalty = String(nextPenalty);
  };

  const woundZoneForDamage = (cluster, damage) => {
    const rows = Array.from(cluster.querySelectorAll("[data-creature-wound-row]"))
      .map((row) => ({
        label: String(row.getAttribute("data-label") || "-"),
        displayLabel: String(row.getAttribute("data-display-label") || ""),
        threshold: readInt(row.getAttribute("data-threshold"), 0),
      }))
      .sort((a, b) => a.threshold - b.threshold);
    let current = { label: "-", threshold: 0, penalty: 0 };
    for (const row of rows) {
      if (damage >= row.threshold) {
        current = {
          label: row.label,
          displayLabel: row.displayLabel,
          threshold: row.threshold,
          penalty: woundPenaltyForLabel(row.label),
        };
      } else {
        break;
      }
    }
    const lastRow = rows.at(-1);
    if (lastRow && damage > lastRow.threshold) {
      current = {
        label: "Tod",
        threshold: lastRow.threshold + 1,
        penalty: 0,
      };
    }
    return current;
  };

  const renderPreviewDamage = (cluster, nextDamage) => {
    const card = cluster.closest(".creature-card");
    const currentEl = cluster.querySelector("[data-creature-damage-current]");
    const maxEl = cluster.querySelector("[data-creature-damage-max]");
    const maxDamage = readInt(cluster.getAttribute("data-creature-wound-max") || maxEl?.textContent, 0);
    const damage = Math.max(0, nextDamage);
    cluster.dataset.creatureCurrentDamage = String(damage);
    if (currentEl instanceof HTMLElement) {
      currentEl.textContent = String(damage);
    }
    if (maxEl instanceof HTMLElement) {
      maxEl.textContent = String(maxDamage);
    }

    if (card?.dataset.linkedNpc) return;
    const zone = woundZoneForDamage(cluster, damage);
    const caption = card?.querySelector("[data-creature-wound-caption]");
    if (caption instanceof HTMLElement) {
      caption.dataset.woundGrade = zone.label;
      caption.hidden = ["-", "LP"].includes(zone.label);
      const captionLabel = caption.querySelector("[data-creature-wound-caption-label]");
      if (captionLabel instanceof HTMLElement) {
        const nextLabel = zone.label === "Tod" ? "Tot" : zone.displayLabel || zone.label;
        if (captionLabel.textContent !== nextLabel) {
          captionLabel.textContent = nextLabel;
          fadeWoundText(captionLabel);
        }
      }
    }
    if (card instanceof HTMLElement) {
      const previousState = card.dataset.creatureWoundState;
      applyPreviewWoundPenalty(card, zone.penalty);
      const canActWhileOutOfAction = card.dataset.creatureCanActWhileOutOfAction === "true";
      card.dataset.creatureWoundState = zone.label === "Tod"
        ? "dead"
        : zone.label === "Koma"
          ? "coma"
          : zone.label === "Ausser Gefecht" || zone.label === "Außer Gefecht"
            ? (canActWhileOutOfAction ? "active" : "incapacitated")
            : "active";
      if (previousState !== card.dataset.creatureWoundState) {
        fadeWoundText(card.querySelector(".creature-card__epitaph"));
        if (previousState === "dead") {
          card.querySelectorAll(".creature-card__oracle-line, .creature-card__core-grid")
            .forEach(fadeWoundText);
        }
      }
    }
    const status = card?.querySelector("[data-creature-wound-status]");
    if (!(status instanceof HTMLElement)) {
      return;
    }
    status.hidden = !zone.penalty;
    const penaltyText = formatPenalty(zone.penalty);
    status.setAttribute("aria-label", `Wundmalus ${penaltyText || "0"}`);
    status.setAttribute("data-tooltip", `Wundmalus ${penaltyText || "0"} (bereits eingerechnet)`);
    const labelEl = status.querySelector("[data-creature-wound-label]");
    const thresholdEl = status.querySelector("[data-creature-wound-threshold]");
    const penaltyEl = status.querySelector("[data-creature-wound-penalty]");
    if (labelEl instanceof HTMLElement) {
      labelEl.textContent = zone.label;
    }
    if (thresholdEl instanceof HTMLElement) {
      thresholdEl.textContent = String(zone.threshold);
    }
    if (penaltyEl instanceof HTMLElement) {
      penaltyEl.textContent = penaltyText;
    }
    fitCreatureRuleText(card);
  };

  const renderPreviewKp = (cluster, value) => {
    const current = Math.max(0, Math.min(readInt(cluster.dataset.maxKp), value));
    cluster.dataset.currentKp = String(current);
    const badge = cluster.querySelector("[data-creature-kp-current]");
    if (badge) badge.textContent = String(current);
  };

  const applyPreviewDamageAction = (cluster, action) => {
    if (cluster.hasAttribute("data-creature-kp-cluster")) {
      const current = readInt(cluster.dataset.currentKp);
      if (action === "kp_spend" || action === "kp_restore") {
        renderPreviewKp(cluster, current + (action === "kp_spend" ? -1 : 1));
      }
      return;
    }
    if (action !== "heal" && action !== "damage") {
      return;
    }
    const current = readInt(cluster.getAttribute("data-creature-current-damage"), 0);
    const nextDamage = action === "damage" ? current + 1 : current - 1;
    renderPreviewDamage(cluster, nextDamage);
  };

  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const button = target?.closest(".creature-card__damage-cluster button");
    if (button instanceof HTMLButtonElement && !button.disabled && button.form instanceof HTMLFormElement) {
      const form = button.form;
      event.preventDefault();
      event.stopPropagation();
      submitCreatureDamageForm(form);
      return;
    }

    const cluster = target?.closest(".creature-card__damage-cluster");
    if (!(cluster instanceof HTMLElement)) {
      return;
    }
    const rect = cluster.getBoundingClientRect();
    const edgeWidth = Math.min(24, Math.max(14, rect.width * 0.32));
    const forms = Array.from(cluster.querySelectorAll("form"));
    if (!forms.length) {
      const action = button instanceof HTMLButtonElement
        ? button.getAttribute("data-creature-damage-action")
        : event.clientX <= rect.left + edgeWidth
          ? "heal"
          : event.clientX >= rect.right - edgeWidth
            ? "damage"
            : "";
      if (!action) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      applyPreviewDamageAction(cluster, action);
      return;
    }

    const form = event.clientX <= rect.left + edgeWidth
      ? forms[0]
      : event.clientX >= rect.right - edgeWidth
        ? forms[forms.length - 1]
        : null;
    if (!(form instanceof HTMLFormElement)) {
      return;
    }
    const submitter = form.querySelector("button[type='submit']");
    if (submitter instanceof HTMLButtonElement && submitter.disabled) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    submitCreatureDamageForm(form);
  }, true);

  document.addEventListener("change", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target?.matches("input[name='is_kraftbestie'], select[name='creature_id']")) {
      return;
    }
    syncKraftbestieTemplateChoice(target.closest("form"));
  });

  const syncAllKraftbestieTemplateChoices = () => {
    document.querySelectorAll(".creature-creation-card__form").forEach((form) => {
      syncKraftbestieTemplateChoice(form);
    });
  };
  syncAllKraftbestieTemplateChoices();
  document.addEventListener("charsheet:partials-applied", syncAllKraftbestieTemplateChoices);
  document.addEventListener("charsheet:partials-applied", () => {
    syncNpcSchoolPins(document);
    syncNpcSpellPins(document);
  });
  window.addEventListener("storage", (event) => {
    if (event.key === npcChangeKey && event.newValue) {
      const [changedId, , source] = event.newValue.split(":");
      refreshLinkedCards(changedId);
      if (source === "card" && npcId === changedId) {
        document.dispatchEvent(new CustomEvent("charsheet:external-refresh-requested", {
          detail: { force: true, scope: "npc-resources" },
        }));
      }
    }
    if (event.key === null || event.key.startsWith("charsheet.schoolsPanel.")) {
      syncNpcSchoolPins(document);
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initCreatureCards, { once: true });
} else {
  initCreatureCards();
}
