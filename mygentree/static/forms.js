/* Shared form behaviour. Date fields get a qualifier menu and a live reading. A form shown again after an error focuses its first invalid field.
   Guarded forms (form[data-guard]; data-dirty when shown again with rejected input): leaving the page or
   submitting another form while one has unsaved changes asks first; saving it does not.
   Upload forms (enctype=multipart/form-data): refuse files over the server's limit before sending them,
   and show a busy state while the upload runs. */
(function () {
  var body = document.body, max = parseInt(body.dataset.maxUpload, 10) || 0;

  /* date fields: a live reading of the typed date (GET /api/date, debounced) and a menu that writes the GEDCOM
     qualifier in front of it */
  var QUAL = /^(ABT|CAL|EST|BEF|AFT|FROM|TO|BET)\s+(.*)$/i;
  function dateField(field) {
    var input = field.querySelector("input"), menu = field.querySelector("select"), out = field.querySelector("output");
    var timer, seq = 0, gedcom = null;
    function mark(value) {
      var m = QUAL.exec(value.trim()), q = m ? m[1].toUpperCase() : "";
      menu.value = q;
      if (menu.value !== q) menu.selectedIndex = -1;
    }
    function show() {
      var text = input.value.trim(), mine = ++seq;
      if (!text) { gedcom = ""; out.textContent = ""; out.classList.remove("warn"); mark(""); return; }
      fetch(body.dataset.dateApi + "?text=" + encodeURIComponent(text), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d || mine !== seq) return;
          var bad = d.kind === "invalid";
          gedcom = bad ? null : d.gedcom;
          out.textContent = d.text + (!bad && d.gedcom !== text ? " · " + d.gedcom : "");
          out.classList.toggle("warn", bad);
          mark(bad ? text : d.gedcom);
        }, function () {});
    }
    menu.hidden = false;
    mark(input.value);
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(show, 300); });
    input.addEventListener("focus", function () { if (gedcom === null && input.value.trim()) show(); });
    if (input.form) input.form.addEventListener("reset", function () {
      clearTimeout(timer); seq++; gedcom = null; out.textContent = ""; out.classList.remove("warn");
      setTimeout(function () { mark(input.value); }, 0);
    });
    menu.addEventListener("change", function () {
      var base = (gedcom !== null ? gedcom : input.value).trim(), m = QUAL.exec(base), rest = base;
      if (m) rest = m[1].toUpperCase() === "BET" || m[1].toUpperCase() === "FROM" ? m[2].split(/\s+(?:AND|TO)\s+/i)[0] : m[2];
      var q = menu.value;
      input.value = q === "BET" ? "BET " + rest + " AND " : (q ? q + " " : "") + rest;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
  document.querySelectorAll("[data-date-field]").forEach(dateField);

  var invalid = document.querySelector('[aria-invalid="true"]');
  if (invalid) { invalid.focus(); invalid.scrollIntoView({ block: "center" }); }

  /* event editor: one blank row; "Add event" fills it first, then copies the <template> row with the next
     free index;
     Remove/Restore buttons drive the ev-N-remove boxes and grey the row out */
  document.querySelectorAll("[data-event-editor]").forEach(function (editor) {
    var tbody = editor.querySelector("tbody"), template = editor.querySelector("template");
    var add = editor.querySelector(".add-event");
    function empty(row) {
      return Array.prototype.every.call(row.querySelectorAll("input:not([type=checkbox]), select"), function (f) { return !f.value; });
    }
    function removable(row) {
      var box = row.querySelector("input[name$='-remove']");
      if (!box) return;
      var label = box.closest("label"), button = document.createElement("button");
      label.hidden = true;
      button.type = "button"; button.className = "btn btn-ghost remove-event";
      function show() {
        row.classList.toggle("removed", box.checked);
        button.textContent = box.checked ? editor.dataset.restore : editor.dataset.remove;
        button.setAttribute("aria-pressed", box.checked ? "true" : "false");
      }
      button.addEventListener("click", function () {
        box.checked = !box.checked; show();
        box.dispatchEvent(new Event("change", { bubbles: true }));
      });
      label.parentNode.appendChild(button);
      show();
    }
    tbody.querySelectorAll("tr[data-spare]").forEach(function (row) { if (empty(row) && !row.querySelector("[aria-invalid]")) row.remove(); });
    tbody.querySelectorAll("tr").forEach(removable);
    var next = 0;
    tbody.querySelectorAll("[name^='ev-']").forEach(function (f) { next = Math.max(next, parseInt(f.name.split("-")[1], 10) + 1); });
    add.hidden = false;
    add.addEventListener("click", function () {
      var last = tbody.lastElementChild;
      if (last && empty(last) && !last.classList.contains("removed")) { last.querySelector("select").focus(); return; }
      var html = template.innerHTML.replace(/__i__/g, String(next++));
      tbody.insertAdjacentHTML("beforeend", html);
      var row = tbody.lastElementChild;
      removable(row);
      row.querySelectorAll("[data-date-field]").forEach(dateField);
      row.querySelector("select").focus();
    });
  });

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
