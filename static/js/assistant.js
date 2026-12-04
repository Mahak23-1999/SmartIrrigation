(function () {
  const $ = id => document.getElementById(id);
  document.querySelectorAll("[data-sample]").forEach(btn => btn.addEventListener("click", () => {
    $("question").value = btn.dataset.sample;
    $("question").focus();
  }));
  $("as-form").addEventListener("submit", async e => {
    e.preventDefault();
    const q = $("question").value.trim(), box = $("as-result"), btn = $("as-go");
    document.querySelector('[data-err="question"]').textContent = ""; clearAlert($("as-alert"));
    if (q.length < 8) { document.querySelector('[data-err="question"]').textContent = "Ask your question in at least 8 characters."; return; }
    btn.disabled = true; const label = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span> Working';
    try {
      const r = await api("/api/assistant/ask", { method: "POST", body: { question: q } });
      let html = "";
      if (r.confident && r.answer) html += `<h3>Assistant's answer</h3><div class="answer-box">${esc(r.answer)}</div><p class="muted xs">AI-generated. Check with a local agricultural expert before applying chemicals or changing your crop plan.</p>`;
      else html += `<div class="alert alert-info show">${r.available ? "We could not find a certain answer automatically for this question." : "Instant AI answers are currently offline."} ${esc(r.reason || "")}</div>`;
      const sim = r.community.similar_posts;
      html += `<div class="handoff"><b>${r.confident ? "Not what you needed?" : "Ask farmers who have seen this"}</b><p class="small" style="margin:.3rem 0 .7rem">Farmers from other districts may have faced exactly this. Post it with photographs and your location.</p>
        <a class="btn btn-wheat" href="${esc(r.community.ask_url)}">${icon("messages-square")} Post this to the community</a></div>`;
      if (sim.length) html += `<h3 style="margin-top:1.4rem">Related problems already posted</h3>` + sim.map(p => `<a class="contrib" href="${esc(p.url)}"><b>${esc(p.title)}</b><p>${esc(p.crop)}, ${esc(p.location || "location not given")}, ${p.answer_count} answers${p.status === "solved" ? ", solved" : ""}</p></a>`).join("");
      box.innerHTML = html; box.hidden = false;
    } catch (err) { setAlert($("as-alert"), "error", err.message); }
    btn.disabled = false; btn.innerHTML = label;
  });
})();
