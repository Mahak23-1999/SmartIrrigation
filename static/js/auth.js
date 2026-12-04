// Login / registration form logic (validation + calls to the Flask API)
(function () {
  const form = document.getElementById("auth-form");
  const alertBox = document.getElementById("auth-alert");
  const tabs = document.querySelectorAll(".tabs button");
  const title = document.getElementById("auth-title");
  const sub = document.getElementById("auth-sub");
  const submit = document.getElementById("submit");
  const nameField = document.getElementById("name-field");
  const pwHint = document.getElementById("pw-hint");
  const pw = document.getElementById("password");
  let mode = "login";

  const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  const USER = /^[a-zA-Z0-9_.-]{3,30}$/;

  function setMode(m) {
    mode = m;
    tabs.forEach(t => t.classList.toggle("active", t.dataset.mode === m));
    const reg = m === "register";
    nameField.style.display = reg ? "" : "none";
    pwHint.style.display = reg ? "" : "none";
    pw.autocomplete = reg ? "new-password" : "current-password";
    document.getElementById("loc-fields").style.display = reg ? "" : "none";
    title.textContent = reg ? "Create your account" : "Welcome back";
    sub.textContent = reg ? "Register to monitor your farm and join the farmers' community." : "Log in to your dashboard and the farmers' community.";
    submit.textContent = reg ? "Create account" : "Log in";
    clearErrors();
  }
  tabs.forEach(t => t.addEventListener("click", () => setMode(t.dataset.mode)));

  document.getElementById("eye").addEventListener("click", e => {
    const show = pw.type === "password";
    pw.type = show ? "text" : "password";
    e.currentTarget.innerHTML = icon(show ? "eye-off" : "eye");
    e.currentTarget.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });

  function clearErrors() {
    alertBox.classList.remove("show");
    document.querySelectorAll("[data-err]").forEach(el => (el.textContent = ""));
    document.querySelectorAll(".input").forEach(el => el.classList.remove("invalid"));
  }
  function fieldError(id, msg) {
    const input = document.getElementById(id);
    const slot = document.querySelector(`[data-err="${id}"]`);
    if (input) input.classList.add("invalid");
    if (slot) slot.textContent = msg;
  }
  function showAlert(msg) {
    alertBox.textContent = msg;
    alertBox.classList.add("show");
  }

  function validate(values) {
    let ok = true;
    if (mode === "register" && values.name.trim().length < 2) { fieldError("name", "Please enter your name."); ok = false; }
    const id = values.identifier.trim();
    if (!id) { fieldError("identifier", "Enter your email or username."); ok = false; }
    else if (mode === "register" && !(EMAIL.test(id) || USER.test(id))) {
      fieldError("identifier", "Use a valid email, or a 3-30 character username (letters, numbers, . _ -)."); ok = false;
    }
    if (!values.password) { fieldError("password", "Enter your password."); ok = false; }
    else if (mode === "register") {
      if (values.password.length < 8) { fieldError("password", "Password must be at least 8 characters."); ok = false; }
      else if (/^\d+$/.test(values.password) || /^[A-Za-z]+$/.test(values.password)) {
        fieldError("password", "Use a mix of letters and numbers."); ok = false;
      }
    }
    return ok;
  }

  form.addEventListener("submit", async e => {
    e.preventDefault();
    clearErrors();
    const values = {
      name: document.getElementById("name").value,
      identifier: document.getElementById("identifier").value,
      password: pw.value,
      state: document.getElementById("state").value,
      district: document.getElementById("district").value,
    };
    if (!validate(values)) return;

    submit.disabled = true;
    const original = submit.textContent;
    submit.innerHTML = '<span class="spinner"></span> Please wait';
    try {
      const res = await fetch(mode === "register" ? "/api/register" : "/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...values, next: document.getElementById("next").value }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (data.fields) Object.entries(data.fields).forEach(([k, v]) => fieldError(k, v));
        showAlert(data.error || "Something went wrong. Please try again.");
      } else {
        window.location.href = data.redirect || "/dashboard";
        return;
      }
    } catch (err) {
      showAlert("Could not reach the server. Is the Flask app still running?");
    }
    submit.disabled = false;
    submit.textContent = original;
  });
})();
