import { escapeHtml, getCsrfToken, initPersistentDetails, readInt } from "./utils.js?v=20261013-market-details";
import { applySheetPartials } from "./partial_updates.js";
import { animateMoneyBalance } from "./money_animation.js?v=20261013-sidebar-money";

export function initShopMenu() {
  const shopWindow = document.getElementById("shopWindow");
  if (shopWindow instanceof HTMLElement && shopWindow.dataset.shopMenuBound === "1") {
    return;
  }
  const filterInput = document.getElementById("shopFilterInput");
  const shopList = document.querySelector(".market_catalog");
  const cartWrapper = document.querySelector(".market_cart");
  const cartBody = document.getElementById("shopCartBody");
  const subtotalEl = document.getElementById("shopCartSubtotal");
  const finalEl = document.getElementById("shopCartFinal");
  const finalLabelEl = document.getElementById("shopCartFinalLabel");
  const balanceEl = document.getElementById("shopCartBalance");
  const discountInput = document.getElementById("shopDiscountInput");
  const discountDecBtn = document.getElementById("shopDiscountDec");
  const discountIncBtn = document.getElementById("shopDiscountInc");
  const resaleInput = document.getElementById("shopResaleInput");
  const resaleDecBtn = document.getElementById("shopResaleDec");
  const resaleIncBtn = document.getElementById("shopResaleInc");
  const actionBtn = document.getElementById("shopActionBtn");
  const addItemBtn = document.getElementById("shopAddItemBtn");
  const buyModeBtn = document.getElementById("shop-tab-buy");
  const sellModeBtn = document.getElementById("shop-tab-sell");
  const cpModeBtn = document.getElementById("shop-tab-cp");
  const cpBalance = document.getElementById("shopCpBalance");
  const cpTotal = document.getElementById("shopCpTotal");
  const listTitle = document.getElementById("shopListTitle");
  const cartTitle = document.getElementById("shopCartTitle");
  let modePanels = Array.from(document.querySelectorAll("[data-shop-mode-panel]"));
  if (
    !filterInput
    || !shopList
    || !cartWrapper
    || !cartBody
    || !subtotalEl
    || !finalEl
    || !finalLabelEl
    || !balanceEl
    || !discountInput
    || !discountDecBtn
    || !discountIncBtn
    || !resaleInput
    || !resaleDecBtn
    || !resaleIncBtn
    || !actionBtn
    || !buyModeBtn
    || !sellModeBtn
    || !listTitle
    || !cartTitle
    || !modePanels.length
  ) {
    return;
  }
  if (shopWindow instanceof HTMLElement) {
    shopWindow.dataset.shopMenuBound = "1";
  }

  const readQualityChoices = () => {
    const script = document.getElementById("shopQualityChoices");
    if (!script) {
      return [];
    }
    try {
      const parsed = JSON.parse(script.textContent || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch (_error) {
      return [];
    }
  };
  const qualityChoices = readQualityChoices();
  const QUALITY_ORDER = qualityChoices.map((quality) => String(quality.value || ""));
  const BUY_QUALITY_ORDER = qualityChoices
    .filter((quality) => !quality.excluded_from_shop)
    .map((quality) => String(quality.value || ""));
  const defaultQuality = qualityChoices.find((quality) => quality.is_default)?.value || QUALITY_ORDER[0] || "";
  const QUALITY_LABELS = Object.fromEntries(qualityChoices.map((quality) => [String(quality.value), String(quality.label)]));
  const QUALITY_COLORS = Object.fromEntries(qualityChoices.map((quality) => [String(quality.value), String(quality.color)]));

  let baseBalance = readInt(cartWrapper.getAttribute("data-shop-balance") || "0", 0);
  const buyUrl = String(cartWrapper.getAttribute("data-buy-url") || "");
  const sellUrl = String(cartWrapper.getAttribute("data-sell-url") || "");
  const tradeUrl = String(cartWrapper.getAttribute("data-trade-url") || "");
  const cart = new Map();
  let cartCounter = 0;
  let currentMode = "buy";
  let transactionPending = false;
  let lastResalePercent = null;
  const headerBalance = document.getElementById("shopHeaderBalance");
  const statusEl = document.getElementById("shopStatus");
  const groupDisclosureState = initPersistentDetails(
    "#shopWindow [data-shop-group]",
    "codexArcana.shop.categoryDisclosure.v1",
  );
  let sellGroupDisclosureState = groupDisclosureState;

  const readOptionalInt = (value) => {
    const parsed = Number.parseInt(String(value ?? "").trim(), 10);
    return Number.isNaN(parsed) ? null : parsed;
  };
  const fmtNumber = (value) => Number(value || 0).toLocaleString("de-DE");
  const fmtKs = (value) => `${fmtNumber(value)} KS`;
  const normalizeQuality = (quality) => {
    const normalized = String(quality || defaultQuality);
    return QUALITY_ORDER.includes(normalized) ? normalized : defaultQuality;
  };
  const shiftQuality = (quality, delta) => {
    const index = BUY_QUALITY_ORDER.indexOf(normalizeQuality(quality));
    const nextIndex = Math.min(Math.max(index + delta, 0), BUY_QUALITY_ORDER.length - 1);
    return BUY_QUALITY_ORDER[nextIndex];
  };
  const qualityBadge = (quality) => {
    const normalized = normalizeQuality(quality);
    const label = QUALITY_LABELS[normalized] || "Qualität unbekannt";
    const rawColor = QUALITY_COLORS[normalized] || "";
    const color = /^#[0-9a-f]{6}$/i.test(rawColor) ? rawColor : "transparent";
    return `<span class="market_quality_dot" style="--quality-color: ${color};" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}">&#11044;</span>`;
  };
  const createEntryKey = () => {
    cartCounter += 1;
    return `cart-${cartCounter}`;
  };
  const syncModeFromTabs = () => {
    currentMode = cpModeBtn?.getAttribute("aria-selected") === "true" ? "cp"
      : sellModeBtn.getAttribute("aria-selected") === "true" ? "sell" : "buy";
  };
  const currentPanel = () => modePanels.find((panel) => panel.getAttribute("data-shop-mode-panel") === currentMode) || null;
  const currentGroups = () => Array.from(currentPanel()?.querySelectorAll("[data-shop-group]") || []);
  const cartHasBuyEntries = () => Array.from(cart.values()).some((entry) => entry.mode === "buy");
  const cartHasSellEntries = () => Array.from(cart.values()).some((entry) => entry.mode === "sell");
  const syncActionSeal = () => {
    actionBtn.innerHTML = '<span aria-hidden="true">✦</span><span>Handel abschließen</span><span aria-hidden="true">→</span>';
  };
  const syncModeUi = () => {
    const isSellMode = currentMode === "sell";
    buyModeBtn.classList.toggle("is-active", currentMode === "buy");
    buyModeBtn.setAttribute("aria-pressed", String(currentMode === "buy"));
    cpModeBtn?.classList.toggle("is-active", currentMode === "cp");
    sellModeBtn.classList.toggle("is-active", isSellMode);
    sellModeBtn.setAttribute("aria-pressed", isSellMode ? "true" : "false");
    modePanels.forEach((panel) => {
      panel.hidden = panel.getAttribute("data-shop-mode-panel") !== currentMode;
    });
    if (addItemBtn instanceof HTMLElement) {
      addItemBtn.hidden = currentMode !== "buy";
    }
    listTitle.textContent = currentMode === "cp" ? "Magische Gegenstände" : isSellMode ? "Besitzwaren" : "Handelswaren";
    cartTitle.textContent = "Deine Auswahl";
    finalLabelEl.textContent = "Handelssaldo";
    syncActionSeal();
  };
  syncActionSeal();
  const readBuyAdjustment = () => Math.min(100, Math.max(-100, readInt(discountInput.value, 0)));
  const readResaleAdjustment = () => Math.min(100, Math.max(-100, readInt(resaleInput.value, -50)));
  const readResalePercent = () => 100 + readResaleAdjustment();
  const fmtAdjustment = (value) => `${value > 0 ? "+" : ""}${fmtKs(value)}`;
  const unitPriceForEntry = (entry) => {
    if (entry.mode === "cp") return entry.investedCp;
    if (entry.mode === "sell") {
      return Math.max(0, Math.round(readInt(entry.unitPrice, 0) * readResalePercent() / 100));
    }
    return Math.max(0, readInt(entry.qualityPrices[normalizeQuality(entry.quality)]?.price, entry.defaultPrice));
  };
  const parseRowPayload = (row) => {
    const mode = String(row.getAttribute("data-shop-mode") || "buy");
    if (mode === "cp") {
      const min = Number(row.getAttribute("data-cp-min"));
      const steps = row.getAttribute("data-cp-steps")?.split(",").map(Number);
      return {
        mode, id: row.getAttribute("data-shop-id"), name: row.getAttribute("data-shop-name"),
        qty: 1, investedCp: min, min, steps,
        max: steps?.at(-1) || Number(row.getAttribute("data-cp-max")) || null,
        scale: Number(row.getAttribute("data-cp-scale")),
      };
    }
    if (mode === "sell") {
      return {
        mode,
        characterItemId: row.getAttribute("data-character-item-id") || "",
        name: row.getAttribute("data-shop-name") || "",
        itemType: row.getAttribute("data-shop-item-type") || "misc",
        showsQuality: row.getAttribute("data-shop-shows-quality") === "1",
        stackable: row.getAttribute("data-shop-stackable") === "1",
        availableQty: readInt(row.getAttribute("data-shop-available-qty"), 1),
        quality: normalizeQuality(row.getAttribute("data-shop-quality")),
        unitPrice: readInt(row.getAttribute("data-shop-unit-price"), 0),
      };
    }
    return {
      mode,
      id: row.getAttribute("data-shop-id") || "",
      name: row.getAttribute("data-shop-name") || "",
      itemType: row.getAttribute("data-shop-item-type") || "misc",
      showsQuality: row.getAttribute("data-shop-shows-quality") === "1",
      stackable: row.getAttribute("data-shop-stackable") === "1",
      basePrice: readInt(row.getAttribute("data-shop-base-price"), 0),
      defaultPrice: readInt(row.getAttribute("data-shop-default-price"), 0),
      qualityPrices: JSON.parse(row.querySelector('script[type="application/json"]')?.textContent || "{}"),
      quality: normalizeQuality(row.getAttribute("data-shop-quality")),
      stats: {
        damageDiceAmount: readOptionalInt(row.getAttribute("data-shop-damage-dice-amount")),
        damageDiceFaces: readOptionalInt(row.getAttribute("data-shop-damage-dice-faces")),
        damageFlatBonus: readOptionalInt(row.getAttribute("data-shop-damage-flat-bonus")),
        h2DiceAmount: readOptionalInt(row.getAttribute("data-shop-h2-dice-amount")),
        h2DiceFaces: readOptionalInt(row.getAttribute("data-shop-h2-dice-faces")),
        h2FlatBonus: readOptionalInt(row.getAttribute("data-shop-h2-flat-bonus")),
        armorRs: readOptionalInt(row.getAttribute("data-shop-armor-rs")),
        armorBel: readOptionalInt(row.getAttribute("data-shop-armor-bel")),
        shieldRs: readOptionalInt(row.getAttribute("data-shop-shield-rs")),
        shieldBel: readOptionalInt(row.getAttribute("data-shop-shield-bel")),
      },
    };
  };
  const applyFilter = () => {
    const query = String(filterInput.value || "").trim().toLowerCase();
    let matchCount = 0;
    currentGroups().forEach((group) => {
      const rows = group.querySelectorAll("[data-shop-item]");
      let count = 0;
      rows.forEach((row) => {
        const haystack = String(row.getAttribute("data-shop-search") || "").toLowerCase();
        const isMatch = !query || haystack.includes(query);
        if (row.hidden === isMatch) row.hidden = !isMatch;
        if (isMatch) {
          count += 1;
        }
      });
      const counter = group.querySelector(".market_group_count");
      if (counter) counter.textContent = String(count);
      if (!group.parentElement?.closest("[data-shop-group]")) {
        matchCount += count;
      }
      group.hidden = count === 0;
      if (query && count) {
        group.open = true;
      } else if (!query) {
        (currentMode === "sell" ? sellGroupDisclosureState : groupDisclosureState).restore(group);
      }
    });
    const counter = document.getElementById("shopItemCount");
    if (counter) counter.textContent = `${fmtNumber(matchCount)} Artikel`;
  };
  const cpControls = (entry) => {
    const { min, max, scale, steps, investedCp } = entry;
    if (!scale && !steps) return '<span class="market_cp_fixed">Festpreis</span>';
    const label = `CP für ${escapeHtml(entry.name)}`;
    return `<div class="market_qty_stepper market_cp_choice">
        <button type="button" data-cp-shift="-1" aria-label="${label} verringern" ${investedCp <= min ? "disabled" : ""}>−</button>
        <input class="market_qty_input" data-cart-cp required type="text" inputmode="numeric" aria-label="${label}" value="${investedCp}">
        <button type="button" data-cp-shift="1" aria-label="${label} erhöhen" ${max && investedCp >= max ? "disabled" : ""}>+</button>
    </div>`;
  };
  const render = () => {
    const rows = [];
    const cpRows = [];
    cart.forEach((entry, cartKey) => {
      const unitPrice = unitPriceForEntry(entry);
      const lineTotal = unitPrice * entry.qty;
      const formatPrice = entry.mode === "cp" ? (price) => `${fmtNumber(price)} CP` : fmtKs;
      const qualityIndex = BUY_QUALITY_ORDER.indexOf(normalizeQuality(entry.quality));
      const qualityAdjustable = entry.mode === "buy" && entry.showsQuality;
      const disableDown = !qualityAdjustable || qualityIndex <= 0 ? "disabled" : "";
      const disableUp = !qualityAdjustable || qualityIndex >= BUY_QUALITY_ORDER.length - 1 ? "disabled" : "";
      const qualityControls = qualityAdjustable
        ? `<div class="market_quality_stepper">
            <button type="button" data-cart-quality-inc aria-label="Qualität erhöhen" ${disableUp}>&#9650;</button>
            ${qualityBadge(entry.qualityPrices[entry.quality]?.quality || entry.quality)}
            <button type="button" data-cart-quality-dec aria-label="Qualität senken" ${disableDown}>&#9660;</button>
          </div>`
        : entry.mode === "sell" && entry.showsQuality
          ? qualityBadge(entry.quality)
          : "";
      const qtyMax = entry.mode === "sell" ? Math.max(1, readInt(entry.availableQty, 1)) : null;
      const qtyControls = entry.stackable
        ? `<div class="market_qty_stepper">
            <button type="button" data-cart-qty-dec aria-label="Menge verringern" ${entry.qty <= 1 ? "disabled" : ""}>−</button>
            <input type="text" class="market_qty_input" value="${entry.qty}" data-cart-qty inputmode="numeric" aria-label="Menge"${qtyMax ? ` max="${qtyMax}"` : ""}>
            <button type="button" data-cart-qty-inc aria-label="Menge erhöhen" ${qtyMax && entry.qty >= qtyMax ? "disabled" : ""}>+</button>
          </div>`
        : `<span>1 Stück</span>`;
      const shownQuality = entry.qualityPrices?.[entry.quality]?.quality || entry.quality;
      const qualityLabel = entry.showsQuality
        ? ` · ${escapeHtml(QUALITY_LABELS[shownQuality] || "")}` : "";
      const group = entry.mode === "cp" ? cpRows : rows;
      group.push(`
        <tr data-cart-key="${cartKey}">
          <td class="market_cart_main">
            ${entry.showsQuality ? `<div class="market_cart_quality">${qualityControls}</div>` : ""}
            <div class="market_cart_description">
              <div class="market_cart_name"><span>${escapeHtml(entry.name)}</span><button type="button" class="market_remove" data-cart-remove aria-label="Gegenstand entfernen">×</button></div>
              ${entry.mode === "cp" ? "" :
                `<small>${entry.mode === "sell" ? "Verkaufen" : "Kaufen"}${qualityLabel} · ${formatPrice(unitPrice)} / Stück</small>`}
            </div>
          </td>
          <td class="market_cart_qty">${entry.mode === "cp" ? cpControls(entry) : qtyControls}</td>
          <td class="market_cart_total">${formatPrice(lineTotal)}</td>
        </tr>
      `);
    });

    const section = (items, isCp) => items.length ? `
      <tr class="market_columns market_columns--cart${isCp ? " market_columns--cp" : ""}">
        <th scope="col">${isCp ? "Magische Gegenstände" : "Gegenstand / Qualität"}</th>
        <th scope="col">${isCp ? "CP-Einsatz" : "Menge"}</th>
        <th scope="col">Wert</th>
      </tr>${items.join("")}` : "";
    cartBody.innerHTML = cart.size
      ? section(rows, false) + section(cpRows, true)
      : '<tr class="market_cart_empty"><td colspan="3">Noch keine Gegenstände ausgewählt.<br>Wähle eine Ware aus dem Verzeichnis.</td></tr>';
    const cartCount = document.getElementById("shopCartCount");
    if (cartCount) cartCount.textContent = fmtNumber(cart.size);

    const buyAdjustment = cartHasBuyEntries() ? readBuyAdjustment() : 0;
    if (cartHasBuyEntries() && readInt(discountInput.value, 0) !== buyAdjustment) {
      discountInput.value = String(buyAdjustment);
    }
    const resalePercent = readResalePercent();
    if (readInt(resaleInput.value, -50) !== readResaleAdjustment()) {
      resaleInput.value = String(readResaleAdjustment());
    }
    if (lastResalePercent !== resalePercent) document.querySelectorAll('[data-shop-item][data-shop-mode="sell"]').forEach((row) => {
      const priceCell = row.querySelector(".shop_item_price");
      if (priceCell) {
        const effectivePrice = readInt(row.getAttribute("data-shop-unit-price"), 0);
        priceCell.textContent = fmtKs(Math.round(effectivePrice * resalePercent / 100));
      }
    });
    lastResalePercent = resalePercent;
    const buySubtotal = Array.from(cart.values())
      .filter((entry) => entry.mode === "buy")
      .reduce((sum, entry) => sum + (unitPriceForEntry(entry) * entry.qty), 0);
    const sellSubtotal = Array.from(cart.values())
      .filter((entry) => entry.mode === "sell")
      .reduce((sum, entry) => sum + (unitPriceForEntry(entry) * entry.qty), 0);
    const numerator = buySubtotal * (100 + buyAdjustment);
    const quotient = Math.floor(numerator / 100);
    const remainder = numerator % 100;
    const discountedBuyTotal = quotient + (remainder > 50 || (remainder === 50 && quotient % 2) ? 1 : 0);
    const finalValue = discountedBuyTotal - sellSubtotal;
    const simulatedBalance = baseBalance - finalValue;

    subtotalEl.textContent = fmtKs(buySubtotal);
    const sellBase = Array.from(cart.values())
      .filter((entry) => entry.mode === "sell")
      .reduce((sum, entry) => sum + entry.unitPrice * entry.qty, 0);
    document.getElementById("shopSellSubtotal").textContent = fmtKs(sellBase);
    document.getElementById("shopBuyRow").hidden = buySubtotal <= 0;
    document.getElementById("shopDiscountRow").hidden = buySubtotal <= 0;
    document.getElementById("shopSellRow").hidden = sellBase <= 0;
    document.getElementById("shopResaleRow").hidden = sellBase <= 0;
    const hasMoney = buySubtotal > 0 || sellBase > 0;
    document.getElementById("shopBalanceRow").hidden = !hasMoney;
    document.getElementById("shopFinalRow").hidden = !hasMoney;
    document.getElementById("shopDiscountAmount").textContent = fmtAdjustment(discountedBuyTotal - buySubtotal);
    document.getElementById("shopResaleAmount").textContent = fmtAdjustment(sellSubtotal - sellBase);
    finalEl.textContent = fmtKs(finalValue);
    balanceEl.textContent = fmtKs(simulatedBalance);
    balanceEl.classList.toggle("is-negative", simulatedBalance < 0);
    updateCpTotal();
    actionBtn.disabled = transactionPending || !cart.size;
  };
  const updateCpTotal = () => {
    if (cpTotal) {
      const spent = Array.from(cart.values()).reduce((sum, entry) => sum + (entry.investedCp || 0), 0);
      document.getElementById("shopCpRow").hidden = !spent;
      cpTotal.textContent = `${fmtNumber(spent)} CP`;
    }
  };
  const switchMode = (nextMode) => {
    if (!["buy", "sell", "cp"].includes(nextMode)) {
      return;
    }
    currentMode = nextMode;
    syncModeUi();
    applyFilter();
    render();
  };
  const setAllGroups = (open) => {
    const state = currentMode === "sell" ? sellGroupDisclosureState : groupDisclosureState;
    currentGroups().forEach((group) => { if (!group.hidden) state.set(group, open); });
  };
  document.getElementById("shopExpandAll")?.addEventListener("click", () => setAllGroups(true));
  document.getElementById("shopCollapseAll")?.addEventListener("click", () => setAllGroups(false));

  filterInput.addEventListener("input", applyFilter);
  [buyModeBtn, sellModeBtn, cpModeBtn].filter(Boolean).forEach((tabBtn) => {
    tabBtn.addEventListener("click", () => {
      syncModeFromTabs();
      switchMode(currentMode);
    });
    tabBtn.addEventListener("keydown", (event) => {
      if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
        return;
      }
      window.requestAnimationFrame(() => {
        syncModeFromTabs();
        switchMode(currentMode);
      });
    });
  });

  shopList.addEventListener("click", (event) => {
    if (transactionPending) return;
    const target = event.target;
    if (!(target instanceof HTMLElement) || !target.hasAttribute("data-shop-pick")) {
      return;
    }
    const row = target.closest("[data-shop-item]");
    if (!(row instanceof HTMLElement)) {
      return;
    }

    const payload = parseRowPayload(row);
    if (payload.mode === "cp") {
      cart.set(createEntryKey(), payload);
      render();
      return;
    }
    if (payload.mode === "sell") {
      if (!payload.characterItemId || !payload.name || payload.unitPrice < 0) {
        return;
      }
      for (const entry of cart.values()) {
        if (entry.characterItemId === payload.characterItemId) {
          if (entry.stackable) {
            entry.qty = Math.min(entry.availableQty, entry.qty + 1);
          }
          render();
          return;
        }
      }
      cart.set(createEntryKey(), { ...payload, qty: 1 });
      render();
      return;
    }

    if (!payload.id || !payload.name || payload.basePrice < 0) {
      return;
    }
    if (!BUY_QUALITY_ORDER.length) {
      if (statusEl) statusEl.textContent = "Keine Qualität ist für den Kauf freigegeben.";
      return;
    }
    if (!BUY_QUALITY_ORDER.includes(payload.quality)) {
      payload.quality = BUY_QUALITY_ORDER.includes(defaultQuality) ? defaultQuality : BUY_QUALITY_ORDER[0];
    }
    let merged = false;
    if (payload.stackable) {
      for (const entry of cart.values()) {
        if (entry.id === payload.id && normalizeQuality(entry.quality) === normalizeQuality(payload.quality)) {
          entry.qty += 1;
          merged = true;
          break;
        }
      }
    }
    if (!merged) {
      cart.set(createEntryKey(), { ...payload, qty: 1 });
    }
    render();
  });

  cartBody.addEventListener("click", (event) => {
    if (transactionPending) return;
    const target = event.target;
    if (!(target instanceof HTMLElement)) {
      return;
    }
    const row = target.closest("[data-cart-key]");
    if (!(row instanceof HTMLElement)) {
      return;
    }
    const cartKey = row.getAttribute("data-cart-key") || "";
    const entry = cart.get(cartKey);
    if (!entry) {
      return;
    }

    if (entry.mode === "cp" && target.hasAttribute("data-cp-shift")) {
      const direction = Number(target.getAttribute("data-cp-shift"));
      const next = entry.steps
        ? entry.steps[entry.steps.indexOf(entry.investedCp) + direction]
        : entry.investedCp + direction * entry.scale;
      if (!next || next < entry.min || (entry.max && next > entry.max)) return;
      entry.investedCp = next;
      render();
      cartBody.querySelector(`[data-cart-key="${cartKey}"] [data-cp-shift="${direction}"]`)?.focus();
      return;
    }

    if (target.hasAttribute("data-cart-qty-dec") || target.hasAttribute("data-cart-qty-inc")) {
      if (!entry.stackable) {
        return;
      }
      const delta = target.hasAttribute("data-cart-qty-inc") ? 1 : -1;
      const maxQty = entry.mode === "sell" ? Math.max(1, readInt(entry.availableQty, 1)) : Number.MAX_SAFE_INTEGER;
      entry.qty = Math.min(maxQty, Math.max(1, entry.qty + delta));
      render();
      return;
    }

    if (target.hasAttribute("data-cart-quality-dec") || target.hasAttribute("data-cart-quality-inc")) {
      if (entry.mode !== "buy" || !entry.showsQuality) {
        return;
      }
      const delta = target.hasAttribute("data-cart-quality-inc") ? 1 : -1;
      const nextQuality = shiftQuality(entry.quality, delta);
      if (nextQuality === entry.quality) {
        return;
      }
      entry.quality = nextQuality;
      if (entry.stackable) {
        for (const [otherKey, otherEntry] of cart.entries()) {
          if (otherKey === cartKey) {
            continue;
          }
          if (otherEntry.id === entry.id && normalizeQuality(otherEntry.quality) === normalizeQuality(entry.quality)) {
            otherEntry.qty += entry.qty;
            cart.delete(cartKey);
            break;
          }
        }
      }
      render();
      return;
    }

    if (target.hasAttribute("data-cart-remove")) {
      cart.delete(cartKey);
      render();
    }
  });

  cartBody.addEventListener("input", (event) => {
    if (transactionPending) return;
    const target = event.target;
    if (target.hasAttribute("data-cart-cp")) {
      const row = target.closest("[data-cart-key]");
      const entry = cart.get(row.getAttribute("data-cart-key"));
      const cost = Number(target.value);
      const valid = /^\d+$/.test(target.value) && Number.isSafeInteger(cost) &&
        (entry.steps ? entry.steps.includes(cost) :
          cost >= entry.min && (!entry.max || cost <= entry.max) && (cost - entry.min) % entry.scale === 0);
      target.setCustomValidity(valid ? "" : "Bitte eine gültige CP-Stufe eingeben.");
      if (!valid) {
        actionBtn.disabled = true;
        return;
      }
      entry.investedCp = cost;
      row.querySelector(".market_cart_total").textContent = `${fmtNumber(entry.investedCp)} CP`;
      row.querySelector('[data-cp-shift="-1"]').disabled = entry.investedCp <= entry.min;
      row.querySelector('[data-cp-shift="1"]').disabled = !!entry.max && entry.investedCp >= entry.max;
      updateCpTotal();
      actionBtn.disabled = !!cartBody.querySelector("[data-cart-cp]:invalid");
      return;
    }
    if (!(target instanceof HTMLInputElement) || !target.hasAttribute("data-cart-qty")) {
      return;
    }
    const row = target.closest("[data-cart-key]");
    if (!(row instanceof HTMLElement)) {
      return;
    }
    const cartKey = row.getAttribute("data-cart-key") || "";
    const entry = cart.get(cartKey);
    if (!entry || !entry.stackable) {
      return;
    }
    const maxQty = entry.mode === "sell" ? Math.max(1, readInt(entry.availableQty, 1)) : Number.MAX_SAFE_INTEGER;
    entry.qty = Math.min(maxQty, Math.max(1, readInt(target.value, 1)));
    const rawValue = target.value;
    const selectionStart = target.selectionStart;
    const selectionEnd = target.selectionEnd;
    render();
    const replacement = cartBody.querySelector(`[data-cart-key="${cartKey}"] [data-cart-qty]`);
    if (replacement && !rawValue) replacement.value = "";
    replacement?.focus();
    replacement?.setSelectionRange(selectionStart, selectionEnd);
  });

  const syncCp = () => {
    if (!cpBalance || !cpModeBtn) return;
    const wallet = document.querySelector("#sheetWalletPanel [data-cp-budget]");
    if (!wallet) return;
    const cp = Number(wallet.dataset.cpBudget);
    cpBalance.textContent = `${fmtNumber(cp)} CP`;
    cpBalance.parentElement.hidden = !cp;
    if (!cp && currentMode === "cp") buyModeBtn.click();
    cpModeBtn.disabled = cpModeBtn.hidden = !cp;
  };
  const syncShop = (targets) => {
    if (transactionPending) return;
    if (targets.includes("shop-panel-sell")) {
      modePanels = Array.from(document.querySelectorAll("[data-shop-mode-panel]"));
      const available = new Map(Array.from(
        document.querySelectorAll("#shop-panel-sell [data-shop-item]"),
        (row) => {
          const item = parseRowPayload(row);
          return [item.characterItemId, item];
        },
      ));
      for (const [key, entry] of cart) {
        if (entry.mode !== "sell") continue;
        const item = available.get(entry.characterItemId);
        if (!item) cart.delete(key);
        else cart.set(key, { ...item, qty: Math.min(entry.qty, item.availableQty) });
      }
      sellGroupDisclosureState = initPersistentDetails(
        "#shop-panel-sell [data-shop-group]",
        "codexArcana.shop.categoryDisclosure.v1",
      );
      lastResalePercent = null;
      syncModeUi();
      applyFilter();
    }
    if (targets.includes("sheetWalletPanel") || targets.includes("sheetSecondaryPage")) {
      syncCp();
      const value = document.querySelector("#sheetWalletPanel .wallet_total__value");
      if (value) {
        baseBalance = readInt(value.textContent.replace(/[^\d-]/g, ""), baseBalance);
        cartWrapper.setAttribute("data-shop-balance", String(baseBalance));
        if (headerBalance) headerBalance.textContent = fmtKs(baseBalance);
      }
    }
    if (targets.some(id => ["shop-panel-sell", "sheetWalletPanel", "sheetSecondaryPage"].includes(id))) render();
  };
  document.addEventListener("charsheet:partials-applied", (event) => syncShop(event.detail?.targets || []));
  shopWindow.addEventListener("shop:sell-updated", () => syncShop(["shop-panel-sell"]));

  discountInput.addEventListener("input", render);
  discountDecBtn.addEventListener("click", () => {
    discountInput.value = String(Math.max(-100, readBuyAdjustment() - 5));
    render();
  });
  discountIncBtn.addEventListener("click", () => {
    discountInput.value = String(Math.min(100, readBuyAdjustment() + 5));
    render();
  });
  resaleInput.addEventListener("input", render);
  resaleDecBtn.addEventListener("click", () => {
    resaleInput.value = String(Math.max(-100, readResaleAdjustment() - 5));
    render();
  });
  resaleIncBtn.addEventListener("click", () => {
    resaleInput.value = String(Math.min(100, readResaleAdjustment() + 5));
    render();
  });

  actionBtn.addEventListener("click", async () => {
    const url = tradeUrl || (cartHasSellEntries() && !cartHasBuyEntries() ? sellUrl : buyUrl);
    if (!url || !cart.size || actionBtn.disabled) {
      return;
    }

    const payload = {
      buy_items: Array.from(cart.values())
        .filter((entry) => entry.mode !== "sell")
        .map((entry) => entry.mode === "cp" ? {
          id: entry.id, qty: 1, invested_cp: entry.investedCp,
        } : ({
          id: entry.id,
          qty: entry.stackable ? entry.qty : 1,
          quality: normalizeQuality(entry.quality),
        })),
      sell_items: Array.from(cart.values())
        .filter((entry) => entry.mode === "sell")
        .map((entry) => ({
          character_item_id: entry.characterItemId,
          qty: entry.stackable ? entry.qty : 1,
        })),
      discount: -readBuyAdjustment(),
      resale_percent: readResalePercent(),
    };

    transactionPending = true;
    actionBtn.disabled = true;
    [discountInput, discountDecBtn, discountIncBtn, resaleInput, resaleDecBtn, resaleIncBtn]
      .forEach((control) => { control.disabled = true; });
    if (statusEl) statusEl.textContent = "Handel wird gebucht …";
    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          Accept: "application/json",
        },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (response.ok && data?.ok) {
        const previousBalance = baseBalance;
        baseBalance = readInt(data.new_money, baseBalance);
        cartWrapper.setAttribute("data-shop-balance", String(baseBalance));
        cart.clear();
        if (data.signature) {
          document.body.dataset.externalRefreshSignature = String(data.signature);
        }
        applySheetPartials(data);
        syncCp();
        lastResalePercent = null;
        modePanels = Array.from(document.querySelectorAll("[data-shop-mode-panel]"));
        sellGroupDisclosureState = initPersistentDetails(
          "#shop-panel-sell [data-shop-group]",
          "codexArcana.shop.categoryDisclosure.v1",
        );
        syncModeUi();
        applyFilter();
        render();
        await animateMoneyBalance(previousBalance, baseBalance);
        if (statusEl) statusEl.textContent = "Handel abgeschlossen.";
        return;
      }
      if (data?.error === "insufficient_cp") {
        if (statusEl) statusEl.textContent = "Du hast nicht genug CP für diesen Handel.";
        return;
      }
      if (data?.error === "insufficient_funds") {
        balanceEl.classList.remove("is-fail-flash");
        void balanceEl.offsetWidth;
        balanceEl.classList.add("is-fail-flash");
      }
      if (statusEl) statusEl.textContent = data?.error === "insufficient_funds"
        ? "Der Kassenbestand reicht für diesen Handel nicht aus."
        : "Der Handel konnte nicht abgeschlossen werden. Bitte prüfe die ausgewählten Gegenstände.";
    } catch (_error) {
      if (statusEl) statusEl.textContent = "Der Handel konnte nicht bestätigt werden. Bitte prüfe deinen Kassenbestand, bevor du erneut handelst.";
    } finally {
      transactionPending = false;
      actionBtn.disabled = !cart.size;
      [discountInput, discountDecBtn, discountIncBtn, resaleInput, resaleDecBtn, resaleIncBtn]
        .forEach((control) => { control.disabled = false; });
    }
  });

  syncModeFromTabs();
  syncModeUi();
  applyFilter();
  render();
  if (headerBalance) headerBalance.textContent = fmtKs(baseBalance);
}
