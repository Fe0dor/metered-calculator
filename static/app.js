const el = (id) => document.getElementById(id);
const walletKey = "metered-calculator.wallet";
const pendingKey = "metered-calculator.pending";
const paymentKey = "metered-calculator.payment";
const balanceSignal = "metered-calculator.balanceChanged";
let pending = JSON.parse(sessionStorage.getItem(pendingKey));
let token = pending?.token ?? localStorage.getItem(walletKey);
let payment = JSON.parse(sessionStorage.getItem(paymentKey));
let balance = null;
let balanceRequest = 0;
let confirmationTimer;
const cardFields = {
  "card-number": "6767 6767 6767 6767",
  "card-expiry": "12/99",
  "card-cvc": "123",
};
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
  el("open-payment").hidden = !token || !!pending || (balance !== 0 && payment?.token !== token);
  el("open-payment").disabled = busy;
  el("pay").disabled = busy;
  el("credit-package").disabled = busy || payment?.token === token && payment !== null;
  el("close-payment").disabled = busy;
  el("fill-card").disabled = busy;
  for (const id of Object.keys(cardFields)) el(id).disabled = busy;
  el("new").disabled = busy;
  el("new").hidden = !!pending || token !== null;
}

async function refreshBalance() {
  const wallet = token;
  const version = ++balanceRequest;
  const data = await request("/wallet");
  if (wallet === token && version === balanceRequest) {
    balance = data.balance;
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
      clearPayment();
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

function clearPayment() {
  sessionStorage.removeItem(paymentKey);
  payment = null;
}

el("open-payment").addEventListener("click", () => {
  el("payment-status").textContent = payment?.token === token
    ? "Ответ на предыдущее пополнение не получен. Повторите оплату."
    : "";
  if (payment?.token === token) {
    el("credit-package").value = String(payment.credits ?? 10);
  }
  el("payment").showModal();
});

el("fill-card").addEventListener("click", () => {
  for (const [id, value] of Object.entries(cardFields)) el(id).value = value;
});

el("close-payment").addEventListener("click", () => el("payment").close());
el("payment").addEventListener("cancel", (event) => {
  if (busy) event.preventDefault();
});
el("payment").addEventListener("close", () => el("payment-form").reset());

el("payment-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || !token) return;
  const credits = Number(el("credit-package").value);
  busy = true;
  el("payment-status").textContent = "";
  render();
  try {
    if (payment?.token !== token) {
      const attempt = { token, key: requestId(), credits };
      sessionStorage.setItem(paymentKey, JSON.stringify(attempt));
      payment = attempt;
    }
    const key = payment.key;
    const receipt = await request("/wallet/top-up", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": key },
      body: JSON.stringify({ credits: payment.credits ?? 10 }),
    });
    clearPayment();
    el("payment").close();
    el("status").textContent = `Начислено ${receipt.credits} кредитов.`;
    const confirmation = el("payment-confirmation");
    confirmation.hidden = false;
    clearTimeout(confirmationTimer);
    confirmationTimer = setTimeout(() => { confirmation.hidden = true; }, 3000);
    localStorage.setItem(balanceSignal, key);
    try {
      await refreshBalance();
    } catch {
      balance = null;
      el("status").textContent = "Пополнение принято. Обновите страницу, чтобы проверить баланс.";
    }
  } catch (error) {
    if ([400, 401, 409].includes(error.status)) clearPayment();
    if (error.status === 401) {
      if (localStorage.getItem(walletKey) === token) localStorage.removeItem(walletKey);
      token = null;
      balance = null;
    }
    if (error.status === 409) syncWallet();
    el("payment-status").textContent = error.status
      ? error.message
      : "Ответ не получен. Повторите оплату.";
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
