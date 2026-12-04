document.querySelectorAll("[data-resolve]").forEach(b => b.addEventListener("click", async () => {
  const card = b.closest("[data-report]");
  if (b.dataset.resolve === "remove" && !confirm("Remove this content from the community?")) return;
  try { await api(`/api/community/reports/${card.dataset.report}/resolve`, { method: "POST", body: { action: b.dataset.resolve } }); card.remove(); toast("Report handled"); }
  catch (e) { toast(e.message, true); }
}));
