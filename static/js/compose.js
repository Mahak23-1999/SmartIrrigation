// Create / edit a post: validation, photo picker with previews, similar-problem suggestions, FormData upload.
(function () {
  const $ = id => document.getElementById(id);
  const form = $("post-form"), picker = $("picker"), fileInput = $("images"), addBtn = $("add-photo");
  const editing = form.dataset.mode === "edit", postId = form.dataset.postId, MAX = +form.dataset.maxImages;
  const OK = ["image/jpeg", "image/png", "image/webp"], MAX_BYTES = 5 * 1024 * 1024;
  let files = [];               // newly chosen File objects
  const removed = new Set();    // ids of existing images to delete

  const existingCount = () => picker.querySelectorAll("[data-existing]").length - removed.size;
  const total = () => existingCount() + files.length;
  function refreshAdd() { addBtn.style.display = total() >= MAX ? "none" : ""; }
  function imgError(msg) { document.querySelector('[data-err="images"]').textContent = msg || ""; }

  fileInput.addEventListener("change", () => {
    imgError("");
    for (const f of fileInput.files) {
      if (!OK.includes(f.type)) { imgError(`${f.name} is not a JPG, PNG or WebP image.`); continue; }
      if (f.size > MAX_BYTES) { imgError(`${f.name} is larger than 5 MB.`); continue; }
      if (total() >= MAX) { imgError(`At most ${MAX} photographs per post.`); break; }
      files.push(f);
      const slot = document.createElement("div");
      slot.className = "photo-slot";
      slot.innerHTML = `<img alt="Selected photograph preview"><button type="button" aria-label="Remove photograph">${icon("x")}</button>`;
      slot.querySelector("img").src = URL.createObjectURL(f);
      slot.querySelector("button").addEventListener("click", () => { files = files.filter(x => x !== f); slot.remove(); refreshAdd(); imgError(""); });
      picker.insertBefore(slot, addBtn);
    }
    fileInput.value = ""; refreshAdd();
  });
  picker.querySelectorAll("[data-remove-existing]").forEach(b => b.addEventListener("click", () => {
    removed.add(b.dataset.removeExisting); b.closest(".photo-slot").remove(); refreshAdd(); imgError("");
  }));
  addBtn.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); } });

  const body = $("body"), count = $("body-count");
  const upd = () => (count.textContent = body.value.length); body.addEventListener("input", upd); upd();

  // similar problems while typing a new title
  if (!editing) {
    let t;
    $("title").addEventListener("input", () => {
      clearTimeout(t);
      t = setTimeout(async () => {
        const q = $("title").value.trim(), box = $("similar");
        if (q.length < 6) { box.hidden = true; return; }
        try {
          const r = await api("/api/community/similar?q=" + encodeURIComponent(q));
          if (!r.posts.length) { box.hidden = true; return; }
          box.hidden = false;
          box.innerHTML = "<b>Farmers have already posted about something similar:</b>" + r.posts.map(p => `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)} (${p.answer_count} answers${p.status === "solved" ? ", solved" : ""})</a>`).join("");
        } catch (e) { $("similar").hidden = true; }
      }, 500);
    });
  }

  function clearErrs() {
    form.querySelectorAll("[data-err]").forEach(e => (e.textContent = ""));
    form.querySelectorAll(".input").forEach(i => i.classList.remove("invalid"));
    clearAlert($("form-alert"));
  }
  function localValidate() {
    const errs = {};
    if ($("title").value.trim().length < 8) errs.title = "Give the problem a clear title (8-160 characters).";
    if ($("crop").value.trim().length < 2) errs.crop = "Enter the crop name.";
    if (!$("category").value) errs.category = "Choose a category.";
    if ($("body").value.trim().length < 20) errs.body = "Describe the problem in at least 20 characters.";
    if ($("state").value.trim().length < 2) errs.state = "Enter the state.";
    if ($("district").value.trim().length < 2) errs.district = "Enter the district.";
    return errs;
  }
  function showErrs(errs) {
    Object.entries(errs).forEach(([k, m]) => {
      const slot = form.querySelector(`[data-err="${k}"]`), inp = form.querySelector(`[name="${k}"]`);
      if (slot) slot.textContent = m; if (inp) inp.classList.add("invalid");
    });
    const first = form.querySelector(".invalid"); if (first) first.focus();
  }

  form.addEventListener("submit", async e => {
    e.preventDefault(); clearErrs();
    const errs = localValidate();
    if (Object.keys(errs).length) { showErrs(errs); setAlert($("form-alert"), "error", "Please fix the highlighted fields."); return; }
    const fd = new FormData(form);
    files.forEach(f => fd.append("images", f));
    removed.forEach(id => fd.append("remove_images", id));
    const btn = $("save"), label = btn.textContent;
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> ' + (editing ? "Saving" : "Posting");
    try {
      const r = await api(editing ? `/api/community/posts/${postId}` : "/api/community/posts", { method: "POST", body: fd });
      window.location.href = r.url;
      return;
    } catch (err) {
      showErrs(err.fields || {});
      setAlert($("form-alert"), "error", err.message || "Could not save the post.");
    }
    btn.disabled = false; btn.textContent = label;
  });
  refreshAdd();
})();
