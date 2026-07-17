const form = document.querySelector("#inventoryForm");
const saveButton = form.querySelector('button[type="submit"]');
const branch = document.querySelector("#branch");
const search = document.querySelector("#search");
const results = document.querySelector("#results");
const selectedBox = document.querySelector("#selectedItem");
const unitHelp = document.querySelector("#unitHelp");
const quantity = document.querySelector("#quantity");
const mathKeypad = document.querySelector("#mathKeypad");
const note = document.querySelector("#note");
const expiry = document.querySelector("#expiry");
const quickDates = document.querySelector("#quickDates");
const quantityTotal = document.querySelector("#quantityTotal");
const expressionStrip = document.querySelector("#expressionStrip");
const savedExpressionText = document.querySelector("#savedExpressionText");
const useTotalBtn = document.querySelector("#useTotalBtn");
const syncState = document.querySelector("#syncState");
const sessionId = document.querySelector("#sessionId");
const sessionName = document.querySelector("#sessionName");
const sessionMeta = document.querySelector("#sessionMeta");
const startSessionBtn = document.querySelector("#startSessionBtn");
const closeSessionBtn = document.querySelector("#closeSessionBtn");
const activeExportForm = document.querySelector("#activeExportForm");
const activeExportBranch = document.querySelector("#activeExportBranch");
const activeExportSession = document.querySelector("#activeExportSession");
const exportActiveBtn = document.querySelector("#exportActiveBtn");
const progressText = document.querySelector("#progressText");
const countedPill = document.querySelector("#countedPill");
const uncountedPill = document.querySelector("#uncountedPill");
const countedView = document.querySelector("#countedView");
const prevCounted = document.querySelector("#prevCounted");
const nextCounted = document.querySelector("#nextCounted");
const countedPageInfo = document.querySelector("#countedPageInfo");
const addItemModal = document.querySelector("#addItemModal");
const addItemForm = document.querySelector("#addItemForm");
const closeAddItem = document.querySelector("#closeAddItem");
const startCountModal = document.querySelector("#startCountModal");
const startCountForm = document.querySelector("#startCountForm");
const startCountName = document.querySelector("#startCountName");
const startCountDate = document.querySelector("#startCountDate");
const closeStartCount = document.querySelector("#closeStartCount");
const cancelStartCount = document.querySelector("#cancelStartCount");
const confirmModal = document.querySelector("#confirmModal");
const confirmForm = document.querySelector("#confirmForm");
const confirmTitle = document.querySelector("#confirmTitle");
const confirmText = document.querySelector("#confirmText");
const closeConfirm = document.querySelector("#closeConfirm");
const confirmCancel = document.querySelector("#confirmCancel");

let selectedItem = null;
let timer = null;
let searchRequestId = 0;
let itemStateRequestId = 0;
let itemStateController = null;
let statusRequestId = 0;
let sessionStartPromise = null;
const canChooseBranch = branch.dataset.canChoose === "true";
let countedPage = 1;
let countedTotalPages = 1;
let statusLoaded = false;
const OFFLINE_ITEMS_KEY = "inventory-offline-items-v1";
const DRAFT_PREFIX = "inventory-draft-v1";

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 12000) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, { ...options, signal: controller.signal, cache: "no-store" });
    if (response.status === 401) {
      window.location.assign("/login");
      throw new ApiError("Session expired", 401);
    }
    return response;
  } finally {
    clearTimeout(timeout);
  }
}

async function responseError(response, fallback) {
  try {
    const data = await response.json();
    return data.detail || fallback;
  } catch {
    return fallback;
  }
}

function activeBranch() {
  return branch.value || branch.querySelector("option:checked")?.value;
}

function setStatus(text) {
  syncState.textContent = text;
}

function currentDraftKey() {
  return `${DRAFT_PREFIX}:${activeBranch()}:${sessionId.value || "no-session"}`;
}

function saveDraft() {
  if (!sessionId.value) return;
  const hasData = selectedItem || search.value || quantity.value || note.value || expiry.value;
  if (!hasData) return;
  localStorage.setItem(currentDraftKey(), JSON.stringify({
    selectedItem,
    search: search.value,
    quantity: quantity.value,
    note: note.value,
    expiry: expiry.value,
    savedAt: new Date().toISOString(),
  }));
}

function removeDraft() {
  localStorage.removeItem(currentDraftKey());
}

function restoreDraft() {
  if (!sessionId.value) return;
  const raw = localStorage.getItem(currentDraftKey());
  if (!raw) return;
  try {
    const draft = JSON.parse(raw);
    if (draft.selectedItem) {
      selectedItem = draft.selectedItem;
      search.value = draft.search || `${selectedItem.code} - ${selectedItem.item_name}`;
      results.hidden = true;
      selectedBox.innerHTML = `<strong>${selectedItem.item_name}</strong><br>Code: ${selectedItem.code} | ${selectedItem.category || "-"} | ${selectedItem.unit || "-"} | ${selectedItem.description || "-"} | Ratio: ${selectedItem.ratio}`;
      unitHelp.innerHTML = `<strong>Conversion</strong>: 1 ${selectedItem.unit || "unit"} = ${selectedItem.ratio} system quantity. Description: ${selectedItem.description || "not set"}.`;
    } else {
      search.value = draft.search || "";
    }
    quantity.value = draft.quantity || "";
    note.value = draft.note || "";
    expiry.value = draft.expiry || "";
    updateComputed();
    setStatus("Draft restored");
    removeDraft();
  } catch {
    removeDraft();
  }
}

function getOfflineItems() {
  try {
    return JSON.parse(localStorage.getItem(OFFLINE_ITEMS_KEY) || "[]");
  } catch {
    return [];
  }
}

function offlineSearch(term) {
  const q = term.trim().toLowerCase();
  if (!q) return [];
  return getOfflineItems()
    .filter(item =>
      String(item.code || "").toLowerCase().includes(q) ||
      String(item.item_name || "").toLowerCase().includes(q) ||
      String(item.category || "").toLowerCase().includes(q)
    )
    .slice(0, 12);
}

async function cacheItemsForOffline() {
  try {
    const res = await fetch("/api/items/offline");
    if (!res.ok) return;
    const data = await res.json();
    localStorage.setItem(OFFLINE_ITEMS_KEY, JSON.stringify(data.items || []));
  } catch {
    // Offline cache will be used if it already exists.
  }
}

function fmtDate(date) {
  return date.toISOString().slice(0, 10);
}

function todayLocal() {
  const date = new Date();
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 10);
}

function baseExpiryDate() {
  if (expiry.value) {
    const parsed = new Date(`${expiry.value}T00:00:00`);
    if (!Number.isNaN(parsed.getTime())) return parsed;
  }
  return new Date();
}

function addMonths(months) {
  const d = baseExpiryDate();
  d.setMonth(d.getMonth() + months);
  return fmtDate(d);
}

function addYears(years) {
  const d = baseExpiryDate();
  d.setFullYear(d.getFullYear() + years);
  return fmtDate(d);
}

function evaluateQuantityExpression(value) {
  const text = String(value || "").trim();
  if (!text) return 0;
  if (!/^[0-9+\-*/().\s]+$/.test(text)) throw new Error("invalid quantity");
  const result = Function(`"use strict"; return (${text});`)();
  if (!Number.isFinite(result)) throw new Error("invalid quantity");
  return result;
}

function updateComputed() {
  try {
    const qty = evaluateQuantityExpression(quantity.value);
    quantityTotal.textContent = qty.toLocaleString("en-US", { maximumFractionDigits: 4 });
  } catch {
    quantityTotal.textContent = "Invalid";
  }
}

function setSavedExpression(expression) {
  const text = String(expression || "").trim();
  if (!text || text === String(quantity.value || "").trim()) {
    expressionStrip.hidden = true;
    savedExpressionText.textContent = "";
    return;
  }
  savedExpressionText.textContent = text;
  expressionStrip.hidden = false;
}

async function loadExistingItemState(item) {
  if (!sessionId.value) return;
  const requestId = ++itemStateRequestId;
  itemStateController?.abort();
  itemStateController = new AbortController();
  const initialValues = [quantity.value, note.value, expiry.value];
  const url = `/api/inventory/item-state?branch_id=${encodeURIComponent(activeBranch())}&session_id=${encodeURIComponent(sessionId.value)}&item_code=${encodeURIComponent(item.code)}`;
  let data = null;
  try {
    const res = await fetch(url, { signal: itemStateController.signal, cache: "no-store" });
    if (!res.ok) return;
    data = await res.json();
  } catch (error) {
    if (error.name === "AbortError") return;
    saveDraft();
    setStatus("Offline");
    return;
  }
  if (requestId !== itemStateRequestId || selectedItem?.code !== item.code) return;
  const userHasEdited = [quantity.value, note.value, expiry.value]
    .some((value, index) => value !== initialValues[index]);
  if (userHasEdited) {
    setStatus("Ready");
    return;
  }
  if (!data.counted || !data.entry) {
    quantity.value = "";
    note.value = "";
    expiry.value = "";
    setStatus("New item in this count");
    setSavedExpression("");
    updateComputed();
    return;
  }
  quantity.value = data.entry.quantity_expression || data.entry.last_quantity || "";
  note.value = data.entry.note || "";
  expiry.value = data.entry.expiration_date || "";
  setSavedExpression(data.entry.quantity_expression);
  setStatus("Loaded previous quantity");
  updateComputed();
  saveDraft();
}

function selectItem(item) {
  itemStateController?.abort();
  selectedItem = item;
  search.value = `${item.code} - ${item.item_name}`;
  results.hidden = true;
  selectedBox.innerHTML = `<strong>${item.item_name}</strong><br>Code: ${item.code} | ${item.category || "-"} | ${item.unit || "-"} | ${item.description || "-"} | Ratio: ${item.ratio}`;
  selectedBox.classList.remove("muted");
  unitHelp.innerHTML = `<strong>Conversion</strong>: 1 ${item.unit || "unit"} = ${item.ratio} system quantity. Description: ${item.description || "not set"}.`;
  quantity.value = "";
  note.value = "";
  expiry.value = "";
  setSavedExpression("");
  quantity.focus();
  updateComputed();
  saveDraft();
  loadExistingItemState(item);
}

function clearSelectedItem() {
  itemStateRequestId += 1;
  itemStateController?.abort();
  selectedItem = null;
  search.value = "";
  results.innerHTML = "";
  results.hidden = true;
  selectedBox.textContent = "No item selected yet";
  selectedBox.classList.add("muted");
  unitHelp.textContent = "Select an item to see unit, description, and ratio conversion.";
  quantity.value = "";
  note.value = "";
  expiry.value = "";
  quickDates.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  setSavedExpression("");
  updateComputed();
}

function openAddItemModal(prefill = "") {
  addItemForm.reset();
  addItemForm.elements.ratio.value = "1";
  if (/^\d+$/.test(prefill.trim())) {
    addItemForm.elements.code.value = prefill.trim();
  } else {
    addItemForm.elements.item_name.value = prefill.trim();
  }
  addItemModal.hidden = false;
  if (addItemForm.elements.code.value) {
    addItemForm.elements.item_name.focus();
  } else {
    addItemForm.elements.item_name.focus();
  }
}

function closeAddItemModal() {
  addItemModal.hidden = true;
}

function openStartCountModal() {
  startCountForm.reset();
  startCountName.value = `Count ${new Date().toLocaleString()}`;
  startCountDate.value = todayLocal();
  startCountModal.hidden = false;
  startCountName.focus();
  startCountName.select();
}

function closeStartCountModal() {
  startCountModal.hidden = true;
}

function askConfirm({ title = "Confirm", text = "Are you sure?", okText = "OK" } = {}) {
  confirmTitle.textContent = title;
  confirmText.textContent = text;
  confirmForm.querySelector("#confirmOk").textContent = okText;
  confirmModal.hidden = false;
  return new Promise(resolve => {
    const finish = value => {
      confirmModal.hidden = true;
      confirmForm.removeEventListener("submit", onSubmit);
      confirmCancel.removeEventListener("click", onCancel);
      closeConfirm.removeEventListener("click", onCancel);
      confirmModal.removeEventListener("click", onBackdrop);
      resolve(value);
    };
    const onSubmit = event => {
      event.preventDefault();
      finish(true);
    };
    const onCancel = () => finish(false);
    const onBackdrop = event => {
      if (event.target === confirmModal) finish(false);
    };
    confirmForm.addEventListener("submit", onSubmit);
    confirmCancel.addEventListener("click", onCancel);
    closeConfirm.addEventListener("click", onCancel);
    confirmModal.addEventListener("click", onBackdrop);
  });
}

async function doSearch() {
  const q = search.value.trim();
  const requestId = ++searchRequestId;
  if (!q) {
    results.hidden = true;
    clearSelectedItem();
    return;
  }
  if (selectedItem && q !== `${selectedItem.code} - ${selectedItem.item_name}`) {
    selectedItem = null;
    selectedBox.textContent = "No item selected yet";
    unitHelp.textContent = "Select an item to see unit, description, and ratio conversion.";
    setSavedExpression("");
  }
  let data = null;
  try {
    const res = await fetchWithTimeout(`/api/items/search?q=${encodeURIComponent(q)}`, {}, 8000);
    if (!res.ok) throw new Error("search failed");
    data = await res.json();
  } catch {
    data = { items: offlineSearch(q), can_add_items: false };
    setStatus(data.items.length ? "Offline search" : "Offline");
  }
  if (requestId !== searchRequestId || search.value.trim() !== q) return;
  results.innerHTML = "";
  for (const item of data.items) {
    const row = document.createElement("div");
    row.className = "result-row";
    row.tabIndex = 0;
    row.innerHTML = `<strong>${item.item_name}</strong><small>${item.code} | ${item.category || ""} | ${item.unit || ""} | Ratio ${item.ratio}</small>`;
    row.addEventListener("click", () => selectItem(item));
    row.addEventListener("keydown", event => {
      if (event.key === "Enter") selectItem(item);
    });
    results.appendChild(row);
  }
  if (!data.items.length && data.can_add_items) {
    const addRow = document.createElement("button");
    addRow.type = "button";
    addRow.className = "result-row";
    addRow.innerHTML = `<strong>+ Add New Item</strong><small>${q}</small>`;
    addRow.addEventListener("click", () => openAddItemModal(q));
    results.appendChild(addRow);
  }
  results.hidden = results.children.length === 0;
}

search.addEventListener("input", () => {
  saveDraft();
  clearTimeout(timer);
  timer = setTimeout(doSearch, 300);
});

useTotalBtn.addEventListener("click", () => {
  quantity.value = evaluateQuantityExpression(quantity.value || savedExpressionText.textContent);
  setSavedExpression("");
  updateComputed();
  quantity.focus();
});

closeAddItem.addEventListener("click", closeAddItemModal);
addItemModal.addEventListener("click", event => {
  if (event.target === addItemModal) closeAddItemModal();
});
closeStartCount.addEventListener("click", closeStartCountModal);
cancelStartCount.addEventListener("click", closeStartCountModal);
startCountModal.addEventListener("click", event => {
  if (event.target === startCountModal) closeStartCountModal();
});
addItemForm.addEventListener("submit", async event => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(addItemForm).entries());
  try {
    const res = await fetchWithTimeout("/api/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      setStatus(await responseError(res, "Could not add item"));
      return;
    }
    const data = await res.json();
    closeAddItemModal();
    selectItem(data.item);
    setStatus("Item added");
  } catch {
    setStatus("Connection timed out - try again");
  }
});

quantity.addEventListener("input", updateComputed);
quantity.addEventListener("input", saveDraft);
mathKeypad?.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button) return;

  const start = quantity.selectionStart ?? quantity.value.length;
  const end = quantity.selectionEnd ?? start;
  const action = button.dataset.qtyAction;
  const key = button.dataset.qtyKey;

  if (action === "clear") {
    quantity.value = "";
  } else if (action === "backspace") {
    if (start !== end) {
      quantity.setRangeText("", start, end, "end");
    } else if (start > 0) {
      quantity.setRangeText("", start - 1, start, "end");
    }
  } else if (key) {
    quantity.setRangeText(key, start, end, "end");
  }

  quantity.dispatchEvent(new Event("input", { bubbles: true }));
  quantity.focus({ preventScroll: true });
});
quantity.addEventListener("keydown", event => {
  if (event.key === "Enter") {
    event.preventDefault();
    note.focus();
  }
});
note.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    expiry.focus();
  }
});
note.addEventListener("input", saveDraft);

quickDates.addEventListener("click", event => {
  const btn = event.target.closest("button");
  if (!btn) return;
  quickDates.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  if (btn.dataset.offset === "none") expiry.value = "";
  if (btn.dataset.months) expiry.value = addMonths(Number(btn.dataset.months));
  if (btn.dataset.years) expiry.value = addYears(Number(btn.dataset.years));
  saveDraft();
});

expiry.addEventListener("input", () => {
  quickDates.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  saveDraft();
});

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open("inventory-count", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("pending", { keyPath: "id", autoIncrement: true });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function cachePending(payload) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("pending", "readwrite");
    tx.objectStore("pending").add(payload);
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
  });
}

async function pendingRows() {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("pending", "readonly");
    const req = tx.objectStore("pending").getAll();
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function removePending(id) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("pending", "readwrite");
    tx.objectStore("pending").delete(id);
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
  });
}

async function sendPayload(payload) {
  const { id, ...body } = payload;
  const res = await fetchWithTimeout("/api/inventory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError(await responseError(res, "Save failed"), res.status);
}

async function syncPending() {
  if (!navigator.onLine) return;
  const rows = await pendingRows();
  if (!rows.length) {
    setStatus("Synced");
    return;
  }
  setStatus(`Syncing ${rows.length}`);
  for (const row of rows) {
    await sendPayload(row);
    await removePending(row.id);
  }
  setStatus("Synced");
  if (statusLoaded) loadStatus();
}

function listEmpty(text) {
  return `<div class="mini-row muted">${text}</div>`;
}

function showActiveSession(session) {
  sessionId.value = session.id;
  sessionName.textContent = session.name;
  sessionMeta.textContent = `Session #${session.id} | ${session.count_date || ""}`;
  form.classList.remove("disabled-panel");
  startSessionBtn.hidden = true;
  closeSessionBtn.hidden = false;
  activeExportForm.hidden = false;
  activeExportBranch.value = activeBranch();
  activeExportSession.value = session.id;
  exportActiveBtn.textContent = "Export Excel";
  branch.disabled = true;
}

function showClosedSession() {
  sessionId.value = "";
  sessionName.textContent = "No open count";
  sessionMeta.textContent = "Count ended successfully";
  form.classList.add("disabled-panel");
  startSessionBtn.hidden = false;
  closeSessionBtn.hidden = true;
  branch.disabled = !canChooseBranch;
}

function showStartingSession(name, countDate) {
  sessionId.value = "pending";
  sessionName.textContent = name;
  sessionMeta.textContent = `Starting | ${countDate}`;
  form.classList.remove("disabled-panel");
  startSessionBtn.hidden = true;
  closeSessionBtn.hidden = false;
  activeExportForm.hidden = true;
  branch.disabled = true;
}

function showSavedItemImmediately(item, payload, evaluatedQuantity) {
  let previousRow = null;
  for (const oldRow of countedView.querySelectorAll("[data-code]")) {
    if (oldRow.dataset.code === String(item.code)) {
      previousRow = oldRow;
      oldRow.remove();
    }
  }
  countedView.querySelectorAll(".muted").forEach(row => row.remove());
  const row = document.createElement("button");
  row.className = "mini-row mini-action";
  row.type = "button";
  row.dataset.code = item.code;
  const name = document.createElement("strong");
  name.textContent = item.item_name;
  const details = document.createElement("span");
  details.textContent = `${item.code} | Qty ${evaluatedQuantity ?? "-"} | Exp ${payload.expiration_date || "No Expiry"}`;
  row.append(name, details);
  row.classList.add("pending-save");
  countedView.prepend(row);
  return { row, previousRow };
}

function finishOptimisticSave(optimistic) {
  optimistic.row.classList.remove("pending-save");
}

function rollbackOptimisticSave(optimistic) {
  optimistic.row.remove();
  if (optimistic.previousRow) countedView.prepend(optimistic.previousRow);
  if (!countedView.children.length) {
    countedView.innerHTML = listEmpty("No counted items yet.");
  }
}

function renderStatus(data) {
  if (!data.active_session) {
    sessionId.value = "";
    sessionName.textContent = "No open count";
    sessionMeta.textContent = data.last_closed_session
      ? `Last closed: ${data.last_closed_session.name} | ${data.last_closed_session.count_date || ""}`
      : "Start a count before saving items";
    form.classList.add("disabled-panel");
    startSessionBtn.hidden = false;
    closeSessionBtn.hidden = true;
    if (data.last_closed_session) {
      activeExportForm.hidden = false;
      activeExportBranch.value = activeBranch();
      activeExportSession.value = data.last_closed_session.id;
      exportActiveBtn.textContent = "Export Last Count";
    } else {
      activeExportForm.hidden = true;
      activeExportSession.value = "";
    }
    branch.disabled = !canChooseBranch;
  } else {
    sessionId.value = data.active_session.id;
    sessionName.textContent = data.active_session.name;
    sessionMeta.textContent = `Session #${data.active_session.id} | ${data.active_session.count_date || ""}`;
    form.classList.remove("disabled-panel");
    startSessionBtn.hidden = true;
    closeSessionBtn.hidden = false;
    activeExportForm.hidden = false;
    activeExportBranch.value = activeBranch();
    activeExportSession.value = data.active_session.id;
    exportActiveBtn.textContent = "Export Excel";
    branch.disabled = true;
  }
  progressText.textContent = `${data.counted_total} of ${data.total_items}`;
  countedPill.textContent = `Counted ${data.counted_total}`;
  uncountedPill.textContent = `Not counted ${data.uncounted_total}`;
  if (data.active_session) {
    loadCountedPage(1);
  } else {
    renderCountedItems({ items: [], page: 1, total_pages: 1, total: 0 });
  }
  if (!statusLoaded) {
    statusLoaded = true;
    restoreDraft();
  }
}

async function loadStatus() {
  const requestId = ++statusRequestId;
  try {
    const res = await fetchWithTimeout(`/api/inventory/status?branch_id=${encodeURIComponent(activeBranch())}`);
    if (!res.ok) throw new ApiError(await responseError(res, "Could not load count"), res.status);
    const data = await res.json();
    if (requestId === statusRequestId) renderStatus(data);
  } catch (error) {
    if (requestId === statusRequestId) setStatus(error.message || "Offline");
    if (!statusLoaded) {
      statusLoaded = true;
      restoreDraft();
    }
  }
}

function renderCountedItems(data) {
  countedPage = data.page || 1;
  countedTotalPages = data.total_pages || 1;
  countedPageInfo.textContent = `Page ${countedPage} / ${countedTotalPages}`;
  prevCounted.disabled = countedPage <= 1;
  nextCounted.disabled = countedPage >= countedTotalPages;
  countedView.innerHTML = data.items.length
    ? data.items.map(row => `
      <button class="mini-row mini-action" type="button" data-code="${row.code}">
        <strong>${row.item_name}</strong>
        <span>${row.code} | Qty ${row.last_quantity ?? "-"} | Exp ${row.expiration_date || "No Expiry"}</span>
      </button>
    `).join("")
    : listEmpty("No counted items yet.");
}

async function loadCountedPage(page = countedPage) {
  if (!sessionId.value) {
    renderCountedItems({ items: [], page: 1, total_pages: 1, total: 0 });
    return;
  }
  const url = `/api/inventory/counted?branch_id=${encodeURIComponent(activeBranch())}&session_id=${encodeURIComponent(sessionId.value)}&page=${encodeURIComponent(page)}&page_size=20`;
  try {
    const res = await fetchWithTimeout(url);
    if (!res.ok) return;
    renderCountedItems(await res.json());
  } catch {
    setStatus("Could not refresh counted items");
  }
}

countedView.addEventListener("click", event => {
  const row = event.target.closest("[data-code]");
  if (!row) return;
  search.value = row.dataset.code || "";
  doSearch();
  search.focus();
});

prevCounted.addEventListener("click", () => loadCountedPage(countedPage - 1));
nextCounted.addEventListener("click", () => loadCountedPage(countedPage + 1));

startSessionBtn.addEventListener("click", async () => {
  openStartCountModal();
});

startCountForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (sessionStartPromise) return;
  const name = startCountName.value.trim();
  const countDate = startCountDate.value || todayLocal();
  const submitButton = startCountForm.querySelector('[type="submit"]');
  submitButton.disabled = true;
  closeStartCountModal();
  statusRequestId += 1;
  showStartingSession(name, countDate);
  setStatus("Count started");
  sessionStartPromise = (async () => {
    const res = await fetchWithTimeout("/api/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ branch_id: activeBranch(), name, count_date: countDate }),
    });
    if (!res.ok) throw new ApiError(await responseError(res, "Could not start count"), res.status);
    const data = await res.json();
    showActiveSession(data.session);
    countedPage = 1;
    loadStatus();
    return data.session;
  })();
  try {
    await sessionStartPromise;
    setStatus("Count started");
  } catch (error) {
    showClosedSession();
    startCountModal.hidden = false;
    setStatus(error.message || "Connection timed out - try again");
  } finally {
    sessionStartPromise = null;
    submitButton.disabled = false;
  }
});

closeSessionBtn.addEventListener("click", async () => {
  if (!sessionId.value) return;
  const confirmed = await askConfirm({
    title: "End Count",
    text: "End this count? You can still export it from History.",
    okText: "End Count",
  });
  if (!confirmed) return;
  const previousSession = {
    id: sessionId.value,
    name: sessionName.textContent,
    count_date: sessionMeta.textContent.split("|").slice(1).join("|").trim(),
  };
  showClosedSession();
  setStatus("Count ended");
  try {
    const res = await fetchWithTimeout("/api/sessions/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ branch_id: activeBranch(), session_id: Number(previousSession.id) }),
    });
    if (!res.ok) {
      throw new ApiError(await responseError(res, "Could not end count"), res.status);
    }
    setStatus("Count ended");
    countedPage = 1;
    loadStatus();
  } catch (error) {
    showActiveSession(previousSession);
    setStatus(error.message || "Connection timed out");
  }
});

branch.addEventListener("change", () => {
  if (!branch.disabled) loadStatus();
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (sessionStartPromise) {
    setStatus("Preparing count...");
    try {
      await sessionStartPromise;
    } catch {
      setStatus("Could not start count");
      return;
    }
  }
  if (!sessionId.value) {
    setStatus("Start count first");
    return;
  }
  if (!selectedItem) {
    setStatus("Choose item first");
    search.focus();
    return;
  }
  let evaluatedQuantity = null;
  try {
    evaluatedQuantity = quantity.value ? evaluateQuantityExpression(quantity.value) : null;
  } catch {
    setStatus("Quantity invalid");
    quantity.focus();
    return;
  }
  const payload = {
    session_id: Number(sessionId.value || 0),
    branch_id: activeBranch(),
    item_code: selectedItem.code,
    last_quantity: evaluatedQuantity,
    last_quantity_expression: quantity.value,
    note: note.value,
    expiration_date: expiry.value || null,
    saved_at_client: new Date().toISOString(),
  };
  const itemBeingSaved = { ...selectedItem };
  const draftBeingSaved = {
    quantity: quantity.value,
    note: note.value,
    expiry: expiry.value,
  };
  const optimistic = showSavedItemImmediately(itemBeingSaved, payload, evaluatedQuantity);
  quantity.value = "";
  note.value = "";
  expiry.value = "";
  removeDraft();
  clearSelectedItem();
  search.scrollIntoView({ behavior: "smooth", block: "center" });
  search.focus();
  countedPage = 1;
  setStatus("Saved");
  saveButton.disabled = true;
  saveButton.textContent = "Saved ✓";
  try {
    await sendPayload(payload);
    setStatus("Saved");
    finishOptimisticSave(optimistic);
    loadStatus();
  } catch (error) {
    if (error instanceof ApiError && error.status < 500) {
      rollbackOptimisticSave(optimistic);
      selectItem(itemBeingSaved);
      quantity.value = draftBeingSaved.quantity;
      note.value = draftBeingSaved.note;
      expiry.value = draftBeingSaved.expiry;
      updateComputed();
      saveDraft();
      setStatus(error.message);
      return;
    }
    try {
      await cachePending(payload);
      finishOptimisticSave(optimistic);
      setStatus("Saved offline - will sync automatically");
    } catch {
      rollbackOptimisticSave(optimistic);
      selectItem(itemBeingSaved);
      quantity.value = draftBeingSaved.quantity;
      note.value = draftBeingSaved.note;
      expiry.value = draftBeingSaved.expiry;
      updateComputed();
      saveDraft();
      setStatus("Could not save; your entry is still on screen");
    }
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = "Save";
  }
});

window.addEventListener("online", syncPending);
window.addEventListener("focus", () => {
  syncPending().catch(() => setStatus("Offline"));
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) syncPending().catch(() => setStatus("Offline"));
});
window.addEventListener("beforeunload", saveDraft);
setInterval(() => {
  syncPending().catch(() => {});
}, 30000);
cacheItemsForOffline();
syncPending().catch(() => setStatus("Offline"));
loadStatus();
