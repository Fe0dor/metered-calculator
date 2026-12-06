const el = (id) => document.getElementById(id);
const walletKey = "metered-calculator.wallet";
let token = localStorage.getItem(walletKey);
let balance = 0;
let pending = null;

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

function updateBalance(value) {
  balance = value;
  el("balance").textContent = String(value) + " кр.";
  el("submit").disabled = value < 1;
  el("new").hidden = value > 0;
}

async function openWallet() {
  const data = await request("/wallets", { method: "POST" });
  token = data.token;
  localStorage.setItem(walletKey, token);
  pending = null;
  el("result").textContent = "—";
  updateBalance(data.balance);
}

async function initialize() {
  el("new").disabled = true;
  el("status").textContent = "";
  try {
    if (token) {
      updateBalance((await request("/wallet")).balance);
    } else {
      await openWallet();
    }
  } catch (error) {
    if (error.status === 401) {
      localStorage.removeItem(walletKey);
      token = null;
    }
    el("status").textContent = error.message;
    el("new").hidden = !!token;
  } finally {
    el("new").disabled = false;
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
  el("new").disabled = true;
  try {
    await openWallet();
    el("status").textContent = "";
  } catch (error) {
    el("status").textContent = error.message;
  } finally {
    el("new").disabled = false;
  }
});

el("calc").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (el("submit").disabled) return;
  el("submit").disabled = true;
  const body = JSON.stringify({
    left: el("left").value.trim().replace(",", "."),
    right: el("right").value.trim().replace(",", "."),
    operator: el("op").value,
  });
  if (!pending || pending.body !== body) pending = { body, key: requestId() };
  try {
    const data = await request("/calculate", {
      method: "POST",
      body,
      headers: { "Content-Type": "application/json", "Idempotency-Key": pending.key },
    });
    pending = null;
    el("result").textContent = data.result;
    updateBalance(data.balance);
    el("status").textContent = "Списан 1 кредит.";
  } catch (error) {
    el("status").textContent = error.message;
    if (error.status === 402) updateBalance(0);
  } finally {
    el("submit").disabled = balance < 1;
  }
});

initialize();
