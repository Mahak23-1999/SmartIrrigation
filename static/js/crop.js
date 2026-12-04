// Crop recommendation page
(function () {
  const $ = id => document.getElementById(id);
  const form = $("crop-form");
  const alertBox = $("alert");

  const SAMPLE = { N: 90, P: 45, K: 40, ph: 6.5, temperature: 22, humidity: 60, rainfall: 650 };
  $("sample").addEventListener("click", () => {
    Object.entries(SAMPLE).forEach(([k, v]) => (form.querySelector(`[data-key="${k}"]`).value = v));
    form.querySelectorAll(".input").forEach(i => i.classList.remove("invalid"));
    form.querySelectorAll("[data-err]").forEach(e => (e.textContent = ""));
  });

  form.addEventListener("submit", async e => {
    e.preventDefault();
    clearAlert(alertBox);
    const { ok, values } = validateNumericForm(form);
    if (!ok) { setAlert(alertBox, "error", "Please correct the highlighted values."); return; }

    const btn = $("go");
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Checking crops...';
    try {
      const r = await api("/api/recommend", { method: "POST", body: values });
      show(r);
    } catch (err) {
      showServerFieldErrors(form, err.fields);
      setAlert(alertBox, "error", err.message);
    }
    btn.disabled = false; btn.innerHTML = icon("sprout") + " Find Best Crops";
  });

  function show(r) {
    $("empty").hidden = true;
    $("result").hidden = false;
    $("detail").hidden = false;

    const photo = r.image_key ? (window.CROP_PHOTOS || {})[r.image_key] : null;
    const box = $("photo");
    box.hidden = !photo;
    box.style.setProperty("--photo", photo && photo.url ? `url('${photo.url}')` : "none");
    $("photo-cap").textContent = photo ? photo.credit : "";

    $("crop-name").textContent = r.crop;
    $("warnings").innerHTML = (r.warnings || []).map(w => `<div class="alert alert-warn show">${esc(w)}</div>`).join("");
    const ml = r.engine === "ml";
    $("score-label").textContent = ml ? "Suitability score" : "Match score";
    $("score-note").innerHTML = ml ? "Shows how strongly your soil and weather match this crop based on farm data."
      : "Score = how many of your 7 soil & weather inputs fit this crop's normal range.";
    $("crop-expl").textContent = r.explanation;
    $("score").textContent = r.score + "%";
    $("score-bar").style.width = r.score + "%";

    $("factors").innerHTML = r.factors.map(f => `
      <div class="factor">
        <div class="row"><b>${esc(f.label)}</b>
          <span>${f.value}${f.unit ? " " + esc(f.unit) : ""} <span class="tag ${STATUS_TAG[f.status]}">${STATUS_TEXT[f.status]}</span></span></div>
        <div class="range">Typical range for ${esc(r.crop)}: ${f.range[0] == null ? "not available" : f.range[0] + " to " + f.range[1]}${f.unit && f.range[0] != null ? " " + esc(f.unit) : ""}</div>
      </div>`).join("");

    $("ranking").innerHTML = r.ranking.map(x => `
      <div class="factor"><div class="row"><b>${esc(x.crop)}</b><span>${x.score}%</span></div>
      <div class="bar"><i style="width:${x.score}%"></i></div></div>`).join("");

    $("disclaimer").textContent = r.method + ". " + r.disclaimer;
    $("result-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
})();
