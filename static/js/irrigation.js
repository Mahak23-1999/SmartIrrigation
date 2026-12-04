// Irrigation monitoring page
(function () {
  const $ = id => document.getElementById(id);
  const ARC = 283;

  async function loadStatus() {
    try {
      const d = await api("/api/dashboard");
      const pill = $("conn-pill");
      pill.className = "pill " + (d.connection.state === "online" ? "online" : d.connection.state === "offline" ? "offline" : "demo");
      $("conn-text").textContent = d.connection.label;
      const b = $("banner");
      if (d.banner) { b.className = "alert alert-warn show"; b.textContent = d.banner; } else b.className = "alert";
      $("s-moist").textContent = d.moisture.pct + "%";
      $("s-raw").textContent = d.moisture.raw != null ? "raw " + d.moisture.raw : "sample value";
      $("s-dry").textContent = d.thresholds.dry; $("s-wet").textContent = d.thresholds.wet;
      $("s-pump").textContent = d.pump.label;
      $("s-mode").textContent = d.mode_setting ? (d.mode_setting === "manual" ? "Manual mode" : "Automatic mode") : "Demo";
      $("gauge-text").textContent = Math.round(d.moisture.pct) + "%";
      $("gauge-arc").setAttribute("stroke-dasharray", `${(d.moisture.pct / 100) * ARC} ${ARC}`);
      if (document.activeElement !== $("dry")) $("dry").value = d.thresholds.dry;
      if (document.activeElement !== $("wet")) $("wet").value = d.thresholds.wet;
      const sn = $("safety-note");
      if (d.pump.on && d.pump_streak_seconds > 0) {
        sn.className = "alert alert-warn show";
        sn.textContent = `Pump has been on for ${d.pump_streak_seconds} s. It is cut off after ${d.max_run_seconds} s.`;
      } else sn.className = "alert";
    } catch (e) { $("conn-text").textContent = "Server unreachable"; }
  }

  async function loadReadings() {
    const body = $("readings");
    try {
      const d = await api("/api/readings");
      if (!d.readings.length) { body.innerHTML = '<tr><td colspan="7" class="empty">No field sensor readings yet. Live updates will appear here once your sensor connects.</td></tr>'; return; }
      body.innerHTML = d.readings.map(r => `<tr><td>${esc(r.ts)}</td><td>${esc(r.device_id)}</td><td>${r.moisture_pct}%</td><td>${r.moisture_raw}</td>
        <td>${r.pump_on ? "ON" : "OFF"}</td><td><span class="tag ${r.status === "Low" ? "bad" : "ok"}">${r.status}</span></td>
        <td><span class="tag ${r.source === "simulated" ? "warn" : "info"}">${r.source === "simulated" ? "Simulated" : "Live"}</span></td></tr>`).join("");
    } catch (e) { body.innerHTML = `<tr><td colspan="7" class="empty">${esc(e.message)}</td></tr>`; }
  }

  async function loadSettings() {
    const s = await api("/api/settings");
    $("manual-toggle").checked = s.mode === "manual";
    $("crit").value = s.critical_dry_threshold; $("maxrun").value = s.max_run_seconds;
    $("wx-enabled").checked = s.weather_hold_enabled; $("wx-loc").value = s.farm_location || "";
    $("wx-mm").value = s.rain_hold_mm; $("wx-prob").value = s.rain_hold_prob; $("wx-hours").value = s.rain_hold_hours;
  }
  async function loadDecision() {
    const el = $("wx-decision");
    try {
      const w = await api("/api/weather");
      const dcs = w.decision;
      el.className = "decision " + (dcs.hold ? "hold" : "off");
      el.innerHTML = `<b>Current decision:</b> ${esc(dcs.reason)}` + (w.ok ? "" : ` <span class="muted">(${esc(w.error || "")})</span>`);
    } catch (e) { el.textContent = e.message; }
  }

  const ctl = $("ctl-alert");
  async function sendPump(cmd) {
    clearAlert(ctl);
    try { const r = await api("/api/pump", { method: "POST", body: { command: cmd } }); setAlert(ctl, r.warning ? "warn" : "ok", r.message + (r.warning ? " " + r.warning : "")); }
    catch (e) { setAlert(ctl, "error", e.message); }
  }
  $("pump-on").addEventListener("click", () => sendPump("on"));
  $("pump-off").addEventListener("click", () => sendPump("off"));

  function whole(k, v, lo, hi) {
    if (!/^\d+$/.test(v) || +v < lo || +v > hi) { $(k).classList.add("invalid"); document.querySelector(`[data-err="${k}"]`).textContent = `Whole number ${lo}-${hi}.`; return false; }
    return true;
  }
  async function saveSettings() {
    clearAlert(ctl);
    ["dry", "wet", "crit", "maxrun"].forEach(k => { $(k).classList.remove("invalid"); document.querySelector(`[data-err="${k}"]`).textContent = ""; });
    const dry = $("dry").value.trim(), wet = $("wet").value.trim(), crit = $("crit").value.trim(), maxrun = $("maxrun").value.trim();
    const ok = [whole("dry", dry, 0, 4095), whole("wet", wet, 0, 4095), whole("crit", crit, 0, 4095), whole("maxrun", maxrun, 10, 3600)].every(Boolean);
    if (!ok) return;
    if (+wet >= +dry) { setAlert(ctl, "error", "Wet threshold must be lower than the dry threshold."); return; }
    try {
      await api("/api/settings", { method: "POST", body: { dry_threshold: +dry, wet_threshold: +wet, critical_dry_threshold: +crit, max_run_seconds: +maxrun, mode: $("manual-toggle").checked ? "manual" : "auto" } });
      setAlert(ctl, "ok", "Watering limits saved. Your field unit will apply them automatically."); loadStatus();
    } catch (e) { setAlert(ctl, "error", e.message); }
  }
  $("thr-form").addEventListener("submit", e => { e.preventDefault(); saveSettings(); });
  $("manual-toggle").addEventListener("change", saveSettings);

  $("wx-form").addEventListener("submit", async e => {
    e.preventDefault();
    const a = $("wx-alert"); clearAlert(a);
    try {
      await api("/api/settings", { method: "POST", body: { dry_threshold: +$("dry").value, wet_threshold: +$("wet").value, mode: $("manual-toggle").checked ? "manual" : "auto",
        weather_hold_enabled: $("wx-enabled").checked, farm_location: $("wx-loc").value, rain_hold_mm: $("wx-mm").value, rain_hold_prob: $("wx-prob").value, rain_hold_hours: $("wx-hours").value } });
      setAlert(a, "ok", "Weather settings saved."); loadDecision();
    } catch (err) { setAlert(a, "error", err.message); }
  });

  loadStatus(); loadReadings(); loadSettings(); loadDecision();
  setInterval(() => { loadStatus(); loadReadings(); }, 10000);
})();
