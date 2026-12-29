import { loadJsonStorage, saveJsonStorage } from "./utils.js";
import { initTabs } from "./tabs.js?v=20261007-dynamic-panels";
import { initStandardFloatingWindows } from "./window_manager.js?v=20261030-shop-trigger";

const byId = id => document.getElementById(id);
const isOpen = id => byId(id)?.classList.contains("is-open");
const controller = id => byId(id)?.__floatingWindowController;
const shopModules = () => Promise.all([
  import("./shop_menu.js?v=20261229-cp6"),
  import("./item_form.js?v=20261221-spell-grants"),
]);
const learningModule = () => import("./learning_menu.js?v=20261221-spell-slots");

function bindLearning(module) {
  return module.initLearningMenu({ choiceWindowController: controller("learnChoiceWindow") });
}

// Recreate draft rows from current offers so costs and limits come from the new catalog.
function restorePlan(rows, cart) {
  if (!rows.length) return;
  const offers = Array.from(byId("learnForm").querySelectorAll("[data-learn-source]"));
  const controls = 'input:not([type="hidden"]), select, textarea';
  for (const old of rows) {
    const source = old.learningSource?.dataset;
    if (!source) continue;
    const offer = offers.find(({ dataset }) => dataset.kind === source.kind
      && dataset.key === source.key && dataset.slug === source.slug);
    if (!offer || offer.getAttribute("aria-disabled") === "true") continue;
    const spec = old.querySelector('input[name^="learn_new_skill_spec_"]')?.value || "";
    const row = cart.addFromSource(offer, spec);
    if (!row) continue;
    const previous = old.querySelectorAll(controls);
    row.querySelectorAll(controls).forEach((input, index) => {
      const field = previous[index];
      if (!field || field.type !== input.type || field.name !== input.name || input.disabled) return;
      if (input.type === "checkbox" || input.type === "radio") {
        if (input.value === field.value) input.checked = field.checked;
      }
      else if (input.type !== "select-one" || Array.from(input.options).some(o => o.value === field.value)) {
        input.value = field.value;
      }
    });
  }
  cart.refreshTotals();
}

function mount(loader, fragment, modules, shop) {
  if (shop && byId("shopWindow")) {
    byId("shop-panel-sell").replaceWith(fragment.querySelector("#shop-panel-sell"));
    byId("shopWindow").dispatchEvent(new Event("shop:sell-updated"));
    return;
  }
  const rows = shop ? [] : Array.from(document.querySelectorAll("#learnCartBody [data-learn-cart-item]"));
  const reopenChoice = !shop && isOpen("learnChoiceWindow");
  if (!shop && byId("learnForm")) {
    controller("learnChoiceWindow")?.destroy();
    for (const id of ["learnForm", "learnChoiceWindow", "learnDivineEntityDialog"]) {
      byId(id).replaceWith(fragment.querySelector("#" + id));
    }
  } else {
    loader.before(fragment);
  }
  initStandardFloatingWindows();
  if (shop) {
    initTabs(byId("shopWindow"));
    modules[0].initShopMenu();
    modules[1].initItemForm();
    window.initializeMagicConditionPickers?.(byId("shopItemWindow"));
  } else {
    initTabs(byId("learnWindow"));
    const menu = bindLearning(modules);
    restorePlan(rows, menu.cartController);
    if (reopenChoice) menu.choiceController?.openNextPendingChoice();
  }
}

function install(loader, shop) {
  const id = shop ? "shopWindow" : "learnWindow";
  const selector = shop ? "#shopScaleTrigger" : "#learnMenuTrigger, [data-pending-choice-trigger]";
  const status = byId("sheetWindowStatus");
  let active = null;
  let dirty = true;
  let requested = "";
  let lastCatalog = "";

  function setBusy(busy) {
    for (const key of shop ? [id] : [id, "learnChoiceWindow"]) {
      if (byId(key)) byId(key).inert = busy;
    }
  }

  function openRequested() {
    if (requested === "choice") byId("learnForm").openPendingChoices();
    else if (requested === "open") controller(id).open();
    requested = "";
  }

  async function load(action = "") {
    if (action) requested = action;
    if (active) return;
    const task = new AbortController();
    active = task;
    setBusy(true);
    const sellOnly = shop && byId(id);
    const url = sellOnly ? loader.dataset.sellUrl : loader.dataset.url;
    const trigger = document.querySelector(selector);
    trigger?.setAttribute("aria-busy", "true");
    const timer = setTimeout(() => {
      if (active !== task) return;
      status.textContent = shop ? "Markt wird geladen …" : "Lernmenü wird geladen …";
      status.hidden = false;
    }, 140);
    try {
      const [html, modules] = await Promise.all([
        fetch(url, { signal: task.signal, cache: "no-store", credentials: "same-origin" })
          .then(response => {
            if (!response.ok || response.redirected) throw new Error("Window unavailable");
            return response.text();
          }),
        shop ? shopModules() : learningModule(),
      ]);
      if (active !== task) return;
      const catalog = shop ? "" : html.replace(/csrfmiddlewaretoken" value="[^"]+"/g, "");
      if (shop || lastCatalog !== catalog) {
        const template = document.createElement("template");
        template.innerHTML = html;
        const expected = sellOnly ? ["shop-panel-sell"] : shop ? ["shopWindow", "shopItemWindow"]
          : ["learnWindow", "learnForm", "learnChoiceWindow", "learnDivineEntityDialog"];
        if (!expected.every(key => template.content.querySelector("#" + key))) throw new Error("Invalid window");
        mount(loader, template.content, modules, shop);
        lastCatalog = catalog;
        document.dispatchEvent(new Event("charsheet:window-loaded"));
      }
      dirty = false;
      status.hidden = true;
      setBusy(false);
      openRequested();
    } catch (error) {
      if (active !== task) return;
      requested = "";
      dirty = true;
      setBusy(false);
      controller(id)?.close();
      if (!shop) controller("learnChoiceWindow")?.close();
      status.textContent = "Laden fehlgeschlagen. Zum Wiederholen erneut öffnen.";
      status.hidden = false;
      console.error(error);
    } finally {
      clearTimeout(timer);
      if (active === task) {
        trigger?.removeAttribute("aria-busy");
        active = null;
      }
    }
  }

  document.addEventListener("click", event => {
    const trigger = event.target.closest(selector);
    if (!trigger || !dirty) return;
    event.preventDefault();
    event.stopPropagation();
    load(trigger.matches("[data-pending-choice-trigger]") ? "choice" : "open");
  }, true);

  document.addEventListener("charsheet:partials-applied", ({ detail }) => {
    const targets = detail?.targets || [];
    const supplied = shop ? targets.includes("shop-panel-sell") : targets.includes("learnForm");
    const affected = shop ? ["sheetInventoryPanel", "sheetSecondaryPage", "sheetWalletPanel"]
      : ["sheetSecondaryPage", "sheetSkillsPanel", "sheetAttributePanel", "sheetSpellPanel",
        "sheetLessonPanel", "sheetInventoryPanel", "sheetArmorPanel", "sheetWeaponPanel", "sheetCardHand",
        "id_religion_entity", "leftToolsStack"];
    if (active && !shop) affected.push("sheetExperiencePanel", "learnBudgetPanel", "sheetFamePanel");
    if (shop && byId(id) && targets.every(target => target === "sheetWalletPanel")) return;
    if (!supplied && !targets.some(target => affected.includes(target))) return;
    if (!shop && detail.includesLearning && !supplied) return;
    if (active) {
      active.abort();
      active = null;
      setBusy(false);
      status.hidden = true;
      document.querySelector(selector)?.removeAttribute("aria-busy");
    }
    dirty = !supplied;
    if (supplied && !shop) {
      lastCatalog = "";
      learningModule().then(bindLearning).then(openRequested);
    } else if (supplied) {
      openRequested();
    }
    if (dirty && (requested || isOpen(id) || (!shop && isOpen("learnChoiceWindow")))) load();
  });

  const key = "charsheet." + id;
  const state = loadJsonStorage(key, {});
  if (loader.dataset.forceClose === "1") saveJsonStorage(key, { ...state, isOpen: false });
  else if (state?.isOpen || (shop && loadJsonStorage("charsheet.shopItemWindow", {})?.isOpen)) load();
}

export function initSheetWindows() {
  const shop = byId("sheetShopLoader");
  const learning = byId("sheetLearningLoader");
  if (shop) install(shop, true);
  else if (byId("shopWindow")) shopModules().then(([menu, editor]) => {
    menu.initShopMenu();
    editor.initItemForm();
  });
  if (learning) install(learning, false);
  else if (byId("learnForm")) learningModule().then(bindLearning);
}
