// Dashboard: /api/dashboard (status), /api/history (chart), /api/weather (local weather). Refreshes every 10 s.
(function () {
  const $ = id => document.getElementById(id);
  let chart, hours = 24;

  function tick() { $("clock").innerHTML = icon("clock") + " " + new Date().toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); }
  tick(); setInterval(tick, 30000);

  const EV_ICON = { reading: "droplets", pump: "power", system: "info" };

  function drawChart(points, note, simulated) {
    $("trend-note").textContent = note;
    if (typeof Chart === "undefined") { $("trend-note").textContent = "Chart library could not be loaded."; return; }
    const labels = points.map(p => p.t), values = points.map(p => p.v);
    const color = simulated ? "#C8962B" : "#238B45";
    const fill = simulated ? "rgba(200,150,43,.14)" : "rgba(35,139,69,.12)";
    if (chart) {
      chart.data.labels = labels; chart.data.datasets[0].data = values;
      chart.data.datasets[0].borderColor = color; chart.data.datasets[0].backgroundColor = fill; chart.data.datasets[0].pointBackgroundColor = color; chart.update();
      return;
    }
    chart = new Chart($("trend"), {
      type: "line",
      data: { labels, datasets: [{ label: "Soil moisture (%)", data: values, borderColor: color, backgroundColor: fill, fill: true, tension: .35, pointRadius: values.length > 60 ? 0 : 3, pointBackgroundColor: color }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
        scales: { y: { min: 0, max: 100, title: { display: true, text: "Moisture (%)" }, grid: { color: "#E5ECE2" } }, x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } } } },
    });
  }

  async function loadChart(d) {
    if (d.mode === "demo") { drawChart(d.series, "Sample data for illustration only. No device has sent readings yet.", true); return; }
    try {
      const h = await api("/api/history?hours=" + hours);
      if (!h.points.length) { drawChart([], "No readings were received in this period."); return; }
      drawChart(h.points, (h.simulated ? "Includes SIMULATED readings. " : "") + h.points.length + (h.points.length === 1 ? " reading" : " readings") + " from the device.", h.simulated);
    } catch (e) { drawChart([], e.message); }
  }

  function render(d) {
    const pill = $("conn-pill");
    pill.className = "pill " + (d.connection.state === "online" ? "online" : d.connection.state === "offline" ? "offline" : "demo");
    $("conn-text").textContent = d.connection.label;
    const banner = $("banner");
    if (d.banner) { banner.className = "alert alert-warn show"; banner.textContent = d.banner; } else banner.className = "alert";

    $("tile-moist").classList.toggle("sample", d.mode === "demo");
    $("m-moist").textContent = d.moisture.pct + "%";
    $("m-moist-sub").textContent = d.moisture.label + (d.moisture.raw != null ? ", raw " + d.moisture.raw : ", sample value");
    $("m-pump").textContent = d.pump.label;
    $("m-pump-sub").textContent = d.pump.on ? "Watering your field" : "Idle — soil is okay";
    [["temp", d.temperature, "°C", "t"], ["hum", d.humidity, "%", "h"]].forEach(([k, v, unit, b]) => {
      const badge = $(b + "-badge");
      if (v.value == null) { $("m-" + k).textContent = "N/A"; $("m-" + k + "-sub").textContent = "No sensor connected"; badge.innerHTML = ""; }
      else { $("m-" + k).textContent = v.value + unit; $("m-" + k + "-sub").textContent = v.demo ? "Sample value" : "From the device sensor"; badge.innerHTML = v.demo ? '<span class="badge-demo">SAMPLE</span>' : ""; }
    });
    const ul = $("activity");
    ul.innerHTML = d.events.length ? d.events.map(e => `<li><div class="ai ${esc(e.kind)}">${icon(EV_ICON[e.kind] || "info")}</div><div><b>${esc(e.message)}</b><span>${esc(e.ts)}</span></div></li>`).join("")
      : '<li class="empty">No activity yet.</li>';
    loadChart(d);
  }

  async function load() {
    try { render(await api("/api/dashboard")); }
    catch (e) { const b = $("banner"); b.className = "alert alert-error show"; b.textContent = e.message || "Could not load dashboard data."; $("conn-pill").className = "pill offline"; $("conn-text").textContent = "Server unreachable"; }
  }

  document.querySelectorAll(".range-tabs button").forEach(b => b.addEventListener("click", () => {
    hours = +b.dataset.h; document.querySelectorAll(".range-tabs button").forEach(x => x.classList.toggle("active", x === b)); load();
  }));

  // ---- weather
  async function loadWeather(refresh) {
    const box = $("weather-body");
    try {
      const w = await api("/api/weather" + (refresh ? "?refresh=1" : ""));
      if (!w.ok) {
        box.innerHTML = `<div class="empty" style="padding:1rem">${icon("cloud-sun")}<p>${esc(w.error || "Weather is unavailable.")}</p>` +
          (w.configured ? '<a class="btn btn-outline btn-sm" href="/irrigation">Set farm location</a>' : "") + "</div>";
        return;
      }
      const c = w.current;
      box.innerHTML = `
        <div class="weather-now"><div class="t num">${Math.round(c.temp_c)}°C</div><div><b>${esc(w.location.name)}${w.location.country ? ", " + esc(w.location.country) : ""}</b><div class="muted small">${esc(c.description)}</div></div></div>
        <dl class="facts"><dt>Humidity</dt><dd>${Math.round(c.humidity)}%</dd><dt>Rain, last hour</dt><dd>${c.rain_1h_mm} mm</dd>
        <dt>Rain, next 6 h</dt><dd>${w.rain_next_6h.rain_mm} mm (up to ${w.rain_next_6h.max_pop}% chance)</dd><dt>Rain, next 24 h</dt><dd>${w.rain_next_24h.rain_mm} mm</dd></dl>
        <div class="forecast" style="margin-top:.9rem">${w.daily.map(d => `<div><b>${esc(d.date.slice(5))}</b>${Math.round(d.min)} to ${Math.round(d.max)}°C<br>${d.rain_mm} mm</div>`).join("")}</div>
        <div class="decision ${w.decision.hold ? "hold" : "off"}"><b>Irrigation advice:</b> ${esc(w.decision.reason)}</div>`;
    } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  }
  $("wx-refresh").addEventListener("click", () => loadWeather(true));

  load(); setInterval(load, 10000);
  loadWeather(false); setInterval(() => loadWeather(false), 600000);
})();
