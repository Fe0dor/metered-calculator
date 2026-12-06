const el = (id) => document.getElementById(id);
const walletKey = "metered-calculator.wallet";
const pendingKey = "metered-calculator.pending";
const balanceSignal = "metered-calculator.balanceChanged";
let pending = JSON.parse(sessionStorage.getItem(pendingKey));
let token = pending?.token ?? localStorage.getItem(walletKey);
let balance = null;
let busy = true;

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...options.headers,
    },
  });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error);
    error.status = response.status;
    throw error;
  }
  return data;
}

function render() {
  el("balance").textContent = balance === null ? "…" : balance + " кр.";
  el("submit").disabled = busy || (!pending && !(balance > 0));
  el("submit").textContent = pending ? "Повторить запрос" : "Рассчитать · 1 кредит";
  for (const id of ["left", "op", "right"]) el(id).disabled = !!pending;
  el("new").disabled = busy;
  el("new").hidden = !!pending || (token !== null && balance !== 0);
}

async function refreshBalance() {
  const wallet = token;
  const data = await request("/wallet");
  if (wallet === token) {
    // A wallet can only spend credits. An older response must not raise its balance.
    balance = balance === null ? data.balance : Math.min(balance, data.balance);
    render();
  }
}

async function openWallet() {
  const data = await request("/wallets", { method: "POST" });
  token = data.token;
  localStorage.setItem(walletKey, token);
  balance = data.balance;
  el("result").textContent = "—";
}

function clearPending() {
  sessionStorage.removeItem(pendingKey);
  pending = null;
}

async function initialize() {
  try {
    if (pending) {
      const body = JSON.parse(pending.body);
      el("left").value = body.left;
      el("right").value = body.right;
      el("op").value = body.operator;
      el("status").textContent = "Ответ на предыдущий расчёт не получен. Повторите запрос.";
    }
    if (token) await refreshBalance();
    else await openWallet();
  } catch (error) {
    if (error.status === 401) {
      if (localStorage.getItem(walletKey) === token) localStorage.removeItem(walletKey);
      clearPending();
      token = null;
    }
    el("status").textContent = error.message;
  } finally {
    busy = false;
    render();
  }
}

function requestId() {
  // getRandomValues also works when opening the demo over plain HTTP on a LAN.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

el("new").addEventListener("click", async () => {
  busy = true;
  render();
  try {
    await openWallet();
    el("status").textContent = "";
  } catch (error) {
    el("status").textContent = error.message;
  } finally {
    busy = false;
    render();
  }
});

el("calc").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (el("submit").disabled) return;
  busy = true;
  try {
    if (!pending) {
      const body = JSON.stringify({
        left: el("left").value.trim().replace(",", "."),
        right: el("right").value.trim().replace(",", "."),
        operator: el("op").value,
      });
      const attempt = { token, key: requestId(), body };
      sessionStorage.setItem(pendingKey, JSON.stringify(attempt));
      pending = attempt;
    }
    render();
    const receipt = await request("/calculate", {
      method: "POST",
      body: pending.body,
      headers: { "Content-Type": "application/json", "Idempotency-Key": pending.key },
    });
    const key = pending.key;
    clearPending();
    el("result").textContent = receipt.result;
    el("status").textContent = "Списан 1 кредит.";
    localStorage.setItem(balanceSignal, key);
    try {
      await refreshBalance();
    } catch {
      balance = null;
      el("status").textContent = "Расчёт оплачен. Обновите страницу, чтобы проверить баланс.";
    }
  } catch (error) {
    if ([400, 401, 402, 409].includes(error.status) && pending) {
      clearPending();
      if (error.status === 402) balance = 0;
    }
    el("status").textContent = error.message;
  } finally {
    busy = false;
    render();
  }
});

function syncWallet() {
  if (token) refreshBalance().catch((error) => { el("status").textContent = error.message; });
}

window.addEventListener("storage", (event) => {
  if (event.key === balanceSignal) syncWallet();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") syncWallet();
});

initialize();
