(function () {
  const form = document.getElementById("profile-form"), alertBox = document.getElementById("form-alert");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    form.querySelectorAll("[data-err]").forEach(x => (x.textContent = "")); clearAlert(alertBox);
    const btn = document.getElementById("save"); btn.disabled = true;
    try { const r = await api("/api/profile", { method: "POST", body: new FormData(form) }); location.href = r.redirect; return; }
    catch (err) {
      Object.entries(err.fields || {}).forEach(([k, m]) => { const s = form.querySelector(`[data-err="${k}"]`); if (s) s.textContent = m; });
      setAlert(alertBox, "error", err.message);
    }
    btn.disabled = false;
  });
})();
