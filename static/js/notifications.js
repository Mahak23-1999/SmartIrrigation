(function () {
  const all = document.getElementById("mark-all");
  if (all) all.addEventListener("click", async () => { await api("/api/notifications/read", { method: "POST", body: {} }); location.reload(); });
  document.querySelectorAll("[data-nid]").forEach(a => a.addEventListener("click", () => {
    fetch("/api/notifications/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids: [+a.dataset.nid] }), keepalive: true });
  }));
})();
