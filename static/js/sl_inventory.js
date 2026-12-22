document.addEventListener("DOMContentLoaded", () => {
  let divisionGroupId = 0;
  const syncDivisionRounding = (row) => {
    const group = row.querySelector("[data-division-rounding]");
    if (!group) return;
    const operator = row.querySelector("[data-effect-operator]");
    group.hidden = operator?.disabled || operator?.value !== "divide";
    const radios = group.querySelectorAll("[data-division-mode]");
    const groupName = radios[0]?.name || `sl-division-${++divisionGroupId}`;
    radios.forEach((radio) => {
      radio.name = groupName;
      radio.disabled = group.hidden;
    });
  };

  const effectOperator = (row) => {
    const operator = row.querySelector("[data-effect-operator]")?.value || "";
    return operator === "divide"
      ? row.querySelector("[data-division-mode]:checked")?.value || "divide"
      : operator;
  };

  const syncCounterFields = (row, kind) => {
    const isCounter = kind === "counter";
    const fields = row.querySelector("[data-effect-counter-fields]");
    if (fields) {
      fields.hidden = !isCounter;
      fields.querySelectorAll("input, textarea").forEach((input) => { input.disabled = !isCounter; });
    }
    const options = row.querySelector("[data-effect-options]");
    if (options) options.hidden = isCounter;
  };

  const floating = ({ win, backdrop, handle, opener, closeButtons, beforeOpen, afterClose }) => {
    if (!win || !backdrop || !handle) return null;

    // Keep floating inventory dialogs outside the scrollable/clipped workspace.
    // Otherwise their fixed z-index is still trapped by an ancestor stacking
    // context and the backdrop can cover the actual window.
    document.body.append(backdrop, win);

    const constrainDisclosureWindow = () => {
      if (win.classList.contains("is-send")) {
        win.style.height = "auto";
        win.style.maxHeight = `${Math.min(win.getBoundingClientRect().width * 297 / 210, window.innerHeight - 28)}px`;
        return;
      }
      if (!win.classList.contains("is-disclosure-card")) return;
      const height = Math.max(320, Math.min(1074, window.innerHeight - 28));
      win.style.height = `${height}px`;
      win.style.maxHeight = `${height}px`;
    };
    const center = () => {
      constrainDisclosureWindow();
      const rect = win.getBoundingClientRect();
      win.style.left = Math.max(12, (window.innerWidth - rect.width) / 2) + "px";
      win.style.top = Math.max(12, Math.min(62, window.innerHeight - rect.height - 12)) + "px";
    };
    const show = (trigger) => {
      if (beforeOpen && beforeOpen(trigger) === false) return;
      win.classList.add("is-open");
      win.setAttribute("aria-hidden", "false");
      backdrop.classList.add("is-open");
      backdrop.setAttribute("aria-hidden", "false");
      center();
    };
    const hide = () => {
      win.classList.remove("is-open");
      win.setAttribute("aria-hidden", "true");
      backdrop.classList.remove("is-open");
      backdrop.setAttribute("aria-hidden", "true");
      if (afterClose) afterClose();
    };
    opener?.addEventListener("click", () => show(opener));
    closeButtons.forEach((button) => button.addEventListener("click", hide));
    backdrop.addEventListener("click", hide);
    window.addEventListener("resize", () => {
      if (win.classList.contains("is-open") && win.classList.contains("is-send")) {
        constrainDisclosureWindow();
      }
    });
    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && win.classList.contains("is-open")) hide();
    });
    let pointerId = null;
    let offsetX = 0;
    let offsetY = 0;
    handle.addEventListener("pointerdown", (event) => {
      if ((event.pointerType === "mouse" && event.button !== 0) || event.target.closest("button, a, input")) return;
      const rect = win.getBoundingClientRect();
      pointerId = event.pointerId;
      offsetX = event.clientX - rect.left;
      offsetY = event.clientY - rect.top;
      handle.setPointerCapture(event.pointerId);
      win.classList.add("is-dragging");
    });
    handle.addEventListener("pointermove", (event) => {
      if (event.pointerId !== pointerId) return;
      constrainDisclosureWindow();
      const rect = win.getBoundingClientRect();
      win.style.left = Math.min(window.innerWidth - rect.width - 12, Math.max(12, event.clientX - offsetX)) + "px";
      win.style.top = Math.max(12, Math.min(window.innerHeight - rect.height - 12, Math.max(12, event.clientY - offsetY))) + "px";
    });
    const stop = (event) => {
      if (event.pointerId !== pointerId) return;
      win.classList.remove("is-dragging");
      try { handle.releasePointerCapture(event.pointerId); } catch (_error) {}
      pointerId = null;
    };
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
    return { show, hide };
  };

  floating({
    win: document.querySelector("[data-sl-item-add-window]"),
    backdrop: document.querySelector("[data-sl-item-add-backdrop]"),
    handle: document.querySelector("[data-sl-item-add-handle]"),
    opener: document.querySelector("[data-open-sl-item-add]"),
    closeButtons: Array.from(document.querySelectorAll("[data-close-sl-item-add]")),
  });

  const catalogFrame = document.querySelector("[data-sl-catalog-frame]");
  const catalogWindow = document.querySelector("[data-sl-item-create-window]");
  const catalogController = floating({
    win: document.querySelector("[data-sl-item-create-window]"),
    backdrop: document.querySelector("[data-sl-item-create-backdrop]"),
    handle: document.querySelector("[data-sl-item-create-handle]"),
    opener: document.querySelector("[data-open-sl-item-create]"),
    closeButtons: Array.from(document.querySelectorAll("[data-close-sl-item-create]")),
    beforeOpen: (button) => {
      const editUrl = button?.dataset.openSlCatalogEditor;
      const url = editUrl || catalogFrame?.dataset.src;
      if (catalogFrame && catalogFrame.getAttribute("src") !== url) catalogFrame.src = url;
      const title = editUrl ? "Gruppeneigenes Basisitem bearbeiten" : "Gruppeneigenes Basisitem erstellen";
      const heading = catalogWindow?.querySelector(".sheet-window__heading");
      if (heading) {
        heading.querySelector("h3").textContent = title;
        heading.querySelector("p").textContent = editUrl
          ? "Stammdaten des Basisitems im Gruppenkatalog bearbeiten."
          : "Basisitem und Instanz für das SL-Inventar anlegen.";
      }
      if (catalogFrame) catalogFrame.title = title;
    },
  });
  document.querySelectorAll("[data-open-sl-catalog-editor]").forEach((button) => {
    button.addEventListener("click", () => catalogController?.show(button));
  });
  catalogFrame?.addEventListener("load", () => {
    if (catalogFrame.contentWindow.location.pathname === window.location.pathname) {
      window.location.reload();
      return;
    }
    catalogFrame.contentDocument?.addEventListener("keydown", (event) => {
      if (event.key === "Escape") catalogController?.hide();
    });
  });
  window.addEventListener("message", (event) => {
    if (event.origin !== window.location.origin || event.source !== catalogFrame?.contentWindow) return;
    if (event.data?.type === "group-catalog-item-saved") {
      catalogController?.hide();
      const returnUrl = new URL(catalogFrame.dataset.returnUrl, window.location.href);
      if (returnUrl.pathname === window.location.pathname) {
        window.location.hash = returnUrl.hash;
        window.location.reload();
      } else {
        window.location.assign(returnUrl.href);
      }
      return;
    }
    if (event.data?.type !== "staff-item-workshop-status") return;
    const price = Number(event.data.price);
    const count = Number(event.data.runeCount);
    if (!Number.isFinite(price) || !Number.isInteger(count)) return;
    catalogWindow.querySelector("[data-sl-catalog-price]").textContent = `${new Intl.NumberFormat("de-DE").format(price)} KS`;
    catalogWindow.querySelector("[data-sl-catalog-runes]").textContent = `${count} / 5`;
  });

  const typeCapabilities = JSON.parse(
    document.getElementById("item-type-capabilities")?.textContent || "{}",
  );
  const hasCapability = (type, key) => Boolean(typeCapabilities[type]?.[key]);
  const syncSizeFields = (form, type) => {
    form.querySelectorAll("[data-item-size-field]").forEach((field) => {
      field.hidden = !hasCapability(type, "supports_GK");
    });
  };
  const detailTypeFor = (type) => {
    if (hasCapability(type, "supports_weapon_stats")) return "weapon";
    if (hasCapability(type, "supports_armor_stats")) return "armor";
    if (hasCapability(type, "supports_shield_stats")) return "shield";
    return "";
  };

  const syncTypeSections = (form, type) => {
    syncSizeFields(form, type);
    form.querySelectorAll("[data-substance-fields]").forEach((section) => {
      const active = hasCapability(type, "supports_substance_stats");
      section.hidden = !active;
      section.querySelectorAll("input, textarea").forEach((field) => {
        field.disabled = !active;
      });
    });
    const capabilities = {
      weapon: "supports_weapon_stats",
      armor: "supports_armor_stats",
      shield: "supports_shield_stats",
    };
    form.querySelectorAll("[data-item-fields]").forEach((section) => {
      const active = hasCapability(type, capabilities[section.dataset.itemFields]);
      section.hidden = !active;
      section.querySelectorAll("input, select, textarea").forEach((field) => {
        field.disabled = !active;
      });
    });
  };

  const baseItemForm = document.querySelector("[data-sl-base-item-form]");
  if (baseItemForm) {
    const typeSelect = baseItemForm.querySelector("[data-sl-item-type]");
    const magicInput = baseItemForm.querySelector("[data-sl-is-magic]");
    const forcedMagicInput = baseItemForm.querySelector("[data-sl-forced-magic]");
    const magicFields = baseItemForm.querySelector("[data-sl-magic-fields]");
    const detailPlaceholder = baseItemForm.querySelector("[data-sl-detail-placeholder]");
    const stackableRow = baseItemForm.querySelector("[data-sl-stackable]");
    const stackableInput = stackableRow?.querySelector("input");
    const wieldMode = baseItemForm.querySelector("[data-sl-wield-mode]");
    const twoHandFields = baseItemForm.querySelector("[data-sl-two-hand]");
    const armorModeInputs = baseItemForm.querySelectorAll("input[name='armor_mode']");
    const effectsList = baseItemForm.querySelector("[data-sl-magic-effects]");
    const effectTemplate = baseItemForm.querySelector("[data-sl-magic-effect-template]");
    const addEffectButton = baseItemForm.querySelector("[data-add-sl-magic-effect]");
    const effectPayloads = baseItemForm.querySelector("[data-sl-magic-payloads]");
    const oneHandDamageRow = baseItemForm.querySelector("input[name='weapon_damage_dice_amount']")?.closest(".sl-editor-row--damage");
    const twoHandDamageRow = baseItemForm.querySelector("input[name='weapon_h2_dice_amount']")?.closest(".sl-editor-row--damage");

    const formatDamageSummary = (prefix, names) => {
      const amount = baseItemForm.querySelector(`[name='${names.amount}']`)?.value || "1";
      const faces = baseItemForm.querySelector(`[name='${names.faces}']`)?.value || "10";
      const operator = baseItemForm.querySelector(`[name='${names.operator}']`)?.value || "";
      const bonus = baseItemForm.querySelector(`[name='${names.bonus}']`)?.value || "0";
      const typeLabel = baseItemForm.querySelector(`[name='${names.type}'] option:checked`)?.textContent?.trim() || "";
      const bonusLabel = operator && Number.parseInt(bonus, 10) ? `${operator}${bonus}` : "";
      return `${amount}w${faces}${bonusLabel} ${typeLabel}`.trim();
    };

    const setupDamageSummary = (row, prefix, labelText, names) => {
      if (!row) return null;
      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "sl-damage-summary";
      trigger.innerHTML = `<span class="sl-damage-summary__mode"></span><span class="sl-damage-summary__value"></span><span class="sl-damage-summary__edit" aria-hidden="true">&#9998;</span>`;
      row.before(trigger);
      row.hidden = true;
      const modeLabel = trigger.querySelector(".sl-damage-summary__mode");
      if (modeLabel) modeLabel.textContent = labelText;
      const update = () => {
        const label = trigger.querySelector(".sl-damage-summary__value");
        if (label) label.textContent = formatDamageSummary(prefix, names);
      };
      trigger.addEventListener("click", () => {
        row.hidden = !row.hidden;
      });
      Object.values(names).forEach((name) => {
        baseItemForm.querySelector(`[name='${name}']`)?.addEventListener("input", update);
        baseItemForm.querySelector(`[name='${name}']`)?.addEventListener("change", update);
      });
      update();
      return trigger;
    };

    const oneHandDamageSummary = setupDamageSummary(oneHandDamageRow, "1H", "1 Hand", {
      amount: "weapon_damage_dice_amount",
      faces: "weapon_damage_dice_faces",
      operator: "weapon_damage_flat_operator",
      bonus: "weapon_damage_flat_bonus",
      type: "weapon_damage_type",
    });
    const twoHandDamageSummary = setupDamageSummary(twoHandDamageRow, "2H", "2 Hand", {
      amount: "weapon_h2_dice_amount",
      faces: "weapon_h2_dice_faces",
      operator: "weapon_h2_flat_operator",
      bonus: "weapon_h2_flat_bonus",
      type: "weapon_h2_damage_type",
    });
    const damageSummaryGroup = document.createElement("div");
    damageSummaryGroup.className = "sl-damage-summary-group";
    if (oneHandDamageSummary) {
      oneHandDamageSummary.before(damageSummaryGroup);
      damageSummaryGroup.append(oneHandDamageSummary);
    }
    if (twoHandDamageSummary) {
      damageSummaryGroup.append(twoHandDamageSummary);
    }

    const serializeEffects = () => {
      if (!effectsList || !effectPayloads) return;
      const payloads = Array.from(effectsList.querySelectorAll("[data-sl-magic-effect]")).map((row) => {
        const targetKind = row.querySelector("[data-effect-kind]")?.value || "";
        const payload = {
          target_kind: targetKind,
          operator: effectOperator(row),
          value: row.querySelector("[data-effect-value]")?.value || "0",
          effect_description: row.querySelector("[data-effect-description]")?.value?.trim() || "",
          rules_text: row.querySelector(targetKind === "counter"
            ? "[data-effect-counter-label]" : "[data-effect-rules-text]")?.value?.trim() || "",
          active_flag: row.dataset.effectActiveFlag !== "0",
          toggleable: Boolean(row.querySelector("[data-effect-toggleable]")?.checked),
          counter_enabled: targetKind === "counter",
          counter_value: Number(row.dataset.counterValue || 0),
          counter_min: row.querySelector("[data-effect-counter-min]")?.value || null,
          counter_max: row.querySelector("[data-effect-counter-max]")?.value || null,
          toggle_state_inverted: Boolean(row.querySelector("[data-effect-toggle-inverted]")?.checked),
        };
        const semanticEffectIds = String(row.dataset.semanticEffectIds || "")
          .split(",")
          .map((value) => Number.parseInt(value.trim(), 10))
          .filter((value) => Number.isInteger(value) && value > 0);
        if (semanticEffectIds.length) {
          payload.semantic_effect_ids = semanticEffectIds;
        }
        if (row.dataset.semanticEffectSource) {
          payload.semantic_effect_source = row.dataset.semanticEffectSource;
        }
        payload.condition_races = Array.from(
          row.querySelector("[data-effect-condition-races]")?.selectedOptions || [],
          (option) => Number.parseInt(option.value, 10),
        ).filter((value) => Number.isInteger(value) && value > 0);
        payload.condition_schools = Array.from(
          row.querySelector("[data-effect-condition-schools]")?.selectedOptions || [],
          (option) => Number.parseInt(option.value, 10),
        ).filter((value) => Number.isInteger(value) && value > 0);
        if (row.dataset.displayGroup) {
          payload.display_group = Number.parseInt(row.dataset.displayGroup, 10) || row.dataset.displayGroup;
        }
        if (row.dataset.displayGroupAppend === "1") {
          payload.display_group_append = true;
        }
        const displayGroupValue = String(row.querySelector("[data-effect-display-group]")?.value || "").trim();
        if (displayGroupValue) {
          payload.display_group = Number.parseInt(displayGroupValue, 10) || displayGroupValue;
        }
        if (row.querySelector("[data-effect-display-group-append]")?.checked) {
          payload.display_group_append = true;
        }
        const scaleSource = row.querySelector("[data-effect-scale-source]")?.value || "";
        if (!["text", "counter", "rule_flag"].includes(targetKind) && scaleSource) {
          payload.scale_source = scaleSource;
          payload.scale_divisor = Number.parseInt(row.querySelector("[data-effect-scale-divisor]")?.value || "0", 10) || 0;
        }
        const target = row.querySelector(`[data-effect-target='${targetKind}'] select`);
        if (targetKind === "attribute") payload.target_attribute = target?.value || "";
        if (["stat", "combat"].includes(targetKind)) payload.target_stat = target?.value || "";
        if (targetKind === "wound_stage") {
          payload.target_wound_stage_position = target?.value || "";
          payload.value = row.querySelector("[data-effect-value]")?.value || "";
        }
        if (targetKind === "rule_flag") payload.target_rule_flag = target?.value || "";
        if (targetKind === "skill") payload.target_skill = target?.value || "";
        if (targetKind === "skill") payload.target_skills = Array.from(target?.selectedOptions || [], option => option.value);
        if (targetKind === "category") payload.target_skill_category = target?.value || "";
        if (targetKind === "movement") payload.target_movement = target?.value || "";
        if (targetKind === "item") payload.target_item = target?.value || "";
        if (targetKind === "item_category") payload.target_item_category = target?.value || "";
        if (targetKind === "trait") {
          payload.target_trait = target?.value || "";
          payload.trait_gender = row.querySelector("[data-trait-gender]")?.value || "";
        }
        if (targetKind === "specialization") payload.target_specialization = target?.value || "";
        if (targetKind === "spell_focus") payload.target_schools = Array.from(
          row.querySelector("[data-effect-condition-focus]")?.selectedOptions || [],
          option => option.value,
        );
        if (targetKind === "spell_focus") payload.focus_targets = JSON.parse(
          row.querySelector("[data-focus-bindings-value]")?.value || "[]",
        );
        if (["school_level", "school_level_grant"].includes(targetKind)) payload.target_school_level = target?.value || "";
        return payload;
      });
      effectPayloads.value = JSON.stringify(payloads);
    };

    const syncEffectRow = (row) => {
      const kind = row.querySelector("[data-effect-kind]")?.value || "text";
      syncCounterFields(row, kind);
      row.querySelectorAll("[data-effect-target]").forEach((targetRow) => {
        const active = targetRow.dataset.effectTarget === kind;
        targetRow.hidden = !active;
        targetRow.querySelectorAll("select").forEach((select) => {
          select.disabled = !active;
        });
      });
      const valueRow = row.querySelector("[data-effect-value-row]");
      const valueLabel = row.querySelector("[data-effect-value-label]");
      const operator = row.querySelector("[data-effect-operator]");
      if (operator) {
        operator.disabled = ["text", "counter", "rule_flag", "wound_stage"].includes(kind);
        operator.closest("label").hidden = operator.disabled;
        if (operator.disabled) operator.value = "";
      }
      syncDivisionRounding(row);
      if (valueLabel) valueLabel.textContent = kind === "wound_stage" ? "Anzahl" : "Wert";
      const hasCalculation = !["text", "counter", "rule_flag"].includes(kind);
      if (valueRow) valueRow.hidden = !hasCalculation;
      const valueInput = row.querySelector("[data-effect-value]");
      if (valueInput) {
        valueInput.disabled = !hasCalculation;
        valueInput.min = kind === "wound_stage" ? "1" : "";
        valueInput.step = kind === "wound_stage" ? "1" : "any";
        valueInput.required = kind === "wound_stage";
      }
      const scaleSource = row.querySelector("[data-effect-scale-source]");
      const scaleSourceRow = row.querySelector("[data-effect-scale-source-row]");
      const scaleDivisor = row.querySelector("[data-effect-scale-divisor]");
      const scaleDivisorRow = row.querySelector("[data-effect-scale-divisor-row]");
      if (scaleSourceRow) scaleSourceRow.hidden = !hasCalculation;
      if (scaleSource) {
        scaleSource.disabled = !hasCalculation;
        if (!hasCalculation) scaleSource.value = "";
      }
      if (scaleDivisorRow) scaleDivisorRow.hidden = !hasCalculation || !scaleSource?.value;
      if (scaleDivisor) scaleDivisor.disabled = !hasCalculation || !scaleSource?.value;
      serializeEffects();
    };

    const renumberEffects = () => {
      effectsList?.querySelectorAll("[data-sl-magic-effect]").forEach((row, index) => {
        const title = row.querySelector("[data-sl-effect-title]");
        if (title) title.textContent = `Effekt ${index + 1}`;
      });
    };

    const addEffect = () => {
      if (!effectsList || !(effectTemplate instanceof HTMLTemplateElement)) return;
      const row = effectTemplate.content.firstElementChild.cloneNode(true);
      effectsList.append(row);
      row.querySelector("[data-effect-kind]")?.addEventListener("change", () => syncEffectRow(row));
      row.querySelector("[data-effect-operator]")?.addEventListener("change", () => syncEffectRow(row));
      row.querySelector("[data-effect-scale-source]")?.addEventListener("change", () => syncEffectRow(row));
      row.querySelectorAll("input, select, textarea").forEach((field) => {
        field.addEventListener("input", serializeEffects);
        field.addEventListener("change", serializeEffects);
      });
      row.querySelector("[data-remove-sl-magic-effect]")?.addEventListener("click", () => {
        row.remove();
        renumberEffects();
        serializeEffects();
      });
      syncEffectRow(row);
      window.initializeMagicConditionPickers?.(row);
      renumberEffects();
    };

    const syncWieldMode = () => {
      if (!twoHandFields) return;
      const mode = wieldMode?.value || "1h";
      const showOneHand = mode === "1h" || mode === "vh";
      const showTwoHand = mode === "2h" || mode === "vh";
      if (damageSummaryGroup) {
        damageSummaryGroup.classList.toggle("sl-damage-summary-group--split", showOneHand && showTwoHand);
      }
      if (oneHandDamageSummary) oneHandDamageSummary.hidden = !showOneHand;
      if (oneHandDamageRow) oneHandDamageRow.hidden = true;
      twoHandFields.hidden = !showTwoHand;
      if (twoHandDamageSummary) twoHandDamageSummary.hidden = !showTwoHand;
      if (twoHandDamageRow) twoHandDamageRow.hidden = true;
      twoHandFields.querySelectorAll("input, select").forEach((field) => {
        field.disabled = !showTwoHand;
      });
    };
    const syncArmorMode = () => {
      const mode = baseItemForm.querySelector("input[name='armor_mode']:checked")?.value || "total";
      baseItemForm.querySelectorAll("[data-armor-mode]").forEach((section) => {
        const active = section.dataset.armorMode === mode;
        section.hidden = !active;
        section.querySelectorAll("input").forEach((field) => {
          field.disabled = !active;
        });
      });
    };
    const syncBaseForm = () => {
      const type = typeSelect?.value || "misc";
      const detailType = detailTypeFor(type);
      const isMagicType = hasCapability(type, "is_magic_equipment");
      const isForcedMagicType = hasCapability(type, "forces_magic");
      if (magicInput instanceof HTMLInputElement) {
        magicInput.checked = isForcedMagicType || magicInput.checked;
        magicInput.disabled = isForcedMagicType;
      }
      if (forcedMagicInput instanceof HTMLInputElement) {
        forcedMagicInput.disabled = !isForcedMagicType;
      }
      const isMagic = Boolean(magicInput?.checked) || isForcedMagicType || isMagicType;
      syncTypeSections(baseItemForm, type);
      if (detailPlaceholder) {
        const hasTypeFields = Boolean(baseItemForm.querySelector(`[data-item-fields='${detailType}']`));
        detailPlaceholder.hidden = hasTypeFields || isMagic;
      }
      if (magicFields) {
        magicFields.hidden = !isMagic;
        magicFields.querySelectorAll("input, select, textarea").forEach((field) => {
          field.disabled = !isMagic;
        });
      }
      if (isMagic && effectsList && !effectsList.querySelector("[data-sl-magic-effect]")) {
        addEffect();
      }
      effectsList?.querySelectorAll("[data-sl-magic-effect]").forEach(syncEffectRow);
      const nonStackable = hasCapability(type, "forbids_stacking") || isMagic;
      if (stackableRow && stackableInput) {
        stackableRow.hidden = nonStackable;
        stackableInput.disabled = nonStackable;
        if (nonStackable) stackableInput.checked = false;
      }
      syncWieldMode();
      syncArmorMode();
    };
    typeSelect?.addEventListener("change", syncBaseForm);
    magicInput?.addEventListener("change", syncBaseForm);
    wieldMode?.addEventListener("change", syncWieldMode);
    armorModeInputs.forEach((input) => input.addEventListener("change", syncArmorMode));
    addEffectButton?.addEventListener("click", addEffect);
    baseItemForm.addEventListener("submit", (event) => {
      serializeEffects();
      if (Boolean(magicInput?.checked) && !effectsList?.querySelector("[data-sl-magic-effect]")) {
        event.preventDefault();
        addEffect();
        effectsList?.querySelector("[data-effect-kind]")?.focus();
      }
    });
    syncBaseForm();
  }

  const setupInstanceMagicEditor = (editor) => {
    if (editor.closest("[data-sl-base-item-form]")) return;
    const list = editor.querySelector("[data-sl-magic-effects]");
    const template = editor.querySelector("[data-sl-magic-effect-template]");
    const payloadInput = editor.querySelector("[data-sl-magic-payloads]");
    const addButton = editor.querySelector("[data-add-sl-magic-effect]");
    if (!list || !(template instanceof HTMLTemplateElement) || !payloadInput) return;

    const serialize = () => {
      const payloads = Array.from(list.querySelectorAll("[data-sl-magic-effect]")).map((row) => {
        const kind = row.querySelector("[data-effect-kind]")?.value || "";
        const payload = {
          target_kind: kind,
          operator: effectOperator(row),
          value: row.querySelector("[data-effect-value]")?.value || "0",
          effect_description: row.querySelector("[data-effect-description]")?.value?.trim() || "",
          rules_text: row.querySelector(kind === "counter"
            ? "[data-effect-counter-label]" : "[data-effect-rules-text]")?.value?.trim() || "",
          active_flag: row.dataset.effectActiveFlag !== "0",
          toggleable: Boolean(row.querySelector("[data-effect-toggleable]")?.checked),
          counter_enabled: kind === "counter",
          counter_value: Number(row.dataset.counterValue || 0),
          counter_min: row.querySelector("[data-effect-counter-min]")?.value || null,
          counter_max: row.querySelector("[data-effect-counter-max]")?.value || null,
          toggle_state_inverted: Boolean(row.querySelector("[data-effect-toggle-inverted]")?.checked),
        };
        const semanticEffectIds = String(row.dataset.semanticEffectIds || "")
          .split(",")
          .map((value) => Number.parseInt(value.trim(), 10))
          .filter((value) => Number.isInteger(value) && value > 0);
        if (semanticEffectIds.length) {
          payload.semantic_effect_ids = semanticEffectIds;
        }
        if (row.dataset.semanticEffectSource) {
          payload.semantic_effect_source = row.dataset.semanticEffectSource;
        }
        const baseItemEffectIds = String(row.dataset.baseItemEffectIds || "")
          .split(",")
          .map((rawValue) => Number.parseInt(rawValue.trim(), 10))
          .filter((value) => Number.isInteger(value) && value > 0);
        const baseItemEffectId = Number.parseInt(row.dataset.baseItemEffectId || "0", 10);
        if (baseItemEffectIds.length) {
          payload.base_item_effect_ids = baseItemEffectIds;
        } else if (baseItemEffectId > 0) {
          payload.base_item_effect_id = baseItemEffectId;
        }
        payload.condition_races = Array.from(
          row.querySelector("[data-effect-condition-races]")?.selectedOptions || [],
          (option) => Number.parseInt(option.value, 10),
        ).filter((value) => Number.isInteger(value) && value > 0);
        payload.condition_schools = Array.from(
          row.querySelector("[data-effect-condition-schools]")?.selectedOptions || [],
          (option) => Number.parseInt(option.value, 10),
        ).filter((value) => Number.isInteger(value) && value > 0);
        if (row.dataset.displayGroup) {
          payload.display_group = Number.parseInt(row.dataset.displayGroup, 10) || row.dataset.displayGroup;
        }
        if (row.dataset.displayGroupAppend === "1") {
          payload.display_group_append = true;
        }
        const displayGroupValue = String(row.querySelector("[data-effect-display-group]")?.value || "").trim();
        if (displayGroupValue) {
          payload.display_group = Number.parseInt(displayGroupValue, 10) || displayGroupValue;
        }
        if (row.querySelector("[data-effect-display-group-append]")?.checked) {
          payload.display_group_append = true;
        }
        const scaleSource = row.querySelector("[data-effect-scale-source]")?.value || "";
        if (!["text", "counter", "rule_flag"].includes(kind) && scaleSource) {
          payload.scale_source = scaleSource;
          payload.scale_divisor = Number.parseInt(row.querySelector("[data-effect-scale-divisor]")?.value || "0", 10) || 0;
        }
        const target = row.querySelector(`[data-effect-target='${kind}'] select`)?.value || "";
        if (kind === "attribute") payload.target_attribute = target;
        if (["stat", "combat"].includes(kind)) payload.target_stat = target;
        if (kind === "wound_stage") {
          payload.target_wound_stage_position = target;
          payload.value = row.querySelector("[data-effect-value]")?.value || "";
        }
        if (kind === "rule_flag") payload.target_rule_flag = target;
        if (kind === "skill") payload.target_skill = target;
        if (kind === "skill") payload.target_skills = Array.from(row.querySelector("[data-magic-target-select='skill']")?.selectedOptions || [], option => option.value);
        if (kind === "category") payload.target_skill_category = target;
        if (kind === "movement") payload.target_movement = target;
        if (kind === "item") payload.target_item = target;
        if (kind === "item_category") payload.target_item_category = target;
        if (kind === "trait") {
          payload.target_trait = target;
          payload.trait_gender = row.querySelector("[data-trait-gender]")?.value || "";
        }
        if (kind === "specialization") payload.target_specialization = target;
        if (kind === "spell_focus") payload.target_schools = Array.from(
          row.querySelector("[data-effect-condition-focus]")?.selectedOptions || [],
          option => option.value,
        );
        if (kind === "spell_focus") payload.focus_targets = JSON.parse(
          row.querySelector("[data-focus-bindings-value]")?.value || "[]",
        );
        if (["school_level", "school_level_grant"].includes(kind)) payload.target_school_level = target;
        return payload;
      });
      payloadInput.value = JSON.stringify(payloads);
    };

    const sync = (row) => {
      const kind = row.querySelector("[data-effect-kind]")?.value || "text";
      syncCounterFields(row, kind);
      row.querySelectorAll("[data-effect-target]").forEach((targetRow) => {
        const active = targetRow.dataset.effectTarget === kind;
        targetRow.hidden = !active;
        targetRow.querySelectorAll("select").forEach((select) => {
          select.disabled = !active;
        });
      });
      const valueRow = row.querySelector("[data-effect-value-row]");
      const valueLabel = row.querySelector("[data-effect-value-label]");
      const operator = row.querySelector("[data-effect-operator]");
      if (operator) {
        operator.disabled = ["text", "counter", "rule_flag", "wound_stage"].includes(kind);
        operator.closest("label").hidden = operator.disabled;
        if (operator.disabled) operator.value = "";
      }
      syncDivisionRounding(row);
      if (valueLabel) valueLabel.textContent = kind === "wound_stage" ? "Anzahl" : "Wert";
      const calculated = !["text", "counter", "rule_flag"].includes(kind);
      if (valueRow) valueRow.hidden = !calculated;
      const value = row.querySelector("[data-effect-value]");
      if (value) {
        value.disabled = !calculated;
        value.min = kind === "wound_stage" ? "1" : "";
        value.step = kind === "wound_stage" ? "1" : "any";
        value.required = kind === "wound_stage";
      }
      const scaleSource = row.querySelector("[data-effect-scale-source]");
      const scaleSourceRow = row.querySelector("[data-effect-scale-source-row]");
      const scaleDivisor = row.querySelector("[data-effect-scale-divisor]");
      const scaleDivisorRow = row.querySelector("[data-effect-scale-divisor-row]");
      if (scaleSourceRow) scaleSourceRow.hidden = !calculated;
      if (scaleSource) {
        scaleSource.disabled = !calculated;
        if (!calculated) scaleSource.value = "";
      }
      if (scaleDivisorRow) scaleDivisorRow.hidden = !calculated || !scaleSource?.value;
      if (scaleDivisor) scaleDivisor.disabled = !calculated || !scaleSource?.value;
      serialize();
    };

    const renumber = () => {
      list.querySelectorAll("[data-sl-magic-effect]").forEach((row, index) => {
        const title = row.querySelector("[data-sl-effect-title]");
        if (title) title.textContent = `Effekt ${index + 1}`;
      });
    };

    const add = (payload = {}) => {
      const row = template.content.firstElementChild.cloneNode(true);
      list.append(row);
      const kind = row.querySelector("[data-effect-kind]");
      const value = row.querySelector("[data-effect-value]");
      const description = row.querySelector("[data-effect-description]");
      const rulesText = row.querySelector("[data-effect-rules-text]");
      const displayGroup = row.querySelector("[data-effect-display-group]");
      const displayGroupAppend = row.querySelector("[data-effect-display-group-append]");
      const toggleable = row.querySelector("[data-effect-toggleable]");
      const toggleInverted = row.querySelector("[data-effect-toggle-inverted]");
      row.dataset.effectActiveFlag = payload.active_flag === false ? "0" : "1";
      row.dataset.semanticEffectIds = Array.isArray(payload.semantic_effect_ids)
        ? payload.semantic_effect_ids.join(",")
        : "";
      row.dataset.semanticEffectSource = String(payload.semantic_effect_source || "");
      row.dataset.baseItemEffectId = String(payload.base_item_effect_id || "");
      row.dataset.baseItemEffectIds = Array.isArray(payload.base_item_effect_ids)
        ? payload.base_item_effect_ids.join(",")
        : "";
      row.dataset.displayGroup = payload.display_group == null ? "" : String(payload.display_group);
      row.dataset.displayGroupAppend = payload.display_group_append ? "1" : "0";
      if (kind && payload.target_kind) kind.value = payload.target_kind;
      if (value) value.value = String(payload.value ?? 0);
      const operator = row.querySelector("[data-effect-operator]");
      if (operator) {
        const isDivision = ["divide", "floor_divide", "ceil_divide"].includes(payload.operator);
        operator.value = isDivision ? "divide"
          : ["override", "multiply", "min_value", "max_value"].includes(payload.operator)
            ? payload.operator : "";
        row.querySelectorAll("[data-division-mode]").forEach((radio) => {
          radio.checked = radio.value === (isDivision ? payload.operator : "divide");
        });
      }
      if (description) description.value = payload.effect_description || "";
      if (rulesText) rulesText.value = payload.rules_text || "";
      if (displayGroup) displayGroup.value = payload.display_group == null ? "" : String(payload.display_group);
      if (displayGroupAppend) displayGroupAppend.checked = Boolean(payload.display_group_append);
      if (toggleable) toggleable.checked = Boolean(payload.toggleable);
      row.dataset.counterValue = String(payload.counter_value || 0);
      const counterLabel = row.querySelector("[data-effect-counter-label]");
      if (counterLabel) counterLabel.value = payload.rules_text || "";
      const traitGender = row.querySelector("[data-trait-gender]");
      if (traitGender) traitGender.value = payload.trait_gender || "";
      for (const bound of ["min", "max"]) {
        const input = row.querySelector(`[data-effect-counter-${bound}]`);
        if (input) input.value = payload[`counter_${bound}`] ?? "";
      }
      if (toggleInverted) toggleInverted.checked = Boolean(payload.toggle_state_inverted);
      [
        ["[data-effect-condition-races]", payload.condition_races],
        ["[data-effect-condition-schools]", payload.condition_schools],
        ["[data-effect-condition-focus]", payload.target_schools],
      ].forEach(([selector, selectedValues]) => {
        const select = row.querySelector(selector);
        const selectedIds = new Set(
          (Array.isArray(selectedValues) ? selectedValues : [])
            .map(String),
        );
        Array.from(select?.options || []).forEach((option) => {
          option.selected = selectedIds.has(String(option.value));
        });
      });
      const scaleSource = row.querySelector("[data-effect-scale-source]");
      const scaleDivisor = row.querySelector("[data-effect-scale-divisor]");
      const focusBindings = row.querySelector("[data-focus-bindings-value]");
      if (focusBindings) focusBindings.value = JSON.stringify(payload.focus_targets || []);
      if (scaleSource) scaleSource.value = payload.scale_source || "";
      if (scaleDivisor) scaleDivisor.value = String(payload.scale_divisor ?? 2);
      const selectedKind = kind?.value || "text";
      const targetValues = {
        attribute: payload.target_attribute,
        stat: payload.target_stat,
        combat: payload.target_stat,
        wound_stage: payload.target_wound_stage_position,
        rule_flag: payload.target_rule_flag,
        skill: payload.target_skill,
        category: payload.target_skill_category,
        movement: payload.target_movement,
        item: payload.target_item,
        item_category: payload.target_item_category,
        trait: payload.target_trait,
        specialization: payload.target_specialization,
        school_level: payload.target_school_level,
        school_level_grant: payload.target_school_level,
      };
      const targetSelect = row.querySelector(`[data-effect-target='${selectedKind}'] select`);
      if (targetSelect && targetValues[selectedKind] !== undefined && targetValues[selectedKind] !== null) {
        targetSelect.value = String(targetValues[selectedKind]);
      }
      if (selectedKind === "skill" && targetSelect) {
        const ids = new Set((payload.target_skills || [payload.target_skill]).map(String));
        Array.from(targetSelect.options).forEach(option => { option.selected = ids.has(option.value); });
      }
      row.querySelectorAll("input, select, textarea").forEach((field) => {
        field.addEventListener("input", serialize);
        field.addEventListener("change", serialize);
      });
      kind?.addEventListener("change", () => sync(row));
      row.querySelector("[data-effect-operator]")?.addEventListener("change", () => sync(row));
      row.querySelector("[data-effect-scale-source]")?.addEventListener("change", () => sync(row));
      row.querySelector("[data-remove-sl-magic-effect]")?.addEventListener("click", () => {
        row.remove();
        renumber();
        serialize();
      });
      sync(row);
      window.initializeMagicConditionPickers?.(row);
      renumber();
    };

    let initialPayloads = [];
    try {
      initialPayloads = JSON.parse(payloadInput.value || "[]");
    } catch (_error) {
      initialPayloads = [];
    }
    if (Array.isArray(initialPayloads)) initialPayloads.forEach(add);
    addButton?.addEventListener("click", () => add());
    editor.closest("form")?.addEventListener("submit", serialize);
  };

  document.querySelectorAll("[data-sl-magic-effect-editor]").forEach(setupInstanceMagicEditor);

  document.querySelectorAll("[data-sl-rune-picker]").forEach((picker) => {
    const trigger = picker.querySelector("[data-sl-rune-trigger]");
    const panel = picker.querySelector("[data-sl-rune-panel]");
    const search = picker.querySelector("[data-sl-rune-search]");
    const list = picker.querySelector("[data-sl-rune-list]");
    const label = picker.querySelector("[data-sl-rune-label]");
    const count = picker.querySelector("[data-sl-rune-count]");
    if (!trigger || !panel || !list) return;
    const workshop = picker.classList.contains("sl-workshop-runes")
      ? picker.closest("[data-sl-instance-form]") : null;
    const sockets = workshop?.querySelector("[data-sl-workshop-sockets]");
    const emptyLabel = label?.textContent?.trim() || "Keine Auswahl";
    const selectedSuffix = emptyLabel.includes("Fertigkeiten") ? "Fertigkeiten ausgewählt" : "Runen ausgewählt";

    const updateSelection = () => {
      const selected = Array.from(list.querySelectorAll("input[type='checkbox']:checked"));
      if (count) count.textContent = String(selected.length);
      if (sockets) {
        sockets.replaceChildren();
        Array.from({ length: Math.max(5, selected.length) }, (_, index) => {
          const input = selected[index];
          const name = input?.closest("label")?.querySelector("strong")?.textContent?.trim();
          const socket = document.createElement("button");
          socket.type = "button";
          socket.className = "workshop_socket";
          const ring = document.createElement("span");
          ring.className = "workshop_socket_ring" + (input ? " is-occupied" : "");
          ring.textContent = input ? "ᛑ" : "+";
          ring.setAttribute("aria-hidden", "true");
          const caption = document.createElement("strong");
          caption.textContent = name || "Freier Platz";
          socket.append(ring, caption);
          socket.addEventListener("click", () => {
            workshop.querySelector('[data-sl-workshop-tab="runes"]')?.click();
            (input || search)?.focus();
          });
          sockets.append(socket);
        });
      }
      if (!label) return;
      if (!selected.length) {
        label.textContent = emptyLabel;
      } else if (selected.length <= 2) {
        label.textContent = selected
          .map((input) => input.closest("label")?.querySelector("strong")?.textContent?.trim() || "")
          .filter(Boolean)
          .join(", ");
      } else {
        label.textContent = `${selected.length} ${selectedSuffix}`;
      }
    };

    const setOpen = (open) => {
      if (sockets) open = true;
      panel.hidden = !open;
      trigger.setAttribute("aria-expanded", open ? "true" : "false");
      picker.classList.toggle("is-open", open);
      if (open && !sockets) search?.focus();
    };

    const filter = () => {
      const query = String(search?.value || "").trim().toLowerCase();
      list.querySelectorAll("[data-rune-search]").forEach((row) => {
        row.hidden = Boolean(query) && !String(row.dataset.runeSearch || "").includes(query);
      });
    };

    trigger.addEventListener("click", () => setOpen(panel.hidden));
    search?.addEventListener("input", filter);
    list.querySelectorAll("input[type='checkbox']").forEach((input) => {
      input.addEventListener("change", updateSelection);
    });
    document.addEventListener("click", (event) => {
      if (!picker.contains(event.target)) setOpen(false);
    });
    updateSelection();
    filter();
    if (sockets) setOpen(true);
  });

  document.querySelectorAll("[data-sl-instance-form]").forEach((form) => {
    syncTypeSections(form, form.dataset.itemType || "misc");
    const tabs = Array.from(form.querySelectorAll("[data-sl-workshop-tab]"));
    const activate = (tab) => {
      tabs.forEach((button) => {
        const selected = button === tab;
        button.setAttribute("aria-selected", String(selected));
        button.tabIndex = selected ? 0 : -1;
      });
      form.querySelectorAll("[data-sl-workshop-panel]").forEach((panel) => {
        panel.hidden = panel.dataset.slWorkshopPanel !== tab.dataset.slWorkshopTab;
      });
    };
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => activate(tab));
      tab.addEventListener("keydown", (event) => {
        let next;
        if (["ArrowDown", "ArrowRight"].includes(event.key)) next = (index + 1) % tabs.length;
        if (["ArrowUp", "ArrowLeft"].includes(event.key)) next = (index + tabs.length - 1) % tabs.length;
        if (event.key === "Home") next = 0;
        if (event.key === "End") next = tabs.length - 1;
        if (next === undefined) return;
        event.preventDefault();
        activate(tabs[next]);
        tabs[next].focus();
      });
    });
    form.addEventListener("invalid", (event) => {
      const panel = event.target.closest("[data-sl-workshop-panel]");
      const tab = tabs.find((button) => button.dataset.slWorkshopTab === panel?.dataset.slWorkshopPanel);
      if (tab) activate(tab);
    }, true);
  });
  document.querySelectorAll(".sl-inventory-catalog-form").forEach((form) => {
    const typeSelect = form.querySelector("[name='item_type']");
    const syncSize = () => syncSizeFields(form, typeSelect?.value || "");
    typeSelect?.addEventListener("change", syncSize);
    syncSize();
  });

  const actionBody = document.querySelector("[data-sl-item-action-body]");
  const actionWindow = document.querySelector("[data-sl-item-action-window]");
  const actionTitle = document.getElementById("slItemActionTitle");
  let sourceCell = null;
  let activeForm = null;
  let movedNodes = [];
  const actionFrame = floating({
    win: actionWindow,
    backdrop: document.querySelector("[data-sl-item-action-backdrop]"),
    handle: document.querySelector("[data-sl-item-action-handle]"),
    closeButtons: Array.from(document.querySelectorAll("[data-close-sl-item-action]")),
    beforeOpen: (button) => {
      const row = document.getElementById(button.dataset.toggleSlInventoryPanel || "");
      const panelId = String(button.dataset.toggleSlInventoryPanel || "");
      if (!row || !actionBody) return false;
      const isWorkshop = panelId.startsWith("edit-");
      actionWindow?.classList.toggle("is-send", panelId.startsWith("send-") || panelId.startsWith("bulk-send-"));
      actionWindow?.classList.toggle("sl-workshop-window", isWorkshop);
      actionWindow?.querySelector("[data-sl-item-action-handle]")?.classList.toggle("workshop_header", isWorkshop);
      actionWindow?.querySelector(".payday-window__close")?.classList.toggle("sheet-window__close", isWorkshop);
      actionTitle?.classList.toggle("sheet-window__title", isWorkshop);
      actionBody.classList.toggle("sheet-window__body", isWorkshop);
      sourceCell = row.querySelector("td") || row;
      if (panelId.startsWith("disclosure-")) {
        actionWindow?.classList.add("is-disclosure-card");
        movedNodes = Array.from(sourceCell.childNodes);
        if (!movedNodes.length) return false;
        actionBody.append(...movedNodes);
      } else {
        const form = row.querySelector("form");
        if (!form) return false;
        activeForm = form;
        actionBody.append(form);
      }
      if (actionTitle) {
        actionTitle.textContent = panelId.startsWith("bulk-send-")
          ? "Auswahl senden"
          : panelId.startsWith("catalog-edit-")
          ? "Basisitem bearbeiten"
          : panelId.startsWith("disclosure-")
          ? "Sichtbarkeit verwalten"
          : panelId.startsWith("send-")
          ? "Gegenstand senden"
          : "Die Modifikationswerkstatt";
      }
    },
    afterClose: () => {
      if (sourceCell && movedNodes.length) sourceCell.append(...movedNodes);
      if (sourceCell && activeForm) sourceCell.append(activeForm);
      sourceCell = null;
      activeForm = null;
      movedNodes = [];
      actionWindow?.classList.remove("is-disclosure-card");
      actionWindow?.classList.remove("is-send");
      actionWindow?.style.removeProperty("height");
      actionWindow?.style.removeProperty("max-height");
      actionWindow?.classList.remove("sl-workshop-window");
      actionWindow?.querySelector("[data-sl-item-action-handle]")?.classList.remove("workshop_header");
      actionWindow?.querySelector(".payday-window__close")?.classList.remove("sheet-window__close");
      actionTitle?.classList.remove("sheet-window__title");
      actionBody?.classList.remove("sheet-window__body");
    },
  });
  document.querySelectorAll("[data-toggle-sl-inventory-panel]").forEach((button) => {
    button.addEventListener("click", () => actionFrame?.show(button));
  });

  const disclosureValueFor = (control) => {
    const checkbox = control?.querySelector(".sl-card-lock-checkbox");
    const alternate = control?.querySelector(".sl-card-alt-field");
    if (!checkbox?.checked) return null;
    const value = String(alternate?.value || "").trim();
    return value || "Verborgen";
  };

  const syncDisclosureControl = (control) => {
    if (!(control instanceof HTMLElement)) return;
    const checkbox = control.querySelector(".sl-card-lock-checkbox");
    if (!(checkbox instanceof HTMLInputElement)) return;
    const rawName = String(checkbox.name || "");
    const fieldKey = rawName.startsWith("revealed_") ? rawName.slice("revealed_".length) : "";
    const card = control.closest("[data-shared-item-card]");
    if (!fieldKey || !(card instanceof HTMLElement)) return;

    if (fieldKey === "image") {
      const image = card.querySelector("[data-sl-disclosure-target='image']");
      if (!(image instanceof HTMLImageElement)) return;
      if (!checkbox.checked) {
        image.src = image.dataset.actual || "";
        image.hidden = !image.src;
        return;
      }
      const clearInput = control.querySelector(".sl-card-image-clear-checkbox");
      if (clearInput instanceof HTMLInputElement && clearInput.checked) {
        image.hidden = true;
        return;
      }
      const fileInput = control.querySelector("input[type='file']");
      if (fileInput instanceof HTMLInputElement && fileInput.files?.[0]) {
        image.src = URL.createObjectURL(fileInput.files[0]);
        image.hidden = false;
        return;
      }
      const pickerImage = control.querySelector(".sl-card-image-picker img");
      if (pickerImage instanceof HTMLImageElement && pickerImage.src) {
        image.src = pickerImage.src;
        image.hidden = false;
        return;
      }
      image.hidden = true;
      return;
    }

    const lockedValue = disclosureValueFor(control);
    card.querySelectorAll(`[data-sl-disclosure-target='${CSS.escape(fieldKey)}']`).forEach((target) => {
      if (!(target instanceof HTMLElement)) return;
      if (!target.dataset.actualHtml) target.dataset.actualHtml = target.innerHTML;
      if (target.classList.contains("floating-tooltip-card__source")) {
        target.hidden = lockedValue !== null;
      }
      if (lockedValue === null) {
        target.innerHTML = target.dataset.actualHtml || "";
      } else {
        target.textContent = lockedValue;
      }
    });
    if (fieldKey === "item_type" || fieldKey === "quality") {
      const itemType = card.querySelector("[data-sl-disclosure-target='item_type']");
      const quality = card.querySelector("[data-sl-disclosure-target='quality']");
      const separator = card.querySelector("[data-sl-subtitle-separator]");
      const duplicate = Boolean(itemType && quality && itemType.textContent === quality.textContent);
      if (quality) quality.hidden = duplicate;
      if (separator) separator.hidden = duplicate;
    }
  };

  const syncEffectControl = (control) => {
    if (!(control instanceof HTMLElement)) return;
    const checkbox = control.querySelector(".sl-card-lock-checkbox");
    const display = control.closest("td")?.querySelector("[data-sl-effect-display]");
    if (!(checkbox instanceof HTMLInputElement) || !(display instanceof HTMLElement)) return;
    const statusInput = control.querySelector("[data-sl-effect-status-input]");
    if (statusInput instanceof HTMLInputElement) {
      statusInput.value = statusInput.value.replace(/:[01]$/, checkbox.checked ? ":0" : ":1");
    }
    if (!display.dataset.actual) display.dataset.actual = display.textContent || "";
    if (!display.dataset.actualHtml) display.dataset.actualHtml = display.innerHTML;
    display.innerHTML = display.dataset.actualHtml || "";
    display.classList.toggle("is-player-hidden", checkbox.checked);
  };

  const initDisclosureControls = (root) => {
    root.querySelectorAll(".sl-card-lock-control").forEach((control) => {
      control.addEventListener("change", (event) => {
        if (
          event.target instanceof HTMLInputElement
          && event.target.type === "file"
          && event.target.files?.[0]
        ) {
          const preview = control.querySelector(".sl-card-image-picker img") || document.createElement("img");
          preview.src = URL.createObjectURL(event.target.files[0]);
          if (!preview.parentElement) {
            const picker = control.querySelector(".sl-card-image-picker");
            picker?.prepend(preview);
          }
        }
        syncDisclosureControl(control);
        syncEffectControl(control);
      });
      control.addEventListener("input", () => {
        syncDisclosureControl(control);
        syncEffectControl(control);
      });
      syncDisclosureControl(control);
      syncEffectControl(control);
    });

    root.querySelectorAll("[data-sl-disclosure-save]").forEach((button) => {
      button.addEventListener("click", async () => {
        const disclosureForm = document.getElementById(button.dataset.disclosureForm || "");
        const effectForm = document.getElementById(button.dataset.effectForm || "");
        if (!(disclosureForm instanceof HTMLFormElement) || !(effectForm instanceof HTMLFormElement)) return;
        button.disabled = true;
        const originalText = button.textContent;
        button.textContent = "Speichert...";
        try {
          for (const form of [disclosureForm, effectForm]) {
            const data = new FormData(form);
            data.set("_response_format", "json");
            const response = await fetch(form.action, {
              method: "POST",
              body: data,
              headers: {
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json",
              },
            });
            if (!response.ok) {
              const detail = await response.text();
              throw new Error(`Save failed: ${response.status} ${detail.slice(0, 300)}`);
            }
          }
          window.location.reload();
        } catch (error) {
          console.error(error);
          button.disabled = false;
          button.textContent = originalText || "Speichern";
          window.alert("Speichern fehlgeschlagen.");
        }
      });
    });
  };
  initDisclosureControls(document);
  document.addEventListener("sl-inventory:item-updated", (event) => {
    actionFrame?.hide();
    if (event.detail?.root) initDisclosureControls(event.detail.root);
  });

  document.querySelectorAll(".sl-inventory").forEach((panel) => {
    const selectAll = panel.querySelector("[data-sl-inventory-select-all]");
    const itemCheckboxes = Array.from(panel.querySelectorAll("[data-sl-inventory-select]"));
    const bulkTrigger = panel.querySelector("[data-sl-bulk-send-trigger]");
    const bulkItems = panel.querySelector("[data-sl-bulk-send-items]");
    const bulkDeleteTrigger = panel.querySelector("[data-sl-bulk-delete-trigger]");
    const bulkDeleteItems = panel.querySelector("[data-sl-bulk-delete-items]");
    const syncBulkSelection = () => {
      const selected = itemCheckboxes.filter((checkbox) => checkbox.checked);
      if (bulkTrigger) {
        bulkTrigger.disabled = selected.length === 0;
        bulkTrigger.title = selected.length
          ? `${selected.length} Gegenstände senden`
          : "Ausgewählte Gegenstände senden";
      }
      if (bulkDeleteTrigger) {
        bulkDeleteTrigger.disabled = selected.length === 0;
        bulkDeleteTrigger.title = selected.length
          ? `${selected.length} Gegenstände entfernen`
          : "Ausgewählte Gegenstände entfernen";
      }
      if (selectAll) {
        selectAll.checked = selected.length > 0 && selected.length === itemCheckboxes.length;
        selectAll.indeterminate = selected.length > 0 && selected.length < itemCheckboxes.length;
      }
      if (bulkItems) {
        bulkItems.replaceChildren(
          ...selected.map((checkbox) => {
            const input = document.createElement("input");
            input.type = "hidden";
            input.name = "item_ids";
            input.value = checkbox.value;
            return input;
          })
        );
      }
      if (bulkDeleteItems) {
        bulkDeleteItems.replaceChildren(
          ...selected.map((checkbox) => {
            const input = document.createElement("input");
            input.type = "hidden";
            input.name = "item_ids";
            input.value = checkbox.value;
            return input;
          })
        );
      }
    };
    selectAll?.addEventListener("change", () => {
      itemCheckboxes.forEach((checkbox) => {
        checkbox.checked = selectAll.checked;
      });
      syncBulkSelection();
    });
    itemCheckboxes.forEach((checkbox) => {
      checkbox.addEventListener("change", syncBulkSelection);
    });
    syncBulkSelection();
  });

  document.querySelectorAll("[data-confirm-inventory-delete]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm("Diesen Gegenstand wirklich aus dem SL-Inventar entfernen?")) {
        event.preventDefault();
      }
    });
  });

  document.querySelectorAll("[data-confirm-inventory-bulk-delete]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const count = form.querySelectorAll("input[name='item_ids']").length;
      if (!count || !window.confirm(`${count} ausgewählte Gegenstände wirklich aus dem SL-Inventar entfernen?`)) {
        event.preventDefault();
      }
    });
  });

  document.querySelectorAll("[data-sl-item-search]").forEach((picker) => {
    const query = picker.querySelector("[data-sl-item-search-query]");
    const selectedId = picker.querySelector("[data-sl-item-search-id]");
    const results = picker.querySelector("[data-sl-item-search-results]");
    const options = Array.from(results?.querySelectorAll("button[data-item-id]") || []);
    const empty = results?.querySelector("[data-sl-item-search-empty]");
    if (!query || !selectedId || !results) return;

    const filter = () => {
      const term = query.value.trim().toLocaleLowerCase("de");
      let visible = 0;
      options.forEach((option) => {
        const matches = !term || String(option.dataset.itemSearch || "").includes(term);
        option.hidden = !matches;
        if (matches) visible += 1;
      });
      if (empty) empty.hidden = visible !== 0;
      results.hidden = false;
      if (query.value !== query.dataset.selectedName) {
        selectedId.value = "";
        query.setCustomValidity("Bitte einen Gegenstand aus der Trefferliste auswählen.");
      }
    };

    query.addEventListener("input", filter);
    query.addEventListener("focus", filter);
    options.forEach((option) => {
      option.addEventListener("click", () => {
        selectedId.value = option.dataset.itemId;
        query.value = option.dataset.itemName;
        query.dataset.selectedName = option.dataset.itemName;
        const quality = picker.closest("form")?.querySelector("select[name='quality']");
        if (quality) quality.value = option.dataset.itemQuality || "common";
        query.setCustomValidity("");
        results.hidden = true;
      });
    });
    document.addEventListener("click", (event) => {
      if (!picker.contains(event.target)) results.hidden = true;
    });
  });

  document.querySelectorAll("[data-sl-add-cart]").forEach((form) => {
    const selectedId = form.querySelector("[data-sl-item-search-id]");
    const query = form.querySelector("[data-sl-item-search-query]");
    const quality = form.querySelector("select[name='quality']");
    const amount = form.querySelector("input[name='amount']");
    const addButton = form.querySelector("[data-sl-add-cart-add]");
    const list = form.querySelector("[data-sl-add-cart-list]");
    const empty = form.querySelector("[data-sl-add-cart-empty]");
    const payload = form.querySelector("[data-sl-add-cart-payload]");
    const submit = form.querySelector("[data-sl-add-cart-submit]");
    if (!selectedId || !query || !quality || !amount || !addButton || !list || !payload) return;

    const cart = [];
    const sync = () => {
      list.querySelectorAll("[data-sl-add-cart-row]").forEach((row) => row.remove());
      cart.forEach((entry, index) => {
        const row = document.createElement("div");
        row.className = "sl-add-cart__row";
        row.dataset.slAddCartRow = "1";
        const text = document.createElement("span");
        const name = document.createElement("strong");
        name.textContent = entry.name;
        const meta = document.createElement("small");
        meta.textContent = `${entry.qualityLabel} · ${entry.amount}x`;
        text.append(name, meta);
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "sl-inventory-icon-button sl-inventory-icon-button--danger";
        remove.dataset.slAddCartRemove = String(index);
        remove.setAttribute("aria-label", "Aus Warenkorb entfernen");
        remove.title = "Entfernen";
        remove.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4V2h8v2h5v2H3V4h5Zm-2 4h12l-1 14H7L6 8Zm4 2v9h2v-9h-2Zm4 0v9h2v-9h-2Z"/></svg>`;
        row.append(text, remove);
        list.append(row);
      });
      if (empty) empty.hidden = cart.length > 0;
      if (submit) submit.disabled = cart.length === 0;
      payload.value = JSON.stringify(cart.map((entry) => ({
        item_id: entry.itemId,
        quality: entry.quality,
        amount: entry.amount,
      })));
    };

    addButton.addEventListener("click", () => {
      const itemId = String(selectedId.value || "");
      if (!itemId) {
        query.setCustomValidity("Bitte einen Gegenstand aus der Trefferliste auswählen.");
        query.reportValidity();
        return;
      }
      const qualityValue = String(quality.value || "common");
      const qty = Math.max(1, Number.parseInt(amount.value || "1", 10) || 1);
      const existing = cart.find((entry) => entry.itemId === itemId && entry.quality === qualityValue);
      if (existing) {
        existing.amount += qty;
      } else {
        cart.push({
          itemId,
          name: String(query.dataset.selectedName || query.value || "Gegenstand"),
          quality: qualityValue,
          qualityLabel: quality.selectedOptions?.[0]?.textContent?.trim() || qualityValue,
          amount: qty,
        });
      }
      selectedId.value = "";
      query.value = "";
      query.dataset.selectedName = "";
      query.setCustomValidity("");
      amount.value = "1";
      sync();
      query.focus();
    });

    list.addEventListener("click", (event) => {
      const button = event.target.closest("[data-sl-add-cart-remove]");
      if (!button) return;
      const index = Number.parseInt(button.dataset.slAddCartRemove || "-1", 10);
      if (index >= 0) {
        cart.splice(index, 1);
        sync();
      }
    });

    form.addEventListener("submit", (event) => {
      if (!cart.length) {
        event.preventDefault();
        query.setCustomValidity("Bitte mindestens einen Gegenstand in den Warenkorb legen.");
        query.reportValidity();
      }
    });

    sync();
  });

  const inventory = document.querySelector("[data-sl-transfer-state-url]");
  const signatureNode = inventory?.querySelector("[data-sl-transfer-signature]");
  if (inventory && signatureNode) {
    let signature = signatureNode.textContent.trim();
    let requestInFlight = false;
    let reloadStarted = false;

    const updateTransferState = async () => {
      if (document.hidden || requestInFlight || reloadStarted
          || catalogWindow?.getAttribute("aria-hidden") === "false"
          || document.getElementById("runeRetrofitWindow")?.getAttribute("aria-hidden") === "false") return;
      requestInFlight = true;
      try {
        const response = await fetch(inventory.dataset.slTransferStateUrl, {
          headers: { Accept: "application/json" },
          credentials: "same-origin",
          cache: "no-store",
        });
        if (!response.ok) return;
        const state = await response.json();
        const nextSignature = String(state.signature || "");
        if (nextSignature !== signature) {
          // Do not interrupt editing if a poll completed after the workshop opened.
          if (document.getElementById("runeRetrofitWindow")?.getAttribute("aria-hidden") === "false") return;
          if (catalogWindow?.getAttribute("aria-hidden") === "false") return;
          signature = nextSignature;
          reloadStarted = true;
          window.location.reload();
        }
      } catch (_error) {
        // Temporäre Verbindungsfehler dürfen keine Aktualisierungsschleife auslösen.
      } finally {
        requestInFlight = false;
      }
    };

    window.setInterval(updateTransferState, 3000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) updateTransferState();
    });
  }
});
