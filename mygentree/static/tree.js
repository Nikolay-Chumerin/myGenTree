/* Tree renderer: lays out the JSON from /tree as an SVG with pan & zoom.
   No dependencies. Ancestors (node.parents) fan out on one side of the focus person, descendants
   (node.unions[].children, partners listed under each card) on the other; generations run
   left-to-right or top-to-bottom. Large branches start folded; clicking a card unfolds it and
   folds unrelated branches. */
(function () {
  "use strict";
  var svg = document.getElementById("tree-svg");
  var stage = document.getElementById("tree-stage");
  var dataEl = document.getElementById("tree-data");
  if (!svg || !dataEl) return;
  var data = JSON.parse(dataEl.textContent);
  var personUrl = document.currentScript.dataset.personUrl;
  var editUrl = document.currentScript.dataset.editUrl;
  var portraitUrl = document.currentScript.dataset.portraitUrl;
  var treeUrl = document.currentScript.dataset.treeUrl;
  var T = JSON.parse(stage.dataset.i18n || "{}");
  function tr(key) { return T[key] !== undefined ? T[key] : key; }

  var CARD_W = 200, CARD_H = 56, COL_GAP = 90, ROW_GAP = 18, UNION_H = 16, MIN_VIEW_W = 1100, TOP = 56; /* TOP clears the toolbar */
  var V_ROW_GAP = 24, V_LEVEL_GAP = 64;
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var NODE_MS = reduceMotion ? 0 : 450, CAMERA_MS = reduceMotion ? 0 : 500;
  var NS = "http://www.w3.org/2000/svg";
  var ORIENT_KEY = "mygentree.treeOrientation", vertical = false;
  try { vertical = localStorage.getItem(ORIENT_KEY) === "vertical"; } catch (e) { /* storage unavailable */ }

  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }

  /* ---- model: one view-node per card (a person may appear more than once).
     side: -1 ancestors, +1 descendants, 0 the focus person (who may have both) ---- */
  function unionChildren(d) {
    var out = [];
    (d.unions || []).forEach(function (u) { u.children.forEach(function (c) { out.push(c); }); });
    return out;
  }
  function extraHeight(d) { return (d.unions || []).length * UNION_H; }

  var uid = 0, all = [], maxExtra = 0;
  function build(d, parent, depth, side) {
    var n = { uid: uid++, d: d, parent: parent, depth: depth, side: side, collapsed: false, g: null, path: null,
      h: CARD_H + extraHeight(d), x: 0, y: 0, op: 0, from: null, to: null, badges: {} };
    all.push(n);
    maxExtra = Math.max(maxExtra, extraHeight(d));
    var up = side <= 0 ? (d.parents || []).map(function (c) { return build(c, n, depth + 1, -1); }) : [];
    var down = side >= 0 ? unionChildren(d).map(function (c) { return build(c, n, depth + 1, 1); }) : [];
    n.kids = up.concat(down);
    n.size = n.kids.reduce(function (s, k) { return s + k.size; }, 1);
    return n;
  }
  var rootNode = build(data, null, 0, 0);
  rootNode.fold = { "-1": false, "1": false };
  var SIDES = [-1, 1];

  function walk(n, fn) { fn(n); n.kids.forEach(function (k) { walk(k, fn); }); }
  function kidsOn(n, side) { return n.kids.filter(function (k) { return k.side === side; }); }
  function isFolded(n, side) { return n.side === 0 ? n.fold[side] : n.collapsed; }
  function setFold(n, side, v) { if (n.side === 0) n.fold[side] = v; else n.collapsed = v; }
  function shown(n, side) { return isFolded(n, side) ? [] : kidsOn(n, side); }
  function visibleRows(n, side) {
    var k = shown(n, side);
    return k.length ? k.reduce(function (s, c) { return s + visibleRows(c, side); }, 0) : 1;
  }

  /* ---- folding: how many cards fit side by side within one generation ---- */
  function rowBudget() {
    var box = stage.getBoundingClientRect();
    if (vertical) return Math.max(4, Math.round(1.8 * MIN_VIEW_W / (CARD_W + V_ROW_GAP)));
    var viewH = MIN_VIEW_W * Math.max(box.height, 1) / Math.max(box.width, 1);
    return Math.max(6, Math.round(1.6 * viewH / (CARD_H + ROW_GAP + UNION_H)));
  }
  /* breadth-first: open shallow generations first, stop before the visible rows exceed the budget */
  function unfold(start, side, budget) {
    var kids = kidsOn(start, side);
    kids.forEach(function (k) { walk(k, function (n) { n.collapsed = true; }); });
    setFold(start, side, false);
    var rows = Math.max(kids.length, 1), queue = kids.slice();
    while (queue.length) {
      var n = queue.shift();
      if (!n.kids.length) continue;
      var add = n.kids.length - 1;
      if (rows + add > budget) continue;
      n.collapsed = false;
      rows += add;
      queue.push.apply(queue, n.kids);
    }
  }
  function unfoldRoot() { SIDES.forEach(function (s) { unfold(rootNode, s, rowBudget()); }); }
  var selected = null;
  function select(n) {
    selected = n;
    if (n === rootNode) { unfoldRoot(); update(true); return; }
    var side = n.side;
    kidsOn(rootNode, side).forEach(function (k) { walk(k, function (m) { m.collapsed = true; }); });
    rootNode.fold[side] = false;
    for (var a = n.parent; a !== rootNode; a = a.parent) a.collapsed = false;
    unfold(n, side, rowBudget() - visibleRows(rootNode, side) + 1);
    /* the other side keeps just its first generation */
    unfold(rootNode, -side, kidsOn(rootNode, -side).length);
    update(true);
  }
  function toggle(n, side) {
    if (!isFolded(n, side)) { setFold(n, side, true); update(true); }
    else if (n === rootNode) { unfold(rootNode, side, rowBudget()); update(true); }
    else select(n);
  }

  /* ---- layout: generation along one axis, sibling order along the other ---- */
  function breadth(n) { return vertical ? CARD_W : n.h; }
  function levelSize() { return vertical ? CARD_H + maxExtra + V_LEVEL_GAP : CARD_W + COL_GAP; }
  var bounds = { x: 0, y: 0, w: MIN_VIEW_W, h: 600 };
  function layout() {
    var visible = [rootNode], gap = vertical ? V_ROW_GAP : ROW_GAP;
    rootNode.c = 0;
    SIDES.forEach(function (side) {
      var next = 0, members = [];
      function place(n) {
        var kids = shown(n, side);
        kids.forEach(place);
        var c = kids.length ? (kids[0].c + kids[kids.length - 1].c) / 2 : next + breadth(n) / 2;
        if (!kids.length) next += breadth(n) + gap;
        if (n === rootNode) return c;
        n.c = c; members.push(n);
      }
      var rc = place(rootNode);
      /* line this side up with the focus card */
      members.forEach(function (n) { n.c -= rc; visible.push(n); });
    });
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    visible.forEach(function (n) {
      var level = n.side * n.depth * levelSize();
      n.to = vertical ? { x: n.c - CARD_W / 2, y: level, op: 1 } : { x: level, y: n.c - n.h / 2, op: 1 };
      x0 = Math.min(x0, n.to.x); y0 = Math.min(y0, n.to.y);
      x1 = Math.max(x1, n.to.x + CARD_W); y1 = Math.max(y1, n.to.y + n.h);
    });
    bounds = { x: x0 - 40, y: y0 - 30 - TOP, w: x1 - x0 + 80, h: y1 - y0 + 60 + TOP };
    return visible;
  }

  /* ---- draw ---- */
  var root = el("g", { "class": "tree-root" }, svg);
  var defs = el("defs", {}, root);
  var linkLayer = el("g", { "class": "links" }, root);
  var nodeLayer = el("g", { "class": "nodes" }, root);

  function drawNode(node) {
    var n = node.d;
    var g = el("g", { "class": "node sex-" + (n.sex || "U") + (node === rootNode ? " focus" : "") });
    el("rect", { width: CARD_W, height: CARD_H, rx: 6, ry: 6, "class": "card-bg" }, g);
    /* accent bar sits inside the outline: inset by the stroke, clipped to the card's rounded corner */
    var clipId = "clip-" + node.uid;
    var clip = el("clipPath", { id: clipId }, defs);
    el("rect", { x: 0.5, y: 0.5, width: CARD_W - 1, height: CARD_H - 1, rx: 5.5, ry: 5.5 }, clip);
    el("rect", { x: 0.5, y: 0.5, width: 5, height: CARD_H - 1, "class": "card-accent", "clip-path": "url(#" + clipId + ")" }, g);
    if (n.deceased) {
      /* mourning ribbon: double black band across the top-left corner, clipped to the card */
      el("path", { d: "M-3 13 L13 -3 M-3 21 L21 -3", "class": "mourning", "clip-path": "url(#" + clipId + ")" }, g);
    }
    /* portrait: a round photo on the left pushes the text over */
    var tx = 14, maxName = 22, maxDates = 28;
    if (n.portrait) {
      var r = (CARD_H - 16) / 2, cx = 12 + r, cy = CARD_H / 2;
      var pc = el("clipPath", { id: "photo-" + node.uid }, defs);
      el("circle", { cx: cx, cy: cy, r: r }, pc);
      el("circle", { cx: cx, cy: cy, r: r + 1, "class": "photo-ring" }, g);
      el("image", { href: portraitUrl.replace("PID", n.id), x: cx - r, y: cy - r, width: 2 * r, height: 2 * r,
        preserveAspectRatio: "xMidYMid slice", "clip-path": "url(#photo-" + node.uid + ")" }, g);
      tx = cx + r + 9; maxName = 17; maxDates = 22;
    }
    var a = el("a", { href: personUrl.replace("PID", n.id) }, g);
    el("title", {}, a).textContent = n.name;
    var name = el("text", { x: tx, y: 23, "class": "name" }, a);
    name.textContent = n.name.length > maxName ? n.name.slice(0, maxName - 1) + "…" : n.name;
    var dates = el("text", { x: tx, y: 43, "class": "dates" }, g);
    var death = n.death || (n.deceased ? "†" : "");
    var span = (n.birth || "") + ((n.birth || death) ? " – " : "") + (death || (n.living ? tr(n.sex === "F" ? "living (female)" : "living") : ""));
    dates.textContent = span.length > maxDates ? span.slice(0, maxDates - 1) + "…" : span;
    if (n.relation && n.relation !== "birth") {
      var tag = el("text", { x: CARD_W - 26, y: 14, "class": "rel", "text-anchor": "end" }, g);
      tag.textContent = tr(n.relation);
    }
    /* edit affordance in the top-right corner */
    var edit = el("a", { href: editUrl.replace("PID", n.id), "class": "edit" }, g);
    el("title", {}, edit).textContent = tr("edit");
    el("rect", { x: CARD_W - 22, y: 4, width: 18, height: 18, rx: 4, "class": "edit-bg" }, edit);
    var pen = el("text", { x: CARD_W - 13, y: 17, "class": "edit-icon", "text-anchor": "middle" }, edit);
    pen.textContent = "✎";
    (n.unions || []).forEach(function (u, i) {
      var t = el("text", { x: 14, y: CARD_H + 12 + i * UNION_H, "class": "union" }, g);
      t.textContent = "∞ " + (u.partner ? u.partner.name : tr("unknown partner"));
      if (u.partner) {
        /* a partner opens their own tree; only the name and the pen leave the tree */
        var link = el("a", { href: treeUrl.replace("PID", u.partner.id), "class": "partner" }, g);
        el("title", {}, link).textContent = tr("show in tree");
        link.appendChild(t);
      }
    });
    /* fold badge on each outgoing edge: "+N" hidden relatives, or "−" to fold */
    SIDES.forEach(function (side) {
      var kids = kidsOn(node, side);
      if (!kids.length) return;
      var label = "+" + kids.reduce(function (s, k) { return s + k.size; }, 0);
      var b = { label: label, w: Math.max(22, 10 + 7 * label.length) };
      b.g = el("g", { "class": "fold", tabindex: 0, role: "button" }, g);
      b.title = el("title", {}, b.g);
      b.bg = el("rect", { height: 18, rx: 9, "class": "fold-bg" }, b.g);
      b.text = el("text", { y: 13, "text-anchor": "middle", "class": "fold-text" }, b.g);
      b.g.addEventListener("click", function (e) { e.stopPropagation(); toggle(node, side); });
      b.g.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); toggle(node, side); }
      });
      node.badges[side] = b;
    });
    g.addEventListener("click", function (e) {
      if (e.target.closest && e.target.closest("a")) return;  /* name, partner and edit links navigate */
      select(node);
    });
    return g;
  }
  function syncFold(n) {
    SIDES.forEach(function (side) {
      var b = n.badges[side];
      if (!b) return;
      var open = !isFolded(n, side), w = open ? 18 : b.w;
      b.text.textContent = open ? "−" : b.label;
      b.bg.setAttribute("width", w);
      b.text.setAttribute("x", w / 2);
      b.title.textContent = tr(open ? "fold" : "unfold");
      var x = vertical ? CARD_W / 2 - w / 2 : (side > 0 ? CARD_W + 4 : -4 - w);
      var y = vertical ? (side > 0 ? n.h + 4 : -22) : CARD_H / 2 - 9;
      b.g.setAttribute("transform", "translate(" + x + "," + y + ")");
    });
  }

  /* link from a card's outgoing edge (towards side) to the relative's facing edge */
  function linkPath(p, k) {
    var s = k.side, x1, y1, x2, y2;
    if (vertical) {
      x1 = p.x + CARD_W / 2; y1 = s > 0 ? p.y + p.h : p.y;
      x2 = k.x + CARD_W / 2; y2 = s > 0 ? k.y : k.y + k.h;
      var my = (y1 + y2) / 2;
      return "M" + x1 + "," + y1 + " C" + x1 + "," + my + " " + x2 + "," + my + " " + x2 + "," + y2;
    }
    x1 = s > 0 ? p.x + CARD_W : p.x; y1 = p.y + CARD_H / 2;
    x2 = s > 0 ? k.x : k.x + CARD_W; y2 = k.y + CARD_H / 2;
    var mx = (x1 + x2) / 2;
    return "M" + x1 + "," + y1 + " C" + mx + "," + y1 + " " + mx + "," + y2 + " " + x2 + "," + y2;
  }
  function paint(n) {
    n.g.setAttribute("transform", "translate(" + n.x + "," + n.y + ")");
    n.g.style.opacity = n.op;
    if (n.path) { n.path.setAttribute("d", linkPath(n.parent, n)); n.path.style.opacity = n.op; }
  }

  /* ---- node transitions: tween every card from where it is to its new slot ---- */
  var nodeAnim = null;
  function update(animate) {
    var visible = layout(), isVisible = {};
    visible.forEach(function (n) { isVisible[n.uid] = true; });
    function anchor(n) { var a = n.parent; while (a && !isVisible[a.uid]) a = a.parent; return a || rootNode; }
    /* pre-order so a parent's start position is known before its entering children use it */
    walk(rootNode, function (n) {
      if (isVisible[n.uid]) {
        if (!n.g) {
          n.g = drawNode(n);
          nodeLayer.appendChild(n.g);
          if (n.parent) {
            var b = n.d.relation;
            n.path = el("path", { "class": "link" + (b && b !== "birth" ? " link-" + b : "") }, linkLayer);
            if (b && b !== "birth") n.path.setAttribute("stroke-dasharray", "6 4");
          }
          var p = n.parent && n.parent.g ? n.parent : null;
          n.x = p ? p.x : n.to.x; n.y = p ? p.y : n.to.y; n.op = 0;
        }
        n.g.classList.toggle("selected", n === selected);
        syncFold(n);
      } else if (n.g) {
        var a = anchor(n);
        n.to = { x: a.to.x, y: a.to.y, op: 0 };
      }
      if (n.g) n.from = { x: n.x, y: n.y, op: n.op };
    });
    var dur = animate ? NODE_MS : 0, t0 = performance.now();
    if (nodeAnim) cancelAnimationFrame(nodeAnim);
    (function frame(now) {
      var t = dur ? Math.min(1, (now - t0) / dur) : 1, k = ease(t);
      all.forEach(function (n) {
        if (!n.g) return;
        n.x = n.from.x + (n.to.x - n.from.x) * k;
        n.y = n.from.y + (n.to.y - n.from.y) * k;
        n.op = n.from.op + (n.to.op - n.from.op) * k;
      });
      all.forEach(function (n) { if (n.g) paint(n); });
      if (t < 1) { nodeAnim = requestAnimationFrame(frame); return; }
      nodeAnim = null;
      all.forEach(function (n) {
        if (n.g && !isVisible[n.uid]) {
          n.g.remove(); n.g = null; n.badges = {};
          if (n.path) { n.path.remove(); n.path = null; }
        }
      });
    })(t0);
    fit(animate);
  }

  /* ---- camera: viewBox with eased transitions, inertial pan, wheel zoom ---- */
  var vb = { x: 0, y: 0, w: MIN_VIEW_W, h: 600 }, goal = null, camAnim = null, glide = null;
  function apply() { svg.setAttribute("viewBox", vb.x + " " + vb.y + " " + vb.w + " " + vb.h); }
  function stopCamera() {
    if (camAnim) cancelAnimationFrame(camAnim);
    if (glide) cancelAnimationFrame(glide);
    camAnim = glide = null; goal = null;
  }
  function moveTo(target, ms) {
    stopCamera();
    if (!ms) { vb = target; apply(); return; }
    var from = vb, t0 = performance.now();
    goal = target;
    (function frame(now) {
      var k = ease(Math.min(1, (now - t0) / ms));
      vb = { x: from.x + (target.x - from.x) * k, y: from.y + (target.y - from.y) * k,
        w: from.w + (target.w - from.w) * k, h: from.h + (target.h - from.h) * k };
      apply();
      if (k < 1) camAnim = requestAnimationFrame(frame); else { camAnim = null; goal = null; }
    })(t0);
  }
  function fit(animate) {
    var box = stage.getBoundingClientRect();
    var ratio = box.width / Math.max(box.height, 1);
    var w = Math.max(bounds.w, bounds.h * ratio, MIN_VIEW_W), h = w / ratio; /* never zoom closer than ~4 cards wide */
    moveTo({ x: bounds.x + (bounds.w - w) / 2, y: bounds.y + (bounds.h - h) / 2, w: w, h: h }, animate ? CAMERA_MS : 0);
  }
  function zoom(factor, fx, fy, ms) {
    var cur = goal || vb;
    fx = fx === undefined ? 0.5 : fx; fy = fy === undefined ? 0.5 : fy;
    var cx = cur.x + fx * cur.w, cy = cur.y + fy * cur.h;
    var nw = Math.min(Math.max(cur.w * factor, 200), Math.max(bounds.w, MIN_VIEW_W) * 6), nh = nw * (cur.h / cur.w);
    moveTo({ x: cx - fx * nw, y: cy - fy * nh, w: nw, h: nh }, ms === undefined ? CAMERA_MS / 2 : ms);
  }
  function pan(dx, dy) {
    var cur = goal || vb;
    moveTo({ x: cur.x + dx, y: cur.y + dy, w: cur.w, h: cur.h }, CAMERA_MS / 2);
  }
  svg.addEventListener("wheel", function (e) {
    e.preventDefault();
    var box = svg.getBoundingClientRect();
    zoom(e.deltaY > 0 ? 1.15 : 1 / 1.15, (e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height, reduceMotion ? 0 : 160);
  }, { passive: false });

  /* drag with the left or middle button; the middle button never triggers the browser's autoscroll */
  var drag = null;
  svg.addEventListener("mousedown", function (e) { if (e.button === 1) e.preventDefault(); });
  svg.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 && e.button !== 1) return;
    if (e.button === 1) e.preventDefault();
    stopCamera();
    /* no pointer capture: capturing re-targets the click to the <svg>, which breaks the <a> links */
    drag = { x: e.clientX, y: e.clientY, vx: vb.x, vy: vb.y, moved: false, lx: e.clientX, ly: e.clientY, lt: performance.now(), sx: 0, sy: 0 };
    if (e.button === 1) svg.classList.add("panning");
  });
  window.addEventListener("pointermove", function (e) {
    if (!drag) return;
    var box = svg.getBoundingClientRect(), scale = vb.w / box.width;
    if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 3) { drag.moved = true; svg.classList.add("panning"); }
    vb.x = drag.vx - (e.clientX - drag.x) * scale; vb.y = drag.vy - (e.clientY - drag.y) * scale; apply();
    /* smoothed velocity (svg units per ms) for the release glide */
    var now = performance.now(), dt = Math.max(now - drag.lt, 1);
    drag.sx = 0.7 * drag.sx + 0.3 * (-(e.clientX - drag.lx) * scale / dt);
    drag.sy = 0.7 * drag.sy + 0.3 * (-(e.clientY - drag.ly) * scale / dt);
    drag.lx = e.clientX; drag.ly = e.clientY; drag.lt = now;
  });
  window.addEventListener("pointerup", function () {
    if (!drag) return;
    svg.classList.remove("panning");
    if (drag.moved) svg.classList.add("dragged");
    var vx = drag.sx, vy = drag.sy, idle = performance.now() - drag.lt;
    drag = null;
    if (reduceMotion || idle > 80 || Math.abs(vx) + Math.abs(vy) < 0.02) return;
    var last = performance.now();
    (function frame(now) {
      var dt = now - last; last = now;
      vb.x += vx * dt; vb.y += vy * dt; apply();
      var decay = Math.pow(0.995, dt);
      vx *= decay; vy *= decay;
      glide = Math.abs(vx) + Math.abs(vy) > 0.005 ? requestAnimationFrame(frame) : null;
    })(last);
  });
  function swallowAfterDrag(e) {
    if (svg.classList.contains("dragged")) { e.preventDefault(); e.stopPropagation(); svg.classList.remove("dragged"); }
  }
  svg.addEventListener("click", swallowAfterDrag, true);
  svg.addEventListener("auxclick", swallowAfterDrag, true);  /* middle-drag must not open a link in a new tab */

  svg.addEventListener("keydown", function (e) {
    var step = vb.w * 0.08;
    if (e.key === "+" || e.key === "=") zoom(1 / 1.2);
    else if (e.key === "-") zoom(1.2);
    else if (e.key === "ArrowLeft") pan(-step, 0);
    else if (e.key === "ArrowRight") pan(step, 0);
    else if (e.key === "ArrowUp") pan(0, -step);
    else if (e.key === "ArrowDown") pan(0, step);
    else if (e.key === "0") fit(true);
    else return;
    e.preventDefault();
  });
  stage.querySelectorAll("[data-zoom]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var z = btn.dataset.zoom;
      if (z === "in") zoom(1 / 1.25); else if (z === "out") zoom(1.25); else fit(true);
    });
  });
  window.addEventListener("resize", function () { fit(false); });

  var orientBtn = document.getElementById("tree-orient");
  function syncOrientBtn() { if (orientBtn) orientBtn.textContent = vertical ? "⇄ " + tr("horizontal") : "⇅ " + tr("vertical"); }
  if (orientBtn) orientBtn.addEventListener("click", function () {
    vertical = !vertical;
    try { localStorage.setItem(ORIENT_KEY, vertical ? "vertical" : "horizontal"); } catch (e) { /* storage unavailable */ }
    syncOrientBtn();
    /* the budget depends on the orientation, so refold around the current selection */
    if (selected) select(selected); else { unfoldRoot(); update(true); }
  });
  syncOrientBtn();

  unfoldRoot();
  update(false);
})();
