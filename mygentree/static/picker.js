/* Person picker: every [data-picker] (macro person_picker) becomes a search-as-you-type combobox
   (ARIA 1.2, list autocomplete) over GET /api/people. The server's fallback (a <select>, or a search on the
   people list) is replaced by a text input and a hidden input carrying the chosen person's id.
   data-exclude on the picker leaves that person out of the results; it may change (tree.js).
   An input[data-suggest] (the masthead search) gets the same suggestions; choosing one opens the profile. */
(function () {
  var body = document.body, count = 0;

  function enhance(box) {
    var select = box.querySelector("select"), hidden = box.querySelector("input[type=hidden]");
    var src = select || hidden, n = ++count;
    if (!src) return;
    var field = document.createElement("input");
    field.type = "hidden"; field.name = src.name; field.value = src.value;
    var input = document.createElement("input");
    input.type = "text"; input.className = "picker-input"; input.autocomplete = "off"; input.spellcheck = false;
    input.placeholder = body.dataset.pickerPlaceholder || "";
    var chosen = select ? (select.value ? select.options[select.selectedIndex] : null) : hidden;
    input.value = chosen ? chosen.dataset.label || "" : "";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", "picker-list-" + n);
    ["aria-invalid", "aria-describedby"].forEach(function (a) { if (src.hasAttribute(a)) input.setAttribute(a, src.getAttribute(a)); });
    input.required = src.required || src.hasAttribute("data-required");
    var list = document.createElement("ul");
    list.id = "picker-list-" + n; list.className = "picker-list"; list.hidden = true;
    list.setAttribute("role", "listbox");
    src.parentNode.insertBefore(field, src);
    src.replaceWith(input);
    var fallback = box.querySelector(".picker-fallback");
    if (fallback) fallback.remove();
    box.appendChild(list);

    combobox(input, list, box, {
      limit: 20, autoFirst: true, exclude: function () { return box.dataset.exclude; },
      clear: function () { field.value = ""; },
      choose: function (p) {
        field.value = p.id; input.value = p.name;
        field.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  }

  /* the masthead search: suggestions open a profile; Enter on free text still searches the list.
     The only match is highlighted, so a few letters and Enter open a profile. */
  function suggest(input) {
    var form = input.form, n = ++count;
    var list = document.createElement("ul");
    list.id = "picker-list-" + n; list.className = "picker-list"; list.hidden = true;
    list.setAttribute("role", "listbox");
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", list.id);
    form.classList.add("picker");
    form.appendChild(list);
    combobox(input, list, form, {
      limit: 8, autoFirst: false,
      choose: function (p) { location.href = form.dataset.personUrl.replace("PID", encodeURIComponent(p.id)); }
    });
  }

  function combobox(input, list, box, opts) {
    var items = [], active = -1, timer = null, seq = 0;
    function close() {
      list.hidden = true; active = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function move(i) {
      var options = list.querySelectorAll("[role=option]:not([aria-disabled])");
      if (!options.length) return;
      active = i;
      options.forEach(function (o, j) { o.setAttribute("aria-selected", j === i ? "true" : "false"); });
      input.setAttribute("aria-activedescendant", options[i].id);
      options[i].scrollIntoView({ block: "nearest" });
    }
    function choose(i) {
      var p = items[i];
      close();
      opts.choose(p);
    }
    function option(p, i) {
      var li = document.createElement("li");
      li.id = list.id + "-" + i;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      var avatar = document.createElement("span");
      avatar.className = "avatar" + (p.portrait ? "" : " empty");
      avatar.setAttribute("aria-hidden", "true");
      if (p.portrait) {
        var img = document.createElement("img");
        img.src = p.portrait; img.alt = ""; img.loading = "lazy"; img.setAttribute("style", p.style || "");
        avatar.appendChild(img);
      }
      var text = document.createElement("span");
      text.className = "picker-text";
      var name = document.createElement("span");
      name.className = "picker-name"; name.textContent = p.name;
      text.appendChild(name);
      var meta = [p.lifespan, p.parents.length ? (body.dataset.pickerChildOf || "{names}").replace("{names}", p.parents.join(", ")) : ""]
        .filter(Boolean).join(" · ");
      if (meta) {
        var small = document.createElement("small");
        small.className = "muted"; small.textContent = meta;
        text.appendChild(small);
      }
      li.appendChild(avatar); li.appendChild(text);
      /* mousedown, not click: the input keeps the focus, so blur does not close the list first */
      li.addEventListener("mousedown", function (e) { e.preventDefault(); choose(i); });
      return li;
    }
    function show(data) {
      items = data; list.innerHTML = "";
      if (!data.length) {
        var none = document.createElement("li");
        none.setAttribute("role", "option"); none.setAttribute("aria-disabled", "true");
        none.className = "picker-none"; none.textContent = body.dataset.pickerNone || "";
        list.appendChild(none);
      }
      data.forEach(function (p, i) { list.appendChild(option(p, i)); });
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      if (data.length && (opts.autoFirst || data.length === 1)) move(0); else { active = -1; input.removeAttribute("aria-activedescendant"); }
    }
    function search() {
      var mine = ++seq, exclude = opts.exclude && opts.exclude();
      var url = box.dataset.api + "?limit=" + opts.limit + "&q=" + encodeURIComponent(input.value.trim());
      if (exclude) url += "&exclude=" + encodeURIComponent(exclude);
      fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : []; })
        .then(function (data) { if (mine === seq && document.activeElement === input) show(data); })
        .catch(function () {});
    }

    input.addEventListener("input", function () {
      if (opts.clear) opts.clear();
      clearTimeout(timer);
      if (!input.value.trim()) { seq++; close(); return; }
      timer = setTimeout(search, 150);
    });
    input.addEventListener("keydown", function (e) {
      var open = !list.hidden && items.length > 0;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (list.hidden) search(); else if (open) move(Math.min(active + 1, items.length - 1));
      } else if (e.key === "ArrowUp") {
        if (open) { e.preventDefault(); move(Math.max(active - 1, 0)); }
      } else if (e.key === "Enter") {
        if (open && active >= 0) { e.preventDefault(); choose(active); }
      } else if (e.key === "Escape") {
        /* first Esc closes the list, the second clears the choice; neither closes a surrounding dialog */
        if (!list.hidden) { e.preventDefault(); close(); }
        else if (input.value) { e.preventDefault(); input.value = ""; if (opts.clear) opts.clear(); }
      }
    });
    input.addEventListener("blur", function () { seq++; close(); });
    if (input.form) input.form.addEventListener("reset", function () {
      setTimeout(function () { input.value = ""; if (opts.clear) opts.clear(); close(); }, 0);
    });
    }

  document.querySelectorAll("[data-picker]").forEach(enhance);
  document.querySelectorAll("input[data-suggest]").forEach(suggest);
})();
