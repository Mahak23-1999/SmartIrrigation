// Feed: filters apply as soon as they are changed (the search box submits with Enter / the button).
document.querySelectorAll("[data-autosubmit]").forEach(sel => sel.addEventListener("change", () => sel.form.submit()));
