// Shared helpers used by the logged-in pages.

// Close the mobile sidebar when tapping outside it.
document.addEventListener("click", e => {
  const sb = document.getElementById("sidebar");
  if (sb && sb.classList.contains("open") && !sb.contains(e.target) && !e.target.closest(".menu-toggle")) {
    sb.classList.remove("open");
  }
});

// JSON fetch helper. Redirects to the login page if the session has expired.
async function api(url, options = {}) {
  const opts = { headers: { "Content-Type": "application/json" }, ...options };
  if (opts.body && typeof opts.body !== "string" && !(opts.body instanceof FormData)) opts.body = JSON.stringify(opts.body);
  if (opts.body instanceof FormData) delete opts.headers;
  let res;
  try {
    res = await fetch(url, opts);
  } catch (e) {
    throw { message: "Could not reach the server. Is the Flask app still running?" };
  }
  if (res.status === 401) { window.location.href = "/login?next=" + encodeURIComponent(location.pathname); throw { message: "Please log in." }; }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw { message: data.error || "Request failed.", fields: data.fields };
  return data;
}

// Escape text before putting it into innerHTML.
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Validate a form of numeric inputs. Inputs carry data-min / data-max / data-label.
// Returns {ok, values}. Shows messages in the sibling .error-text element.
function validateNumericForm(form) {
  let ok = true;
  const values = {};
  form.querySelectorAll("input[data-key]").forEach(inp => {
    const key = inp.dataset.key;
    const label = inp.dataset.label;
    const min = parseFloat(inp.dataset.min), max = parseFloat(inp.dataset.max);
    const err = form.querySelector(`[data-err="${key}"]`);
    const raw = inp.value.trim();
    let msg = "";
    if (raw === "") msg = `${label} is required.`;
    else if (!/^-?\d+(\.\d+)?$/.test(raw)) msg = `${label} must be a number.`;
    else {
      const n = parseFloat(raw);
      if (n < min || n > max) msg = `${label} must be between ${min} and ${max}.`;
      else values[key] = n;
    }
    inp.classList.toggle("invalid", !!msg);
    if (err) err.textContent = msg;
    if (msg) ok = false;
  });
  return { ok, values };
}

function showServerFieldErrors(form, fields) {
  if (!fields) return;
  Object.entries(fields).forEach(([k, msg]) => {
    const inp = form.querySelector(`input[data-key="${k}"]`);
    const err = form.querySelector(`[data-err="${k}"]`);
    if (inp) inp.classList.add("invalid");
    if (err) err.textContent = msg;
  });
}

function setAlert(el, kind, msg) {
  el.className = `alert alert-${kind} show`;
  el.textContent = msg;
}
function clearAlert(el) { el.className = "alert"; el.textContent = ""; }

const STATUS_TEXT = { within: "Good level", below: "A bit low", above: "A bit high" };
const STATUS_TAG = { within: "ok", below: "warn", above: "bad" };

// ---- additions for the community upgrade
const ICON_URL = (document.querySelector('meta[name="icons-url"]') || {}).content || "/static/img/icons.svg";
function icon(name, cls = "") {
  return `<svg class="icon ${cls}" aria-hidden="true" focusable="false"><use href="${ICON_URL}#${name}"></use></svg>`;
}
let _toastTimer;
function toast(msg, isErr = false) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => (el.className = "toast"), 3800);
}
// Escape closes any open modal
document.addEventListener("keydown", e => { if (e.key === "Escape") document.querySelectorAll(".modal-back.open").forEach(m => m.classList.remove("open")); });
