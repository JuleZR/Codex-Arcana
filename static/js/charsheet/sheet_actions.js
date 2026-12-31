import { applySheetPartials } from "./partial_updates.js";
import { animateMoneyBalance, readWalletBalance } from "./money_animation.js?v=20261013-sidebar-money";
import { prepareConsumable } from "./consumables.js?v=20261005";

function flashSheetFeedback(level) {
  const normalized = level === "error" ? "error" : "success";
  document.body.classList.remove("sheet-feedback--success", "sheet-feedback--error");
  void document.body.offsetWidth;
  document.body.classList.add(`sheet-feedback--${normalized}`);
  window.setTimeout(() => {
    document.body.classList.remove(`sheet-feedback--${normalized}`);
  }, 1700);
}

function updateLearningFormFromPayload(payload) {
  const html = String(payload?.learningPanelHtml || "").trim();
  if (!html) {
    return false;
  }
  const currentForm = document.getElementById("learnForm");
  if (!(currentForm instanceof HTMLFormElement)) {
    return false;
  }
  const template = document.createElement("template");
  template.innerHTML = html;
  const nextForm = template.content.querySelector("#learnForm");
  if (!(nextForm instanceof HTMLFormElement)) {
    return false;
  }
  currentForm.replaceWith(nextForm);
  const currentChoiceWindow = document.getElementById("learnChoiceWindow");
  const nextChoiceWindow = template.content.querySelector("#learnChoiceWindow");
  const choiceWindowWasOpen = currentChoiceWindow?.classList.contains("is-open");
  if (
    currentChoiceWindow instanceof HTMLElement
    && nextChoiceWindow instanceof HTMLElement
  ) {
    if (typeof currentChoiceWindow.__floatingWindowController?.destroy === "function") {
      currentChoiceWindow.__floatingWindowController.destroy();
    }
    currentChoiceWindow.replaceWith(nextChoiceWindow);
  }
  document.dispatchEvent(new CustomEvent("charsheet:partials-applied", {
    detail: { targets: ["learnForm", "learnChoiceWindow"] },
  }));
  if (choiceWindowWasOpen && nextChoiceWindow?.querySelector("[data-choice-decision-id]")) {
    nextChoiceWindow.__floatingWindowController?.open();
  }
  return true;
}

function updateLearningBudgetFromPayload(payload) {
  const budgetPanel = document.getElementById("learnBudgetPanel");
  if (
    budgetPanel?.dataset.isNpc === "1"
    && Object.prototype.hasOwnProperty.call(payload || {}, "usedExperience")
  ) {
    const usedExperience = Number.parseInt(String(payload.usedExperience), 10);
    if (Number.isFinite(usedExperience)) {
      budgetPanel.dataset.usedExperience = String(usedExperience);
      const budgetValue = document.getElementById("learnBudgetValue");
      const remainingValue = document.getElementById("learnRemainingValue");
      if (budgetValue) {
        budgetValue.textContent = `${usedExperience} EP`;
      }
      if (remainingValue) {
        remainingValue.textContent = `${usedExperience} EP`;
        remainingValue.classList.remove("is-negative");
      }
    }
    return;
  }
  if (Object.prototype.hasOwnProperty.call(payload || {}, "currentExperience")) {
    const currentExperience = Number.parseInt(String(payload.currentExperience), 10);
    if (Number.isFinite(currentExperience)) {
      const budgetValue = document.getElementById("learnBudgetValue");
      const remainingValue = document.getElementById("learnRemainingValue");
      if (budgetPanel instanceof HTMLElement) {
        budgetPanel.dataset.learnBudget = String(currentExperience);
      }
      if (budgetValue) {
        budgetValue.textContent = `${currentExperience} EP`;
      }
      if (remainingValue) {
        remainingValue.textContent = `${currentExperience} EP`;
        remainingValue.classList.remove("is-negative");
      }
    }
  }

  const html = String(payload?.learningBudgetHtml || "").trim();
  if (!html) {
    return false;
  }
  const currentBudget = document.getElementById("learnBudgetPanel");
  if (!(currentBudget instanceof HTMLElement)) {
    return false;
  }
  const template = document.createElement("template");
  template.innerHTML = html;
  const nextBudget = template.content.querySelector("#learnBudgetPanel");
  if (!(nextBudget instanceof HTMLElement)) {
    return false;
  }
  currentBudget.replaceWith(nextBudget);
  document.dispatchEvent(new Event("learn:refresh-totals"));
  return true;
}

function updateCultistCorruptionFromPayload(payload) {
  if (!Object.prototype.hasOwnProperty.call(payload || {}, "cultistCorruptionLevel")) {
    return;
  }
  const parsedLevel = Number.parseInt(String(payload.cultistCorruptionLevel), 10);
  const level = Number.isFinite(parsedLevel) ? Math.min(10, Math.max(0, parsedLevel)) : 0;
  Array.from(document.body.classList).forEach((className) => {
    if (/^cultist-corruption--level-\d+$/.test(className)) {
      document.body.classList.remove(className);
    }
  });
  document.body.classList.toggle("has-cultist-corruption", level > 0);
  if (level > 0) {
    document.body.classList.add(`cultist-corruption--level-${level}`);
  }
  document.body.dataset.cultistCorruptionLevel = String(level);
}

async function refreshDeferredSheetPartials(payload) {
  const url = String(payload?.deferredPartialsUrl || "").trim();
  if (!url) {
    return;
  }
  try {
    const response = await fetch(url, {
      headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!response.ok) throw new Error("sheet refresh failed");
    const refreshed = await response.json();
    if (!refreshed?.ok) throw new Error("sheet refresh invalid");
    applySheetPartials(refreshed);
    updateCultistCorruptionFromPayload(refreshed);
    updateLearningFormFromPayload(refreshed);
    if (refreshed.signature) {
      document.body.dataset.externalRefreshSignature = String(refreshed.signature);
    }
    if (Object.prototype.hasOwnProperty.call(refreshed, "openItemTransferCount")) {
      document.dispatchEvent(new CustomEvent("charsheet:item-transfer-count-updated", {
        detail: { count: refreshed.openItemTransferCount },
      }));
    }
  } catch (_error) {
    document.dispatchEvent(new CustomEvent("charsheet:external-refresh-requested", {
      detail: { force: true, learning: true },
    }));
  }
}

function waitForPrintAssets() {
  const waits = [];
  if (document.readyState !== "complete") {
    waits.push(new Promise((resolve) => {
      window.addEventListener("load", resolve, { once: true });
    }));
  }
  if (document.fonts && typeof document.fonts.ready?.then === "function") {
    waits.push(document.fonts.ready.catch(() => {}));
  }
  document.querySelectorAll("img").forEach((image) => {
    if (image.complete) {
      return;
    }
    waits.push(new Promise((resolve) => {
      image.addEventListener("load", resolve, { once: true });
      image.addEventListener("error", resolve, { once: true });
    }));
  });
  return Promise.race([
    Promise.all(waits),
    new Promise((resolve) => {
      window.setTimeout(resolve, 2500);
    }),
  ]);
}

export function initSheetActions() {
  if (document.body.dataset.sheetActionsBound === "1") {
    return;
  }
  document.body.dataset.sheetActionsBound = "1";

  const searchParams = new URLSearchParams(window.location.search);
  if (
    window.top === window.self &&
    searchParams.get("print") === "1" &&
    document.body.dataset.printTriggered !== "1"
  ) {
    document.body.dataset.printTriggered = "1";
    window.setTimeout(async () => {
      await waitForPrintAssets();
      window.print();
    }, 500);
  }

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-sheet-action")) {
      return;
    }

    if (event.defaultPrevented) {
      return;
    }

    event.preventDefault();

    // A slow response must not turn a double click into two mutations. This is
    // especially important for destructive actions whose second request would
    // otherwise fall through to the browser and display a 404 page.
    if (form.dataset.sheetActionPending === "1") {
      return;
    }
    form.dataset.sheetActionPending = "1";
    const isInventoryStorageAction = Boolean(
      form.closest("[data-inventory-row]")
      && form.querySelector("[name='inventory_container'], [name='stored']")
    );

    let submitter = null;
    let submitterWasDisabled = false;
    let nativeFallbackStarted = false;
    let removalSucceeded = false;

    try {
      submitter = event.submitter instanceof HTMLElement ? event.submitter : null;
      const formData = new FormData(form);
      if (
        submitter instanceof HTMLButtonElement ||
        submitter instanceof HTMLInputElement
      ) {
        const submitterName = submitter.getAttribute("name");
        if (submitterName) {
          formData.append(submitterName, submitter.value);
        }
        submitterWasDisabled = submitter.disabled;
        submitter.disabled = true;
      }
      if (form.hasAttribute("data-consumable") && !(await prepareConsumable(form, formData))) {
        return;
      }
      const response = await fetch(form.getAttribute("action"), {
        method: form.method || "POST",
        body: formData,
        headers: {
          "X-Requested-With": "XMLHttpRequest",
          Accept: "application/json",
        },
        credentials: "same-origin",
      });
      const payload = await response.json().catch(() => null);
      if (isInventoryStorageAction && (!response.ok || !payload?.ok)) {
        throw new Error(payload?.error || "Verschieben fehlgeschlagen. Bitte erneut versuchen.");
      }
      if (!response.ok) {
        if (form.hasAttribute("data-consumable")) {
          throw new Error(payload?.error || "Verbrauch fehlgeschlagen.");
        }
        if (form.hasAttribute("data-ajax-only")) {
          form.dispatchEvent(new CustomEvent("sheet:action-failed", { bubbles: true, detail: payload }));
          return;
        }
        throw new Error("sheet action failed");
      }
      if (!payload?.ok) {
        if (form.hasAttribute("data-ajax-only")) {
          form.dispatchEvent(new CustomEvent("sheet:action-failed", { bubbles: true, detail: payload }));
          return;
        }
        throw new Error("sheet action invalid");
      }
      removalSucceeded = Boolean(form.querySelector("[data-require-shift-delete]"));
      const previousMoney = form.querySelector(".wallet_delta_input") ? readWalletBalance() : null;
      if (Array.isArray(payload.partials) && payload.partials.length) {
        applySheetPartials(payload);
      }
      if (previousMoney !== null) {
        const newMoney = readWalletBalance();
        if (newMoney !== null) await animateMoneyBalance(previousMoney, newMoney);
      }
      if (payload.reputationPoints) {
        document.dispatchEvent(new CustomEvent("charsheet:reputation-points-updated", {
          detail: payload.reputationPoints,
        }));
      }
      updateLearningBudgetFromPayload(payload);
      updateCultistCorruptionFromPayload(payload);
      updateLearningFormFromPayload(payload);
      if (payload.experienceEffectUses) {
        document.querySelectorAll("[data-ep-counter]").forEach((counter) => {
          const used = payload.experienceEffectUses[counter.dataset.epCounter] ?? 0;
          counter.textContent = String(Math.max(0, Number(counter.dataset.epLimit) - used));
        });
      }
      if (payload?.learningFeedback?.level) {
        form.dispatchEvent(new CustomEvent("learn:applied", {
          detail: payload.learningFeedback,
        }));
        flashSheetFeedback(String(payload.learningFeedback.level));
      }
      if (Object.prototype.hasOwnProperty.call(payload, "openItemTransferCount")) {
        document.dispatchEvent(new CustomEvent("charsheet:item-transfer-count-updated", {
          detail: { count: payload.openItemTransferCount },
        }));
      }
      await refreshDeferredSheetPartials(payload);
      document.dispatchEvent(new Event("charsheet:action-saved"));
      if (form.hasAttribute("data-ajax-only")) {
        form.dispatchEvent(new CustomEvent("sheet:action-success", { bubbles: true, detail: payload }));
      }
      if (form.hasAttribute("data-reset-after-success")) {
        form.reset();
      }
    } catch (_error) {
      if (isInventoryStorageAction) {
        flashSheetFeedback("error");
        document.dispatchEvent(new CustomEvent("inventory:storage-failed", {
          detail: { error: _error.message || "Verschieben fehlgeschlagen. Bitte erneut versuchen." },
        }));
        return;
      }
      if (form.hasAttribute("data-consumable")) {
        flashSheetFeedback("error");
        window.alert(_error.message || "Verbrauch fehlgeschlagen.");
        return;
      }
      if (form.hasAttribute("data-ajax-only")) {
        form.dispatchEvent(new CustomEvent("sheet:action-failed", { bubbles: true, detail: null }));
        return;
      }
      nativeFallbackStarted = true;
      form.submit();
    } finally {
      if (!nativeFallbackStarted && !removalSucceeded) {
        delete form.dataset.sheetActionPending;
        if (
          (submitter instanceof HTMLButtonElement || submitter instanceof HTMLInputElement) &&
          submitter.isConnected
        ) {
          submitter.disabled = submitterWasDisabled;
        }
      }
    }
  });
}


