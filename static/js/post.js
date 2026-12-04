// Post page: helpful votes, accepted solution, replies, edit/delete, report, lightbox.
(function () {
  const $ = id => document.getElementById(id);
  const wrap = document.querySelector(".post-wrap"), postId = wrap.dataset.postId;
  const reload = (hash) => { if (hash) history.replaceState(null, "", location.pathname + hash); location.reload(); };
  const fail = e => toast(e.message || "Something went wrong.", true);

  // ---- helpful vote (toggle)
  document.querySelectorAll("[data-vote]").forEach(btn => btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const r = await api(`/api/community/answers/${btn.dataset.vote}/helpful`, { method: "POST", body: {} });
      btn.classList.toggle("on", r.voted); btn.setAttribute("aria-pressed", r.voted);
      btn.querySelector("[data-count]").textContent = r.helpful_count;
      toast(r.voted ? "Marked as helpful" : "Helpful mark removed");
    } catch (e) { fail(e); }
    btn.disabled = false;
  }));

  // ---- accept / un-accept
  document.querySelectorAll("[data-accept]").forEach(btn => btn.addEventListener("click", async () => {
    const accept = btn.dataset.acceptValue === "true";
    if (!accept && !confirm("Remove the accepted solution from this answer?")) return;
    btn.disabled = true;
    try { await api(`/api/community/answers/${btn.dataset.accept}/accept`, { method: "POST", body: { accept } }); reload("#a" + btn.dataset.accept); }
    catch (e) { fail(e); btn.disabled = false; }
  }));

  // ---- inline forms (reply / edit)
  function toggleForm(selector, id) {
    const f = document.querySelector(`[${selector}="${id}"]`);
    document.querySelectorAll(".inline-form.open").forEach(x => x !== f && x.classList.remove("open"));
    f.classList.toggle("open"); if (f.classList.contains("open")) f.querySelector("textarea").focus();
  }
  document.querySelectorAll("[data-reply]").forEach(b => b.addEventListener("click", () => toggleForm("data-reply-form", b.dataset.reply)));
  document.querySelectorAll("[data-edit-answer]").forEach(b => b.addEventListener("click", () => toggleForm("data-edit-form", b.dataset.editAnswer)));
  document.querySelectorAll("[data-cancel]").forEach(b => b.addEventListener("click", () => b.closest(".inline-form").classList.remove("open")));

  document.querySelectorAll("[data-reply-form]").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    const ta = f.querySelector("textarea"), err = f.querySelector(".error-text"); err.textContent = "";
    try { const r = await api(`/api/community/posts/${postId}/answers`, { method: "POST", body: { body: ta.value, parent_id: +f.dataset.replyForm } }); reload("#a" + r.id); }
    catch (x) { err.textContent = x.message; }
  }));
  document.querySelectorAll("[data-edit-form]").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    const id = f.dataset.editForm, ta = f.querySelector("textarea"), err = f.querySelector(".error-text"); err.textContent = "";
    try { await api(`/api/community/answers/${id}`, { method: "PUT", body: { body: ta.value } }); reload("#a" + id); }
    catch (x) { err.textContent = x.message; }
  }));

  // ---- new answer
  const af = $("answer-form");
  if (af) af.addEventListener("submit", async e => {
    e.preventDefault();
    const err = af.querySelector("[data-err=body]"); err.textContent = "";
    const btn = af.querySelector("button[type=submit]"); btn.disabled = true;
    try { const r = await api(`/api/community/posts/${postId}/answers`, { method: "POST", body: { body: $("answer-body").value } }); reload("#a" + r.id); }
    catch (x) { err.textContent = x.message; btn.disabled = false; }
  });

  // ---- delete
  document.querySelectorAll("[data-delete-answer]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Delete this contribution? This cannot be undone.")) return;
    try { await api(`/api/community/answers/${b.dataset.deleteAnswer}`, { method: "DELETE" }); reload(); } catch (e) { fail(e); }
  }));
  const dp = $("delete-post");
  if (dp) dp.addEventListener("click", async () => {
    if (!confirm("Delete this post? Photographs will be removed. If other farmers already answered, the post is withdrawn but their answers and reputation are kept.")) return;
    try { const r = await api(`/api/community/posts/${postId}`, { method: "DELETE" }); location.href = r.redirect; } catch (e) { fail(e); }
  });

  // ---- report
  const modal = $("report-modal"); let target = null;
  document.querySelectorAll("[data-report]").forEach(b => b.addEventListener("click", () => {
    target = { type: b.dataset.report, id: +b.dataset.id }; clearAlert($("report-alert")); modal.classList.add("open"); $("report-reason").focus();
  }));
  modal.querySelector("[data-close]").addEventListener("click", () => modal.classList.remove("open"));
  modal.addEventListener("click", e => { if (e.target === modal) modal.classList.remove("open"); });
  $("report-send").addEventListener("click", async () => {
    try {
      const r = await api("/api/community/report", { method: "POST", body: { target_type: target.type, target_id: target.id, reason: $("report-reason").value, details: $("report-details").value } });
      modal.classList.remove("open"); toast(r.message);
    } catch (e) { setAlert($("report-alert"), "error", e.message); }
  });

  // ---- lightbox
  const lb = $("lightbox");
  document.querySelectorAll("[data-lightbox]").forEach(b => b.addEventListener("click", () => { lb.querySelector("img").src = b.dataset.lightbox; lb.classList.add("open"); }));
  lb.addEventListener("click", () => lb.classList.remove("open"));
})();
