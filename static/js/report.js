// Report Analysis page: two input modes + structured results
(function () {
  const $ = id => document.getElementById(id);
  const form = $("report-form");
  const alertBox = $("alert");
  const MAX_BYTES = 5 * 1024 * 1024;
  const OK_EXT = ["pdf", "png", "jpg", "jpeg"];
  let radar;

  // ---------- mode tabs ----------
  function setMode(mode) {
    document.querySelectorAll(".mode-tab").forEach(t => t.classList.toggle("active", t.dataset.mode === mode));
    $("panel-upload").hidden = mode !== "upload";
    $("panel-manual").hidden = mode === "upload";
  }
  document.querySelectorAll(".mode-tab").forEach(t => t.addEventListener("click", () => setMode(t.dataset.mode)));
  $("to-manual").addEventListener("click", () => { setMode("manual"); $("panel-manual").scrollIntoView({ behavior: "smooth" }); });

  // ---------- Option A: upload ----------
  const dz = $("dropzone"), fileInput = $("file"), upAlert = $("up-alert");
  let chosen = null;

  function fmtSize(b) { return b < 1048576 ? (b / 1024).toFixed(1) + " KB" : (b / 1048576).toFixed(2) + " MB"; }

  function pick(file) {
    clearAlert(upAlert);
    chosen = null;
    $("analyze-file").disabled = true;
    $("chip").classList.remove("show");
    if (!file) return;
    const ext = file.name.split(".").pop().toLowerCase();
    if (!OK_EXT.includes(ext)) { setAlert(upAlert, "error", "Unsupported file type. Please choose a PDF, PNG or JPG."); return; }
    if (file.size > MAX_BYTES) { setAlert(upAlert, "error", `File is ${fmtSize(file.size)}; the limit is 5 MB.`); return; }
    if (file.size === 0) { setAlert(upAlert, "error", "That file is empty."); return; }
    chosen = file;
    $("chip-name").textContent = file.name;
    $("chip-meta").textContent = `${ext === "pdf" ? "PDF document" : "Image (" + ext.toUpperCase() + ")"}, ${fmtSize(file.size)}`;
    $("chip").classList.add("show");
    $("analyze-file").disabled = false;
  }
  dz.addEventListener("click", () => fileInput.click());
  dz.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); } });
  fileInput.addEventListener("change", () => pick(fileInput.files[0]));
  ["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", e => pick(e.dataTransfer.files[0]));

  let fromUpload = null;
  $("analyze-file").addEventListener("click", async () => {
    if (!chosen) return;
    const btn = $("analyze-file");
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Reading file';
    const fd = new FormData();
    fd.append("report", chosen);
    try {
      const r = await api("/api/upload-report", { method: "POST", body: fd });
      if (r.extracted) {
        // Suggestions only: put them in the form, highlight them, and make the farmer confirm.
        Object.entries(r.values).forEach(([k, v]) => {
          const inp = form.querySelector(`[data-key="${k}"]`);
          if (inp) { inp.value = v; inp.classList.add("prefilled"); }
        });
        fromUpload = chosen.name;
        setMode("manual");
        const note = $("extract-note");
        note.className = "alert alert-warn show";
        note.textContent = `Read from ${chosen.name}: ${r.found.join(", ")}. Highlighted values were extracted automatically and may be wrong. Check each one and its unit, and fill in ${r.missing.length ? r.missing.join(", ") + " and " : ""}the weather values.` + (r.ocr.warnings.length ? " " + r.ocr.warnings.join(" ") : "");
        $("panel-manual").scrollIntoView({ behavior: "smooth" });
      } else {
        setAlert(upAlert, "warn", r.message);
      }
    } catch (e) { setAlert(upAlert, "error", e.message); }
    btn.innerHTML = icon("scan-text") + " Read values from file"; btn.disabled = false;
  });

  // ---------- Option B: manual ----------
  const SAMPLE = { N: 90, P: 45, K: 40, ph: 6.5, temperature: 22, humidity: 60, rainfall: 650 };
  $("sample").addEventListener("click", () => {
    Object.entries(SAMPLE).forEach(([k, v]) => (form.querySelector(`[data-key="${k}"]`).value = v));
    resetErrors();
  });
  $("reset").addEventListener("click", () => { form.reset(); resetErrors(); $("results").hidden = true; fromUpload = null; });
  form.addEventListener("input", e => e.target.classList.remove("prefilled"));
  function resetErrors() {
    form.querySelectorAll(".input").forEach(i => i.classList.remove("prefilled"));
    $("extract-note").className = "alert";
    form.querySelectorAll(".input").forEach(i => i.classList.remove("invalid"));
    form.querySelectorAll("[data-err]").forEach(e => (e.textContent = ""));
    clearAlert(alertBox);
  }

  form.addEventListener("submit", async e => {
    e.preventDefault();
    clearAlert(alertBox);
    const { ok, values } = validateNumericForm(form);
    if (!ok) { setAlert(alertBox, "error", "Please correct the highlighted values."); return; }
    const btn = $("go");
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Explaining report...';
    try {
      render(await api("/api/analyze", { method: "POST", body: fromUpload ? { ...values, source: "upload", source_file: fromUpload } : values }));
    } catch (err) {
      showServerFieldErrors(form, err.fields);
      setAlert(alertBox, "error", err.message);
    }
    btn.disabled = false; btn.innerHTML = icon("clipboard-list") + " Explain my soil report";
  });

  // ---------- results ----------
  const LEVEL = { ok: "ok", info: "info", warn: "warn" };

  function render(a) {
    $("results").hidden = false;
    $("r-summary").textContent = a.summary;
    $("r-crop").textContent = a.recommendation.crop;
    $("r-score").textContent = (a.recommendation.engine === "ml" ? "model confidence " : "range match ") + a.recommendation.score + "%";

    const status = {};
    a.factors.forEach(f => (status[f.feature] = f.status));
    $("tiles").innerHTML = a.values.map(v => `
      <div class="vtile ${status[v.key] || ""}"><small>${esc(v.label)}</small><b>${v.value}</b><em>${esc(v.unit) || "&nbsp;"}</em></div>`).join("");

    // pH
    const ph = a.values.find(v => v.key === "ph").value;
    $("ph-label").textContent = a.ph.label + " (pH " + ph + ")";
    const tag = $("ph-tag");
    tag.className = "tag " + LEVEL[a.ph.level];
    tag.textContent = a.ph.level === "ok" ? "Broadly suitable" : a.ph.level === "warn" ? "Needs attention" : "Note";
    $("ph-marker").style.left = Math.min(100, Math.max(0, (ph / 14) * 100)) + "%";
    $("ph-text").textContent = a.ph.text;

    // findings
    $("findings").innerHTML = a.findings.length ? a.findings.map(f => `
      <div class="factor"><div class="row"><b>${esc(f.label)}</b>
        <span>${f.value}${f.unit ? " " + esc(f.unit) : ""} <span class="tag ${STATUS_TAG[f.status]}">${STATUS_TEXT[f.status]}</span></span></div>
        <div class="range">Typical range for ${esc(a.recommendation.crop)}: ${f.range[0]} to ${f.range[1]}${f.unit ? " " + esc(f.unit) : ""}</div></div>`).join("")
      : `<div class="empty">${icon("circle-check")}<p>All values are inside the typical range of the closest-matching crop.</p></div>`;

    $("steps").innerHTML = a.next_steps.map(s => `<li>${esc(s)}</li>`).join("");
    $("how").textContent = a.how;
    $("disclaimer").textContent = a.disclaimer;

    drawRadar(a);
    $("results").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function drawRadar(a) {
    if (typeof Chart === "undefined") return;
    const CAP = 200;
    const mid = f => (f.range[0] + f.range[1]) / 2;
    const pct = (v, f) => Math.min(CAP, Math.round((v / (mid(f) || 1)) * 100));
    const labels = a.factors.map(f => f.label);
    const you = a.factors.map(f => pct(f.value, f));
    const lo = a.factors.map(f => pct(f.range[0], f));
    const hi = a.factors.map(f => pct(f.range[1], f));
    const real = a.factors.map(f => f.value + (f.unit ? " " + f.unit : ""));
    if (radar) radar.destroy();
    radar = new Chart($("radar"), {
      type: "radar",
      data: {
        labels,
        datasets: [
          { label: "Your farm", data: you, borderColor: "#238B45", backgroundColor: "rgba(35,139,69,.22)", pointBackgroundColor: "#123D2A" },
          { label: "Typical low", data: lo, borderColor: "#C8962B", borderDash: [4, 4], backgroundColor: "transparent", pointRadius: 0 },
          { label: "Typical high", data: hi, borderColor: "#1E7898", borderDash: [4, 4], backgroundColor: "transparent", pointRadius: 0 },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        scales: { r: { min: 0, max: CAP, ticks: { display: false } } },
        plugins: { tooltip: { callbacks: { afterLabel: ctx => (ctx.datasetIndex === 0 ? "Entered: " + real[ctx.dataIndex] : "") } }, legend: { position: "bottom" } },
      },
    });
  }
})();
