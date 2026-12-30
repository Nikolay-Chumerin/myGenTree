/* Shared form behaviour. A form shown again after an error focuses its first invalid field.
   Guarded forms (form[data-guard]; data-dirty when shown again with rejected input): leaving the page or
   submitting another form while one has unsaved changes asks first; saving it does not.
   Upload forms (enctype=multipart/form-data): refuse files over the server's limit before sending them,
   and show a busy state while the upload runs. */
(function () {
  var body = document.body, max = parseInt(body.dataset.maxUpload, 10) || 0;

  var invalid = document.querySelector('[aria-invalid="true"]');
  if (invalid) { invalid.focus(); invalid.scrollIntoView({ block: "center" }); }

  var guarded = Array.prototype.slice.call(document.querySelectorAll("form[data-guard]"));
  var dirty = guarded.filter(function (f) { return f.hasAttribute("data-dirty"); });
  function discard() { return confirm(body.dataset.discard); }
  guarded.forEach(function (form) {
    function mark() { if (dirty.indexOf(form) < 0) dirty.push(form); }
    form.addEventListener("input", mark);
    form.addEventListener("change", mark);
  });
  /* capture phase: page scripts on the link or form run only after the user agreed */
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!dirty.length || !a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if ((a.target && a.target !== "_self") || a.hasAttribute("download")) return;
    if (a.pathname === location.pathname && a.search === location.search && a.hash) return;
    if (discard()) dirty = []; else { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (dirty.some(function (f) { return f !== form; }) && !discard()) { e.preventDefault(); e.stopImmediatePropagation(); return; }
    /* a submit replaces the page, so nothing is left to lose; restore if a later handler cancelled it */
    var before = dirty; dirty = [];
    setTimeout(function () { if (e.defaultPrevented) dirty = before; }, 0);
  }, true);
  window.addEventListener("beforeunload", function (e) {
    if (!dirty.length) return;
    e.preventDefault(); e.returnValue = "";
  });

  function tooLarge(form) {
    var total = 0;
    form.querySelectorAll("input[type=file]").forEach(function (input) {
      Array.prototype.forEach.call(input.files || [], function (f) { total += f.size; });
    });
    return max && total > max;
  }
  function isUpload(form) { return form && form.enctype === "multipart/form-data"; }

  /* capture phase: runs before inline onchange="…submit…" handlers and can stop them */
  document.addEventListener("change", function (e) {
    var input = e.target;
    if (input.type !== "file" || !isUpload(input.form) || !tooLarge(input.form)) return;
    e.stopImmediatePropagation();
    alert(body.dataset.uploadTooLarge);
    input.value = "";
  }, true);

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!isUpload(form) || e.defaultPrevented) return;
    if (tooLarge(form)) { e.preventDefault(); alert(body.dataset.uploadTooLarge); return; }
    form.classList.add("busy");
    form.setAttribute("aria-busy", "true");
    var status = document.createElement("span");
    status.className = "upload-status";
    status.setAttribute("role", "status");
    status.innerHTML = '<span class="spinner" aria-hidden="true"></span>';
    status.appendChild(document.createTextNode(body.dataset.uploading));
    form.appendChild(status);
    /* after the form data is collected: disabled controls are not submitted */
    setTimeout(function () {
      form.querySelectorAll("button, input[type=submit]").forEach(function (b) { b.disabled = true; });
    }, 0);
  });

  /* back/forward cache: a restored page must not stay busy */
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form.busy").forEach(function (form) {
      form.classList.remove("busy"); form.removeAttribute("aria-busy");
      form.querySelectorAll(".upload-status").forEach(function (s) { s.remove(); });
      form.querySelectorAll("button, input[type=submit]").forEach(function (b) { b.disabled = false; });
    });
  });
})();
