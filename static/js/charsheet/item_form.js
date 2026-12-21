export function initItemForm() {
  const typeSelect = document.getElementById("shopItemTypeSelect");
  const armorFields = document.getElementById("shopItemArmorFields");
  const weaponFields = document.getElementById("shopItemWeaponFields");
  const shieldFields = document.getElementById("shopItemShieldFields");
  const magicFields = document.getElementById("shopItemMagicFields");
  if (!typeSelect || !armorFields || !weaponFields || !shieldFields || !magicFields) {
    return;
  }

  const armorInput = armorFields.querySelector("input[name='armor_rs_total']");
  const stackableRow = document.getElementById("shopItemStackableRow");
  const stackableInput = document.getElementById("shopItemStackableInput");
  const magicInput = document.getElementById("shopItemMagicInput");
  const forcedMagicInput = document.getElementById("shopItemMagicForcedInput");
  const armorModeInputs = armorFields.querySelectorAll("input[name='armor_mode']");
  const armorTotalFields = document.getElementById("shopArmorTotalFields");
  const armorZoneFields = document.getElementById("shopArmorZoneFields");
  const runeDropdown = document.getElementById("shopItemRuneDropdown");
  const runeDropdownTrigger = document.getElementById("shopItemRuneDropdownTrigger");
  const runeDropdownPanel = document.getElementById("shopItemRuneDropdownPanel");
  const runeSelectionCount = document.getElementById("shopItemRuneSelectionCount");
  const runeTriggerLabel = document.getElementById("shopItemRuneTriggerLabel");
  const runeSearchInput = document.getElementById("shopItemRuneSearch");
  const runeOptions = document.getElementById("shopItemRuneOptions");
  const magicEffectsList = document.getElementById("shopMagicEffectsList");
  const magicEffectTemplate = document.getElementById("shopMagicEffectTemplate");
  const magicAddEffectButton = document.getElementById("shopMagicAddEffectBtn");
  const magicPayloadInput = document.getElementById("shopMagicModifierPayloads");
  const detailPlaceholder = document.getElementById("shopItemDetailPlaceholder");
  const form = typeSelect.closest("form");
  const armorZoneInputs = armorFields.querySelectorAll(
    "input[name='armor_rs_head'], input[name='armor_rs_torso'], input[name='armor_rs_arm_left'], input[name='armor_rs_arm_right'], input[name='armor_rs_leg_left'], input[name='armor_rs_leg_right']",
  );
  const weaponDamageAmountInput = weaponFields.querySelector("input[name='weapon_damage_dice_amount']");
  const weaponDamageFacesInput = weaponFields.querySelector("input[name='weapon_damage_dice_faces']");
  const weaponDamageSourceSelect = weaponFields.querySelector("select[name='weapon_damage_source']");
  const weaponMinStInput = weaponFields.querySelector("input[name='weapon_min_st']");
  const weaponWieldModeSelect = document.getElementById("shopWeaponWieldMode");
  const weaponTwoHandFields = document.getElementById("shopWeaponTwoHandFields");
  const weaponH2AmountInput = weaponFields.querySelector("input[name='weapon_h2_dice_amount']");
  const weaponH2FacesInput = weaponFields.querySelector("input[name='weapon_h2_dice_faces']");
  const weaponH2DamageTypeSelect = weaponFields.querySelector("select[name='weapon_h2_damage_type']");
  const WEAPON_ONLY_MAGIC_TARGET_KINDS = ["weapon_maneuver", "weapon_damage", "weapon_damage_dice", "weapon_mastery_bonus"];
  const WEAPON_MASTERY_BONUS_KIND = "weapon_mastery_bonus";
  const WEAPON_MASTERY_BONUS_DESCRIPTION = "Waffenmeister-Bonus +1/+1";
  const typeCapabilities = JSON.parse(
    document.getElementById("item-type-capabilities")?.textContent || "{}",
  );
  const hasCapability = (type, key) => Boolean(typeCapabilities[type]?.[key]);

  const syncArmorModeFields = () => {
    const selectedModeInput = armorFields.querySelector("input[name='armor_mode']:checked");
    const totalMode = (selectedModeInput ? selectedModeInput.value : "total") === "total";

    armorTotalFields.hidden = !totalMode;
    armorZoneFields.hidden = totalMode;
    if (armorInput) {
      armorInput.required = totalMode && hasCapability(typeSelect.value, "is_armor");
    }
    armorZoneInputs.forEach((input) => {
      input.required = !totalMode && hasCapability(typeSelect.value, "is_armor");
    });
  };

  const syncWeaponWieldModeFields = () => {
    const mode = String(weaponWieldModeSelect?.value || "1h");
    const hasTwoHandProfile = mode === "2h" || mode === "vh";
    if (weaponTwoHandFields) {
      weaponTwoHandFields.hidden = !hasTwoHandProfile;
    }
    if (weaponH2AmountInput) {
      weaponH2AmountInput.required = hasTwoHandProfile;
    }
    if (weaponH2FacesInput) {
      weaponH2FacesInput.required = hasTwoHandProfile;
    }
    if (weaponH2DamageTypeSelect) {
      weaponH2DamageTypeSelect.required = hasTwoHandProfile;
    }
  };

  const syncRuneSelectionCount = () => {
    if (!(runeSelectionCount instanceof HTMLElement) || !(runeOptions instanceof HTMLElement)) {
      return;
    }
    const selectedInputs = Array.from(runeOptions.querySelectorAll("input[name='runes']:checked"));
    const selectedCount = selectedInputs.length;
    runeSelectionCount.textContent = String(selectedCount);

    if (!(runeTriggerLabel instanceof HTMLElement)) {
      return;
    }

    if (selectedCount === 0) {
      runeTriggerLabel.textContent = "Keine Runen ausgew\u00e4hlt";
      return;
    }

    const selectedNames = selectedInputs
      .map((input) => input.closest("label")?.querySelector(".rune_option_name")?.textContent?.trim() || "")
      .filter(Boolean);

    if (selectedCount <= 2) {
      runeTriggerLabel.textContent = selectedNames.join(", ");
      return;
    }

    runeTriggerLabel.textContent = `${selectedCount} Runen ausgew\u00e4hlt`;
  };

  const toggleRuneDropdown = (forceOpen = null) => {
    if (!(runeDropdownPanel instanceof HTMLElement) || !(runeDropdownTrigger instanceof HTMLButtonElement)) {
      return;
    }
    const shouldOpen = forceOpen === null ? runeDropdownPanel.hidden : Boolean(forceOpen);
    runeDropdownPanel.hidden = !shouldOpen;
    runeDropdownTrigger.setAttribute("aria-expanded", shouldOpen ? "true" : "false");
    runeDropdown?.classList.toggle("is-open", shouldOpen);
    if (shouldOpen) {
      runeSearchInput?.focus();
    }
  };

  const filterRuneEntries = () => {
    if (!(runeOptions instanceof HTMLElement)) {
      return;
    }
    const query = String(runeSearchInput?.value || "").trim().toLowerCase();
    runeOptions.querySelectorAll(".rune_option").forEach((entry) => {
      if (!(entry instanceof HTMLElement)) {
        return;
      }
      const haystack = String(entry.dataset.runeSearch || "");
      entry.hidden = query.length > 0 && !haystack.includes(query);
    });
  };

  const syncMagicEffectRow = (row) => {
    if (!(row instanceof HTMLElement)) {
      return;
    }
    const targetKindSelect = row.querySelector("[data-magic-target-kind]");
    const valueInput = row.querySelector("[data-magic-value-input]");
    const valueRow = row.querySelector("[data-magic-value-row]") || valueInput?.closest(".shop_item_form_row");
    const descriptionInput = row.querySelector("[data-magic-effect-description]");
    const scaleSource = row.querySelector("[data-magic-scale-source]");
    const scaleSourceRow = row.querySelector("[data-magic-scale-source-row]");
    const scaleDivisor = row.querySelector("[data-magic-scale-divisor]");
    const scaleDivisorRow = row.querySelector("[data-magic-scale-divisor-row]");
    const selectedKind = String(targetKindSelect?.value || "");
    const isTextOnly = selectedKind === "text";
    const hasFixedValue = ["rule_flag", "spell_grant"].includes(selectedKind);
    const valueLabel = row.querySelector("[data-magic-value-label]");
    if (valueLabel) valueLabel.textContent = selectedKind === "wound_stage" ? "Anzahl" : "Bonus / Malus";

    row.querySelectorAll("[data-magic-target-row]").forEach((targetRow) => {
      if (!(targetRow instanceof HTMLElement)) {
        return;
      }
      const rowKind = String(targetRow.dataset.magicTargetRow || "");
      const isActive = !isTextOnly && selectedKind === rowKind;
      targetRow.hidden = !isActive;
      if (rowKind === "spell_focus") {
        targetRow.querySelectorAll("select").forEach(select => { select.disabled = !isActive; });
      }
      const select = targetRow.querySelector("select");
      if (select) {
        select.disabled = !isActive;
        select.required = isActive && rowKind !== "spell_focus";
      }
    });

    if (valueInput instanceof HTMLInputElement) {
      valueInput.setCustomValidity("");
      valueInput.min = selectedKind === "wound_stage" ? "1" : "";
      if (valueRow instanceof HTMLElement) {
        valueRow.hidden = isTextOnly || hasFixedValue;
      }
      valueInput.required = selectedKind !== "" && !isTextOnly && !hasFixedValue;
      if (isTextOnly || hasFixedValue) {
        valueInput.value = "0";
      } else if (selectedKind === WEAPON_MASTERY_BONUS_KIND && String(valueInput.value || "").trim() === "") {
        valueInput.value = "1";
      }
    }
    if (descriptionInput instanceof HTMLInputElement && selectedKind === WEAPON_MASTERY_BONUS_KIND) {
      const currentValue = String(descriptionInput.value || "").trim();
      if (!currentValue || currentValue === WEAPON_MASTERY_BONUS_DESCRIPTION) {
        descriptionInput.value = WEAPON_MASTERY_BONUS_DESCRIPTION;
      }
    }
    const canScale = !isTextOnly && !hasFixedValue;
    if (scaleSourceRow instanceof HTMLElement) {
      scaleSourceRow.hidden = !canScale;
    }
    if (scaleSource instanceof HTMLSelectElement) {
      scaleSource.disabled = !canScale;
      if (!canScale) {
        scaleSource.value = "";
      }
    }
    if (scaleDivisorRow instanceof HTMLElement) {
      scaleDivisorRow.hidden = !canScale || !(scaleSource instanceof HTMLSelectElement) || !scaleSource.value;
    }
    if (scaleDivisor instanceof HTMLInputElement) {
      scaleDivisor.disabled = !canScale || !(scaleSource instanceof HTMLSelectElement) || !scaleSource.value;
    }
  };

  const serializeMagicEffects = () => {
    if (!(magicPayloadInput instanceof HTMLInputElement) || !(magicEffectsList instanceof HTMLElement)) {
      return;
    }
    const payloads = [];
    magicEffectsList.querySelectorAll("[data-magic-effect-row]").forEach((row) => {
      if (!(row instanceof HTMLElement)) {
        return;
      }
      const targetKind = String(row.querySelector("[data-magic-target-kind]")?.value || "").trim();
      if (!targetKind) {
        return;
      }
      const isTextOnly = targetKind === "text";
      const hasFixedValue = ["rule_flag", "spell_grant"].includes(targetKind);
      const value = String(row.querySelector("[data-magic-value-input]")?.value || "0").trim();
      const effectDescription = String(row.querySelector("[data-magic-effect-description]")?.value || "").trim();
      const rulesText = String(row.querySelector("[data-magic-rules-text]")?.value || "").trim();
      const payload = {
        target_kind: targetKind,
        operator: row.querySelector("[data-magic-operator]")?.value === "divide"
          ? row.querySelector("[data-division-mode]:checked")?.value || "divide"
          : row.querySelector("[data-magic-operator]")?.value || "",
        value: isTextOnly || hasFixedValue ? "0" : value,
        effect_description: effectDescription,
        rules_text: rulesText,
        active_flag: row.dataset.magicActiveFlag !== "0",
        toggleable: Boolean(row.querySelector("[data-magic-toggleable]")?.checked),
        toggle_state_inverted: Boolean(row.querySelector("[data-magic-toggle-inverted]")?.checked),
      };
      payload.condition_races = Array.from(
        row.querySelector("[data-magic-condition-races]")?.selectedOptions || [],
        option => Number.parseInt(option.value, 10),
      ).filter(value => Number.isInteger(value) && value > 0);
      payload.condition_schools = Array.from(
        row.querySelector("[data-magic-condition-schools]")?.selectedOptions || [],
        option => Number.parseInt(option.value, 10),
      ).filter(value => Number.isInteger(value) && value > 0);
      if (row.dataset.displayGroup) {
        payload.display_group = Number.parseInt(row.dataset.displayGroup, 10) || row.dataset.displayGroup;
      }
      if (row.dataset.displayGroupAppend === "1") {
        payload.display_group_append = true;
      }
      const displayGroupValue = String(row.querySelector("[data-magic-display-group]")?.value || "").trim();
      if (displayGroupValue) {
        payload.display_group = Number.parseInt(displayGroupValue, 10) || displayGroupValue;
      }
      if (row.querySelector("[data-magic-display-group-append]")?.checked) {
        payload.display_group_append = true;
      }
      const attributeSelect = row.querySelector("[data-magic-target-select='attribute']");
      const statSelect = row.querySelector("[data-magic-target-select='stat']");
      const ruleFlagSelect = row.querySelector("[data-magic-target-select='rule_flag']");
      const skillSelect = row.querySelector("[data-magic-target-select='skill']");
      const categorySelect = row.querySelector("[data-magic-target-select='category']");
      const movementSelect = row.querySelector("[data-magic-target-select='movement']");
      const itemSelect = row.querySelector("[data-magic-target-select='item']");
      const itemCategorySelect = row.querySelector("[data-magic-target-select='item_category']");
      const specializationSelect = row.querySelector("[data-magic-target-select='specialization']");
      const scaleSource = String(row.querySelector("[data-magic-scale-source]")?.value || "").trim();
      if (!isTextOnly && !hasFixedValue && scaleSource) {
        payload.scale_source = scaleSource;
        payload.scale_divisor = Number.parseInt(row.querySelector("[data-magic-scale-divisor]")?.value || "0", 10) || 0;
      }

      if (targetKind === "attribute") {
        payload.target_attribute = String(attributeSelect?.value || "").trim();
      } else if (targetKind === "stat") {
        payload.target_stat = String(statSelect?.value || "").trim();
      } else if (targetKind === "combat") {
        payload.target_stat = String(row.querySelector("[data-magic-target-select='combat']")?.value || "").trim();
      } else if (targetKind === "wound_stage") {
        payload.target_wound_stage_position = String(row.querySelector("[data-magic-target-select='wound_stage']")?.value || "").trim();
      } else if (targetKind === "rule_flag") {
        payload.target_rule_flag = String(ruleFlagSelect?.value || "").trim();
      } else if (targetKind === "spell_grant") {
        payload.target_spell = row.querySelector("[data-magic-target-select='spell_grant']")?.value || "";
      } else if (targetKind === "trait") {
        payload.target_trait = row.querySelector("[data-magic-target-select='trait']")?.value || "";
      } else if (targetKind === "skill") {
        payload.target_skill = String(skillSelect?.value || "").trim();
        payload.target_skills = Array.from(skillSelect?.selectedOptions || [], option => option.value);
      } else if (targetKind === "category") {
        payload.target_skill_category = String(categorySelect?.value || "").trim();
      } else if (targetKind === "movement") {
        payload.target_movement = String(movementSelect?.value || "").trim();
      } else if (targetKind === "item") {
        payload.target_item = String(itemSelect?.value || "").trim();
      } else if (targetKind === "item_category") {
        payload.target_item_category = String(itemCategorySelect?.value || "").trim();
      } else if (targetKind === "specialization") {
        payload.target_specialization = String(specializationSelect?.value || "").trim();
      } else if (targetKind === "spell_focus") {
        payload.focus_targets = JSON.parse(
          row.querySelector("[data-focus-bindings-value]")?.value || "[]",
        );
        payload.target_schools = Array.from(
          row.querySelector("[data-magic-condition-focus]")?.selectedOptions || [],
          option => option.value,
        );
      } else if (["school_level", "school_level_grant"].includes(targetKind)) {
        payload.target_school_level = String(row.querySelector(`[data-magic-target-select='${targetKind}']`)?.value || "").trim();
        const operator = row.querySelector("[data-magic-operator]")?.value || "";
        payload.operator = operator === "divide"
          ? row.querySelector("[data-division-mode]:checked")?.value || "divide"
          : operator;
      }

      payloads.push(payload);
    });
    magicPayloadInput.value = JSON.stringify(payloads);
  };

  const syncMagicEffectRemoveButtons = () => {
    if (!(magicEffectsList instanceof HTMLElement)) {
      return;
    }
    const rows = Array.from(magicEffectsList.querySelectorAll("[data-magic-effect-row]"));
    rows.forEach((row, index) => {
      if (!(row instanceof HTMLElement)) {
        return;
      }
      const title = row.querySelector(".shop_magic_effect_title");
      if (title instanceof HTMLElement) {
        title.textContent = `Effekt ${index + 1}`;
      }
      const removeButton = row.querySelector("[data-remove-magic-effect]");
      if (removeButton instanceof HTMLButtonElement) {
        removeButton.hidden = false;
      }
    });
  };

  const clearMagicEffectDropMarkers = () => {
    if (!(magicEffectsList instanceof HTMLElement)) {
      return;
    }
    magicEffectsList.querySelectorAll(".is-drop-before, .is-drop-after").forEach((row) => {
      if (row instanceof HTMLElement) {
        row.classList.remove("is-drop-before", "is-drop-after");
      }
    });
  };

  let draggedMagicEffectRow = null;

  const bindMagicEffectDragAndDrop = (row) => {
    if (!(row instanceof HTMLElement)) {
      return;
    }
    row.draggable = false;
    const dragHandle = row.querySelector("[data-drag-magic-effect]");
    if (dragHandle instanceof HTMLElement) {
      dragHandle.draggable = true;
      dragHandle.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
      });
      dragHandle.addEventListener("pointerdown", (event) => {
        event.stopPropagation();
      });
    }
    dragHandle?.addEventListener("dragstart", (event) => {
      if (!(dragHandle instanceof HTMLElement)) {
        event.preventDefault();
        return;
      }
      event.stopPropagation();
      draggedMagicEffectRow = row;
      row.classList.add("is-dragging");
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", row.querySelector(".shop_magic_effect_title")?.textContent || "Effekt");
      }
    });
    dragHandle?.addEventListener("dragend", () => {
      draggedMagicEffectRow = null;
      row.classList.remove("is-dragging");
      clearMagicEffectDropMarkers();
      syncMagicEffectRemoveButtons();
      serializeMagicEffects();
    });
    row.addEventListener("dragover", (event) => {
      if (!(magicEffectsList instanceof HTMLElement) || !(draggedMagicEffectRow instanceof HTMLElement) || draggedMagicEffectRow === row) {
        return;
      }
      event.preventDefault();
      clearMagicEffectDropMarkers();
      const bounds = row.getBoundingClientRect();
      const insertBefore = event.clientY < bounds.top + (bounds.height / 2);
      row.classList.add(insertBefore ? "is-drop-before" : "is-drop-after");
      if (insertBefore) {
        if (draggedMagicEffectRow !== row.previousElementSibling) {
          magicEffectsList.insertBefore(draggedMagicEffectRow, row);
        }
      } else if (draggedMagicEffectRow !== row.nextElementSibling) {
        magicEffectsList.insertBefore(draggedMagicEffectRow, row.nextElementSibling);
      }
      syncMagicEffectRemoveButtons();
      serializeMagicEffects();
    });
    row.addEventListener("drop", (event) => {
      event.preventDefault();
      clearMagicEffectDropMarkers();
      syncMagicEffectRemoveButtons();
      serializeMagicEffects();
    });
  };

  const addMagicEffectRow = () => {
    if (!(magicEffectsList instanceof HTMLElement) || !(magicEffectTemplate instanceof HTMLTemplateElement)) {
      return null;
    }
    const fragment = magicEffectTemplate.content.cloneNode(true);
    const row = fragment.querySelector("[data-magic-effect-row]");
    if (!(row instanceof HTMLElement)) {
      return null;
    }
    magicEffectsList.append(row);
    const targetKindSelect = row.querySelector("[data-magic-target-kind]");
    if (targetKindSelect instanceof HTMLSelectElement) {
      WEAPON_ONLY_MAGIC_TARGET_KINDS.forEach((optionValue) => {
        const weaponOnlyOption = targetKindSelect.querySelector(`option[value='${optionValue}']`);
        if (weaponOnlyOption instanceof HTMLOptionElement) {
          const isWeapon = hasCapability(String(typeSelect.value || ""), "supports_weapon_stats");
          weaponOnlyOption.hidden = !isWeapon;
          weaponOnlyOption.disabled = !isWeapon;
        }
      });
      if (!hasCapability(String(typeSelect.value || ""), "supports_weapon_stats") && WEAPON_ONLY_MAGIC_TARGET_KINDS.includes(targetKindSelect.value)) {
        targetKindSelect.value = "";
      }
    }

    row.querySelector("[data-magic-target-kind]")?.addEventListener("change", () => {
      syncMagicEffectRow(row);
      serializeMagicEffects();
    });
    row.querySelector("[data-magic-scale-source]")?.addEventListener("change", () => {
      syncMagicEffectRow(row);
      serializeMagicEffects();
    });
    row.querySelector("[data-magic-value-input]")?.addEventListener("input", serializeMagicEffects);
    row.querySelector("[data-magic-effect-description]")?.addEventListener("input", serializeMagicEffects);
    row.querySelector("[data-magic-rules-text]")?.addEventListener("input", serializeMagicEffects);
    row.querySelector("[data-magic-condition-races]")?.addEventListener("change", serializeMagicEffects);
    row.querySelector("[data-magic-condition-schools]")?.addEventListener("change", serializeMagicEffects);
    row.querySelector("[data-magic-condition-focus]")?.addEventListener("change", serializeMagicEffects);
    row.querySelector("[data-focus-bindings-value]")?.addEventListener("input", serializeMagicEffects);
    row.querySelector("[data-magic-display-group]")?.addEventListener("input", serializeMagicEffects);
    row.querySelector("[data-magic-display-group-append]")?.addEventListener("change", serializeMagicEffects);
    row.querySelector("[data-magic-toggleable]")?.addEventListener("change", serializeMagicEffects);
    row.querySelectorAll("[data-magic-target-select]").forEach((select) => {
      select.addEventListener("change", serializeMagicEffects);
    });
    row.querySelector("[data-remove-magic-effect]")?.addEventListener("click", () => {
      row.remove();
      syncMagicEffectRemoveButtons();
      serializeMagicEffects();
    });

    bindMagicEffectDragAndDrop(row);
    syncMagicEffectRow(row);
    window.initializeMagicConditionPickers?.(row);
    syncMagicEffectRemoveButtons();
    serializeMagicEffects();
    return row;
  };

  const ensureMagicEffectRow = () => {
    if (!(magicEffectsList instanceof HTMLElement)) {
      return;
    }
    if (!magicEffectsList.querySelector("[data-magic-effect-row]")) {
      addMagicEffectRow();
    }
  };

  const syncItemTypeFields = () => {
    const value = String(typeSelect.value || "");
    form?.querySelectorAll("[data-item-size-field]").forEach((field) => {
      field.hidden = !hasCapability(value, "supports_GK");
    });
    const isArmor = hasCapability(value, "supports_armor_stats");
    const isWeapon = hasCapability(value, "supports_weapon_stats");
    const isShield = hasCapability(value, "supports_shield_stats");
    const substanceFields = form?.querySelector("[data-substance-fields]");
    if (substanceFields) {
      const supportsSubstances = hasCapability(value, "supports_substance_stats");
      substanceFields.hidden = !supportsSubstances;
      substanceFields.querySelectorAll("input, textarea").forEach((input) => {
        input.disabled = !supportsSubstances;
      });
    }
    const isMagicType = hasCapability(value, "is_magic_equipment");
    const isForcedMagicType = hasCapability(value, "forces_magic");
    if (magicInput instanceof HTMLInputElement) {
      magicInput.checked = isForcedMagicType || magicInput.checked;
      magicInput.disabled = isForcedMagicType;
    }
    if (forcedMagicInput instanceof HTMLInputElement) {
      forcedMagicInput.disabled = !isForcedMagicType;
    }
    const isMagicItem = Boolean(magicInput?.checked) || isForcedMagicType || isMagicType;

    armorFields.hidden = !isArmor;
    weaponFields.hidden = !isWeapon;
    shieldFields.hidden = !isShield;
    magicFields.hidden = !isMagicItem;

    if (armorInput) {
      armorInput.required = hasCapability(value, "is_armor");
    }
    if (weaponDamageAmountInput) {
      weaponDamageAmountInput.required = isWeapon;
    }
    if (weaponDamageFacesInput) {
      weaponDamageFacesInput.required = isWeapon;
    }
    if (weaponDamageSourceSelect) {
      weaponDamageSourceSelect.required = isWeapon;
    }
    if (weaponMinStInput) {
      weaponMinStInput.required = isWeapon;
    }

    if (stackableRow && stackableInput) {
      const lockStackableOff = hasCapability(value, "forbids_stacking") || isMagicItem;
      stackableRow.hidden = lockStackableOff;
      stackableInput.disabled = lockStackableOff;
      if (lockStackableOff) {
        stackableInput.checked = false;
      }
    }

    if (isArmor) {
      syncArmorModeFields();
    } else {
      armorTotalFields.hidden = false;
      armorZoneFields.hidden = true;
      if (armorInput) {
        armorInput.required = false;
      }
      armorZoneInputs.forEach((input) => {
        input.required = false;
      });
    }

    if (isWeapon) {
      syncWeaponWieldModeFields();
    } else if (weaponTwoHandFields) {
      weaponTwoHandFields.hidden = true;
      if (weaponH2AmountInput) {
        weaponH2AmountInput.required = false;
      }
      if (weaponH2FacesInput) {
        weaponH2FacesInput.required = false;
      }
      if (weaponH2DamageTypeSelect) {
        weaponH2DamageTypeSelect.required = false;
      }
    }

    if (isMagicItem) {
      ensureMagicEffectRow();
      magicEffectsList?.querySelectorAll("[data-magic-effect-row]").forEach((row) => {
        const targetKindSelect = row.querySelector("[data-magic-target-kind]");
        if (targetKindSelect instanceof HTMLSelectElement) {
          WEAPON_ONLY_MAGIC_TARGET_KINDS.forEach((optionValue) => {
            const weaponOnlyOption = targetKindSelect.querySelector(`option[value='${optionValue}']`);
            if (weaponOnlyOption instanceof HTMLOptionElement) {
              weaponOnlyOption.hidden = !isWeapon;
              weaponOnlyOption.disabled = !isWeapon;
            }
          });
          if (!isWeapon && WEAPON_ONLY_MAGIC_TARGET_KINDS.includes(targetKindSelect.value)) {
            targetKindSelect.value = "";
          }
        }
        syncMagicEffectRow(row);
      });
      serializeMagicEffects();
    } else if (magicPayloadInput instanceof HTMLInputElement) {
      magicPayloadInput.value = "[]";
    }

    const hasDetailFields = isArmor || isWeapon || isShield || isMagicItem;
    if (detailPlaceholder instanceof HTMLElement) {
      detailPlaceholder.hidden = hasDetailFields;
    }
  };

  runeOptions?.querySelectorAll("input[name='runes']").forEach((input) => {
    input.addEventListener("change", syncRuneSelectionCount);
  });

  armorModeInputs.forEach((input) => {
    input.addEventListener("change", syncArmorModeFields);
  });
  magicInput?.addEventListener("change", syncItemTypeFields);
  weaponWieldModeSelect?.addEventListener("change", syncWeaponWieldModeFields);
  magicAddEffectButton?.addEventListener("click", () => {
    addMagicEffectRow();
  });
  runeDropdownTrigger?.addEventListener("click", () => {
    toggleRuneDropdown();
  });
  runeSearchInput?.addEventListener("input", filterRuneEntries);
  document.addEventListener("click", (event) => {
    const target = event.target instanceof HTMLElement ? event.target : null;
    if (!(runeDropdown instanceof HTMLElement) || !target || target.closest("#shopItemRuneDropdown")) {
      return;
    }
    toggleRuneDropdown(false);
  });
  form?.addEventListener("submit", serializeMagicEffects);
  typeSelect.addEventListener("change", syncItemTypeFields);
  stackableInput?.addEventListener("change", syncItemTypeFields);
  syncRuneSelectionCount();
  filterRuneEntries();
  ensureMagicEffectRow();
  syncItemTypeFields();
}
