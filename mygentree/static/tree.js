/* Tree renderer: lays out the JSON from /tree as an SVG with pan & zoom.
   No dependencies. Ancestors (node.parents) fan out on one side of the focus person, descendants
   (node.unions[].children, partners listed under each card) on the other; generations run
   left-to-right or top-to-bottom. Large branches start folded; clicking a card unfolds it and
   folds unrelated branches. */
(function () {
  "use strict";
  var svg = document.getElementById("tree-svg");
  var stage = document.getElementById("tree-stage");
  /* the stage reaches down to the bottom of the window (the text outline stays below, by scrolling) */
  function sizeStage() {
    var top = stage.getBoundingClientRect().top + window.scrollY;
    stage.style.height = Math.max(420, window.innerHeight - top - 12) + "px";
  }
  sizeStage();
  var dataEl = document.getElementById("tree-data");
  if (!svg || !dataEl) return;
  var data = JSON.parse(dataEl.textContent);
  var personUrl = document.currentScript.dataset.personUrl;
  var editUrl = document.currentScript.dataset.editUrl;
  var portraitUrl = document.currentScript.dataset.portraitUrl;
  var treeUrl = document.currentScript.dataset.treeUrl;
  var deleteUrl = document.currentScript.dataset.deleteUrl;
  /* this page, reopened with a card selected: where edits started from the tree return to */
  function hereUrl(id) { return location.pathname + location.search + (id ? "#sel=" + encodeURIComponent(id) : ""); }
  function withBack(url, id) { return url + (url.indexOf("?") < 0 ? "?" : "&") + "back=" + encodeURIComponent(hereUrl(id)); }
  var T = JSON.parse(stage.dataset.i18n || "{}");
  var lifeStatus = stage.dataset.lifeStatus || "deceased";  /* none | deceased | both (Settings) */
  function tr(key) { return T[key] !== undefined ? T[key] : key; }

  var CARD_W = 200, BASE_H = 56, CARD_H = BASE_H, NAME_LINE_H = 17, COL_GAP = 90, ROW_GAP = 18, UNION_H = 16, MIN_VIEW_W = 1100, TOP = 56; /* TOP clears the toolbar */
  var PHONE_VIEW_W = 460;  /* on a phone, never zoom out further than ~2 cards across when framing */
  var V_ROW_GAP = 24, V_LEVEL_GAP = 64;
  function mq(q) { return window.matchMedia ? window.matchMedia(q) : { matches: false }; }
  var reduceMotion = mq("(prefers-reduced-motion: reduce)").matches;
  var phone = mq("(max-width: 700px)"), coarse = mq("(pointer: coarse)");
  function minViewW() { return phone.matches ? PHONE_VIEW_W : MIN_VIEW_W; }
  var NODE_MS = reduceMotion ? 0 : 450, CAMERA_MS = reduceMotion ? 0 : 500;
  var NS = "http://www.w3.org/2000/svg";
  var ORIENT_KEY = "mygentree.treeOrientation", vertical = false;
  try {
    var savedOrient = localStorage.getItem(ORIENT_KEY);
    /* without a saved choice, a phone held upright gets generations top-to-bottom */
    vertical = savedOrient ? savedOrient === "vertical" : phone.matches && window.innerHeight > window.innerWidth;
  } catch (e) { /* storage unavailable */ }
  var NAMES_KEY = "mygentree.treeFullNames", fullNames = false;
  try { fullNames = localStorage.getItem(NAMES_KEY) === "full"; } catch (e) { /* storage unavailable */ }

  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }

  /* ---- model: one view-node per card, each person at most once.
     dir is the generation step from the node's parent card (-1 older, +1 younger, 0 the focus).
     Every card can open both ways: its far side continues away from the focus (parents of an
     ancestor, children of a descendant), its near side reaches back for collateral relatives
     (an ancestor's other children, a descendant's other parent) ---- */
  var graph = data.graph, people = graph.people, asPartner = {}, asChild = {};
  graph.families.forEach(function (f) {
    f.partners.forEach(function (p) { (asPartner[p] = asPartner[p] || []).push(f); });
    f.children.forEach(function (c) { (asChild[c.id] = asChild[c.id] || []).push({ fam: f, relation: c.relation }); });
  });
  function unionsOf(id) {
    return (asPartner[id] || []).map(function (f) {
      var other = f.partners.filter(function (p) { return p !== id; })[0];
      return { partner: other ? people[other] : null };
    });
  }
  /* relatives one generation away in direction dir, as [{id, relation}] */
  function relatives(id, dir) {
    var out = [];
    if (dir < 0) {
      (asChild[id] || []).forEach(function (l) {
        l.fam.partners.forEach(function (p) { out.push({ id: p, relation: l.relation }); });
      });
    } else {
      (asPartner[id] || []).forEach(function (f) {
        f.children.forEach(function (c) { out.push({ id: c.id, relation: c.relation }); });
      });
    }
    return out;
  }
  function extraHeight(d) { return (d.unions || []).length * UNION_H; }
  /* the portrait keeps one size whatever the card height, so the text column never narrows */
  var PHOTO_R = (BASE_H - 16) / 2, TEXT_PAD = 8;
  function textX(d) { return d.portrait ? 12 + 2 * PHOTO_R + 9 : 14; }
  /* pixels a name line may use: up to the edit pen in the top-right corner */
  function nameWidth(d) { return CARD_W - 26 - textX(d); }
  /* rendered width of a string in a card text class, measured with the tree's own CSS (cached) */
  var probes = {}, widths = {};
  function textWidth(str, cls) {
    var key = cls + "\u0000" + str;
    if (widths[key] === undefined) {
      var t = probes[cls];
      if (!t) t = probes[cls] = el("text", { x: -9999, y: -9999, "class": cls, "aria-hidden": "true", visibility: "hidden" }, svg);
      t.textContent = str;
      var w = 0;
      try { w = t.getComputedTextLength(); } catch (e) { /* not rendered */ }
      /* hidden stage (no layout yet): fall back to a generous per-character estimate */
      widths[key] = w > 0 ? w : str.length * (cls === "name" ? 9 : 7);
    }
    return widths[key];
  }
  /* cut text to fit `px`, ending with an ellipsis when shortened */
  function fitText(str, px, cls) {
    if (textWidth(str, cls) <= px) return str;
    var lo = 0, hi = str.length;
    while (lo < hi) {
      var mid = (lo + hi + 1) >> 1;
      if (textWidth(str.slice(0, mid) + "…", cls) <= px) lo = mid; else hi = mid - 1;
    }
    return str.slice(0, lo) + "…";
  }
  /* word-wrap a name into lines at most `px` wide; over-long words are split */
  function wrapName(name, px) {
    var lines = [], line = "";
    function fits(s) { return textWidth(s, "name") <= px; }
    name.split(/\s+/).forEach(function (w) {
      while (w && !fits(w)) {
        if (line) { lines.push(line); line = ""; }
        var k = 1;
        while (k < w.length && fits(w.slice(0, k + 1))) k++;
        lines.push(w.slice(0, k)); w = w.slice(k);
      }
      if (!w) return;
      if (line && !fits(line + " " + w)) { lines.push(line); line = w; }
      else line = line ? line + " " + w : w;
    });
    if (line || !lines.length) lines.push(line);
    return lines;
  }
  /* every card shares one height, tall enough for the longest wrapped name when full names are on */
  function setCardHeight() {
    var lines = 1;
    if (fullNames) for (var id in people) lines = Math.max(lines, wrapName(people[id].name || "", nameWidth(people[id])).length);
    CARD_H = BASE_H + (lines - 1) * NAME_LINE_H;
    all.forEach(function (n) { n.h = CARD_H + extraHeight(n.d); });
  }

  var uid = 0, all = [], maxExtra = 0, placed = {};
  function makeNode(id, parent, dir, relation) {
    var d = {}, p = people[id];
    for (var key in p) d[key] = p[key];
    d.relation = relation;
    d.unions = dir >= 0 ? unionsOf(id) : [];  /* partners are listed under cards that show children */
    var n = { uid: uid++, d: d, parent: parent, dir: dir, gen: parent ? parent.gen + dir : 0, kids: [],
      fold: { "-1": true, "1": true }, g: null, path: null, h: CARD_H + extraHeight(d),
      x: 0, y: 0, op: 0, from: null, to: null, badges: {} };
    placed[id] = true;
    all.push(n);
    maxExtra = Math.max(maxExtra, extraHeight(d));
    if (parent) parent.kids.push(n);
    return n;
  }
  function grow(n, dir) {
    var out = [];
    relatives(n.d.id, dir).forEach(function (r) {
      if (people[r.id] && !placed[r.id]) out.push(makeNode(r.id, n, dir, r.relation));
    });
    return out;
  }
  var rootNode = makeNode(data.id, null, 0, data.relation);
  rootNode.fold = { "-1": false, "1": false };
  var SIDES = [-1, 1];
  /* direct lines first, so they win over any collateral path to the same person */
  var direct = [rootNode], queue = grow(rootNode, -1).concat(grow(rootNode, 1));
  while (queue.length) {
    var q = queue.shift();
    direct.push(q);
    queue = queue.concat(grow(q, q.dir));
  }
  direct.forEach(function (n) { if (n !== rootNode) queue = queue.concat(grow(n, -n.dir)); });
  while (queue.length) {
    var c = queue.shift();
    queue = queue.concat(grow(c, c.dir), grow(c, -c.dir));
  }

  function walk(n, fn) { fn(n); n.kids.forEach(function (k) { walk(k, fn); }); }
  function kidsOn(n, side) { return n.kids.filter(function (k) { return k.dir === side; }); }
  function shown(n, side) { return n.fold[side] ? [] : kidsOn(n, side); }
  function visibleRows(n) {
    var k = shown(n, -1).concat(shown(n, 1));
    return k.length ? k.reduce(function (s, c) { return s + visibleRows(c); }, 0) : 1;
  }
  function foldAll(n) { walk(n, function (m) { m.fold = { "-1": true, "1": true }; }); }

  /* ---- folding: how many cards fit side by side within one generation ---- */
  function rowBudget() {
    var box = stage.getBoundingClientRect();
    if (vertical) return Math.max(4, Math.round(1.8 * minViewW() / (CARD_W + V_ROW_GAP)));
    var viewH = minViewW() * Math.max(box.height, 1) / Math.max(box.width, 1);
    return Math.max(6, Math.round(1.6 * viewH / (CARD_H + ROW_GAP + UNION_H)));
  }
  /* breadth-first along the far direction: open shallow generations first, stop before the
     visible rows exceed the budget; collateral (near) sides stay folded */
  function unfold(start, side, budget) {
    var kids = kidsOn(start, side);
    kids.forEach(foldAll);
    start.fold[side] = false;
    var rows = Math.max(kids.length, 1), queue = kids.slice();
    while (queue.length) {
      var n = queue.shift(), far = kidsOn(n, n.dir);
      if (!far.length) continue;
      var add = far.length - 1;
      if (rows + add > budget) continue;
      n.fold[n.dir] = false;
      rows += add;
      queue.push.apply(queue, far);
    }
  }
  /* the layout grows from the anchor: normally the focus, or a card whose focus-facing end was
     folded (then only that card's own branch stays on screen) */
  var anchorNode = rootNode;
  function unfoldRoot() { anchorNode = rootNode; SIDES.forEach(function (s) { unfold(rootNode, s, rowBudget()); }); }
  function openPath(n) { for (var a = n; a.parent; a = a.parent) a.parent.fold[a.dir] = false; }
  var selected = null;
  /* show the path from the focus to n, fold everything else, then open n towards side */
  function select(n, side, still) {
    selected = n;
    if (n === rootNode) { unfoldRoot(); update(!still); return; }
    if (side === undefined) side = n.dir;
    anchorNode = rootNode;
    foldAll(rootNode);
    openPath(n);
    var top = n;
    while (top.parent !== rootNode) top = top.parent;
    /* the other side of the focus keeps just its first generation */
    rootNode.fold[-top.dir] = false;
    unfold(n, side, rowBudget() - visibleRows(rootNode) + 1);
    update(!still);
  }
  /* each end of a link has a badge for the card at that end, acting on everything across it */
  function parentSide(n) { return n.parent ? -n.dir : 0; }
  /* everyone in a person's line on one side: ancestors (-1) or descendants (+1), each counted once */
  var lineMemo = { "-1": {}, "1": {} };
  function lineage(id, side) {
    if (lineMemo[side][id]) return lineMemo[side][id];
    var seen = {}, stack = [id], out = [];
    while (stack.length) {
      relatives(stack.pop(), side).forEach(function (r) {
        if (people[r.id] && !seen[r.id] && r.id !== id) { seen[r.id] = true; out.push(r.id); stack.push(r.id); }
      });
    }
    return (lineMemo[side][id] = out);
  }
  var visibleIds = {};
  /* "+N" counts the person's own ancestors or descendants that are off screen */
  function hiddenLine(n, side) { return lineage(n.d.id, side).filter(function (id) { return !visibleIds[id]; }).length; }
  function badgeState(n, side) {
    var kids = kidsOn(n, side);
    if (side === parentSide(n)) {
      /* the focus-facing end: hides the rest of the tree, or holds collateral relatives */
      if (n === anchorNode) return { open: false, hidden: hiddenLine(n, side) };
      return { open: !kids.length || !n.fold[side], hidden: hiddenLine(n, side) };
    }
    if (!kids.length) return null;
    return { open: !n.fold[side], hidden: hiddenLine(n, side) };
  }
  function toggle(n, side) {
    if (side === parentSide(n)) {
      if (n === anchorNode) { n.fold[side] = false; anchorNode = rootNode; openPath(n); update(true); }
      else if (!kidsOn(n, side).length) { n.fold[side] = true; anchorNode = n; update(true); }
      else if (n.fold[side]) select(n, side);
      else { n.fold[side] = true; update(true); }
    }
    else if (!n.fold[side]) { n.fold[side] = true; update(true); }
    else if (n === rootNode) { unfold(rootNode, side, rowBudget()); update(true); }
    else select(n, side);
  }

  /* ---- layout: generation along one axis, sibling order along the other.
     Each subtree is summarised by a contour (generation -> [lo, hi] along the sibling axis);
     subtrees are packed so contours never overlap in any generation, which also keeps
     collateral branches that grow back towards the focus clear of other cards ---- */
  function breadth(n) { return vertical ? CARD_W : n.h; }
  function levelSize() { return vertical ? CARD_H + maxExtra + V_LEVEL_GAP : CARD_W + COL_GAP; }
  var bounds = { x: 0, y: 0, w: MIN_VIEW_W, h: 600 };
  function shifted(c, o) { var r = {}; for (var g in c) r[g] = [c[g][0] + o, c[g][1] + o]; return r; }
  function merge(a, b) {
    for (var g in b) a[g] = a[g] ? [Math.min(a[g][0], b[g][0]), Math.max(a[g][1], b[g][1])] : b[g];
    return a;
  }
  /* how far `c` must move to clear `obstacle` in every shared generation:
     forward only (dirs = 1), or whichever way is shorter (dirs = 0) */
  function clearance(obstacle, c, gap, dirs) {
    var fwd = 0, back = 0, hit = false;
    for (var g in c) {
      if (!obstacle[g]) continue;
      if (c[g][0] < obstacle[g][1] + gap && c[g][1] > obstacle[g][0] - gap) hit = true;
      fwd = Math.max(fwd, obstacle[g][1] + gap - c[g][0]);
      back = Math.min(back, obstacle[g][0] - gap - c[g][1]);
    }
    if (!hit) return 0;
    return dirs === 1 || fwd <= -back ? fwd : back;
  }
  function contour(n, gap) {
    var own = {};
    own[n.gen] = [-breadth(n) / 2, breadth(n) / 2];
    /* the far side is centred on the card first; the near (collateral) side then makes room */
    var sides = n === rootNode ? SIDES : [n.dir, -n.dir];
    sides.forEach(function (side) {
      var kids = shown(n, side);
      if (!kids.length) return;
      var group = {};
      kids.forEach(function (k, i) {
        var c = contour(k, gap);
        k.o = i ? clearance(group, c, gap, 1) : 0;
        merge(group, shifted(c, k.o));
      });
      var mid = (kids[0].o + kids[kids.length - 1].o) / 2;
      var shift = -mid + clearance(own, shifted(group, -mid), gap, 0);
      kids.forEach(function (k) { k.o += shift; });
      merge(own, shifted(group, shift));
    });
    return own;
  }
  function layout() {
    var visible = [], gap = vertical ? V_ROW_GAP : ROW_GAP;
    contour(anchorNode, gap);
    (function place(n, c) {
      n.c = c;
      visible.push(n);
      SIDES.forEach(function (s) { shown(n, s).forEach(function (k) { place(k, c + k.o); }); });
    })(anchorNode, 0);
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    visible.forEach(function (n) {
      var level = n.gen * levelSize();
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
    ["clip-", "photo-"].forEach(function (pre) {  /* a redrawn card replaces its old clip paths */
      var old = document.getElementById(pre + node.uid);
      if (old) old.remove();
    });
    var clip = el("clipPath", { id: clipId }, defs);
    el("rect", { x: 0.5, y: 0.5, width: CARD_W - 1, height: CARD_H - 1, rx: 5.5, ry: 5.5 }, clip);
    el("rect", { x: 0.5, y: 0.5, width: 5, height: CARD_H - 1, "class": "card-accent", "clip-path": "url(#" + clipId + ")" }, g);
    if (n.deceased && lifeStatus !== "none") {
      /* mourning ribbon: double black band across the top-left corner, clipped to the card */
      el("path", { d: "M-3 13 L13 -3 M-3 21 L21 -3", "class": "mourning", "clip-path": "url(#" + clipId + ")" }, g);
    }
    /* portrait: a round photo on the left pushes the text over */
    var tx = textX(n), maxName = nameWidth(n), maxDates = CARD_W - TEXT_PAD - tx;
    if (n.portrait) {
      var r = PHOTO_R, cx = 12 + r, cy = CARD_H / 2;
      var pc = el("clipPath", { id: "photo-" + node.uid }, defs);
      el("circle", { cx: cx, cy: cy, r: r }, pc);
      el("circle", { cx: cx, cy: cy, r: r + 1, "class": "photo-ring" }, g);
      var img = { x: cx - r, y: cy - r, width: 2 * r, height: 2 * r, preserveAspectRatio: "xMidYMid slice" }, c = n.crop;
      if (c && c.ratio) {  /* re-centred / zoomed portrait: same maths as the CSS object-position + scale */
        var d = 2 * r, w = d * Math.max(c.ratio, 1) * c.zoom, h = d * Math.max(1 / c.ratio, 1) * c.zoom;
        img = { x: cx - r + (d - w) * c.x / 100, y: cy - r + (d - h) * c.y / 100, width: w, height: h, preserveAspectRatio: "none" };
      }
      img.href = portraitUrl.replace("PID", n.id);
      img["clip-path"] = "url(#photo-" + node.uid + ")";
      el("image", img, g);
    }
    var a = el("a", { href: personUrl.replace("PID", n.id) }, g);
    el("title", {}, a).textContent = n.name;
    var short = n.short || n.name;
    var lines = fullNames ? wrapName(n.name, maxName)
      : [fitText(short, maxName, "name")];
    lines.forEach(function (line, i) {
      el("text", { x: tx, y: 23 + i * NAME_LINE_H, "class": "name" }, a).textContent = line;
    });
    var dates = el("text", { x: tx, y: CARD_H - 13, "class": "dates" }, g);
    var death = n.death || (n.deceased ? "†" : "");
    var span = (n.birth || "") + ((n.birth || death) ? " – " : "") + (death || (n.living && lifeStatus === "both" ? tr(n.sex === "F" ? "living (female)" : "living") : ""));
    dates.textContent = fitText(span, maxDates, "dates");
    if (n.relation && n.relation !== "birth") {
      var tag = el("text", { x: CARD_W - 26, y: 14, "class": "rel", "text-anchor": "end" }, g);
      tag.textContent = tr(n.relation);
    }
    /* edit affordance in the top-right corner */
    var edit = el("a", { href: withBack(editUrl.replace("PID", n.id), n.id), "class": "edit" }, g);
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
    /* fold badge where links meet the card, one per side: "+N" hidden relatives, or "−" to fold */
    SIDES.forEach(function (side) {
      if (!badgeState(node, side)) return;
      var b = {};
      b.g = el("g", { "class": "fold", tabindex: 0, role: "button" }, g);
      b.title = el("title", {}, b.g);
      var pad = coarse.matches ? 9 : 0;  /* a fingertip needs a bigger target than the badge */
      b.hit = el("rect", { x: -pad, y: -pad, height: 18 + 2 * pad, "class": "fold-hit" }, b.g);
      b.pad = pad;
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
      var st = badgeState(n, side), label = "+" + st.hidden;
      var open = st.open, w = open ? 18 : Math.max(22, 10 + 7 * label.length);
      b.text.textContent = open ? "−" : label;
      b.bg.setAttribute("width", w);
      b.hit.setAttribute("width", w + 2 * b.pad);
      b.text.setAttribute("x", w / 2);
      b.title.textContent = tr(open ? "fold" : "unfold");
      var x = vertical ? CARD_W / 2 - w / 2 : (side > 0 ? CARD_W + 4 : -4 - w);
      var y = vertical ? (side > 0 ? n.h + 4 : -22) : CARD_H / 2 - 9;
      b.g.setAttribute("transform", "translate(" + x + "," + y + ")");
    });
  }

  /* link from a card's outgoing edge (towards side) to the relative's facing edge */
  function linkPath(p, k, s) {
    var x1, y1, x2, y2;
    if (s === undefined) s = k.dir;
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
    if (n.path) {
      n.path.setAttribute("d", linkPath(n.parent, n));
      n.path.style.opacity = n.parent.g ? Math.min(n.op, n.parent.op) : 0;
    }
  }
  /* a card sits under one parent, but every parent on screen gets a link to each of their children */
  var extraLinks = {};
  function syncExtraLinks(visible) {
    var byId = {}, want = {};
    visible.forEach(function (n) { byId[n.d.id] = n; });
    graph.families.forEach(function (f) {
      f.partners.forEach(function (pid) {
        f.children.forEach(function (c) {
          var a = byId[pid], b = byId[c.id];
          if (!a || !b || b.parent === a || a.parent === b) return;
          var key = pid + ">" + c.id;
          want[key] = true;
          if (!extraLinks[key]) {
            var path = el("path", { "class": "link" + (c.relation !== "birth" ? " link-" + c.relation : "") }, linkLayer);
            if (c.relation !== "birth") path.setAttribute("stroke-dasharray", "6 4");
            extraLinks[key] = { path: path, a: a, b: b };
          }
        });
      });
    });
    return want;
  }
  function paintExtraLinks() {
    for (var key in extraLinks) {
      var l = extraLinks[key];
      if (!l.a.g || !l.b.g) { l.path.style.opacity = 0; continue; }
      l.path.setAttribute("d", linkPath(l.a, l.b, l.b.gen >= l.a.gen ? 1 : -1));
      l.path.style.opacity = Math.min(l.a.op, l.b.op);
    }
  }

  /* ---- node transitions: tween every card from where it is to its new slot ---- */
  var nodeAnim = null;
  function update(animate) {
    var visible = layout(), isVisible = {};
    visibleIds = {};
    visible.forEach(function (n) { isVisible[n.uid] = true; visibleIds[n.d.id] = true; });
    var wantLinks = syncExtraLinks(visible);
    function anchor(n) { var a = n.parent; while (a && !isVisible[a.uid]) a = a.parent; return a || anchorNode; }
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
          /* grow out of a neighbour that is already on screen */
          var p = n.parent && n.parent.g ? n.parent : n.kids.filter(function (k) { return k.g; })[0];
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
      paintExtraLinks();
      if (t < 1) { nodeAnim = requestAnimationFrame(frame); return; }
      nodeAnim = null;
      all.forEach(function (n) {
        if (n.g && !isVisible[n.uid]) {
          n.g.remove(); n.g = null; n.badges = {};
          if (n.path) { n.path.remove(); n.path = null; }
        }
      });
      for (var key in extraLinks) if (!wantLinks[key]) { extraLinks[key].path.remove(); delete extraLinks[key]; }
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
  function fit(animate, whole) {
    var box = stage.getBoundingClientRect();
    var ratio = box.width / Math.max(box.height, 1), min = minViewW();
    var w = Math.max(bounds.w, bounds.h * ratio, min), h = w / ratio; /* never zoom closer than ~4 cards wide (~2 on a phone) */
    var ms = animate ? CAMERA_MS : 0;
    if (!whole && phone.matches && w > 1.8 * min) {
      /* the whole tree would be unreadably small on a phone: frame the chosen card, pan for the rest */
      var n = selected && selected.to ? selected : anchorNode;
      h = min / ratio;
      moveTo({ x: n.to.x + CARD_W / 2 - min / 2, y: n.to.y + n.h / 2 - h / 2, w: min, h: h }, ms);
      return;
    }
    moveTo({ x: bounds.x + (bounds.w - w) / 2, y: bounds.y + (bounds.h - h) / 2, w: w, h: h }, ms);
  }
  function zoom(factor, fx, fy, ms) {
    var cur = goal || vb;
    fx = fx === undefined ? 0.5 : fx; fy = fy === undefined ? 0.5 : fy;
    var cx = cur.x + fx * cur.w, cy = cur.y + fy * cur.h;
    var nw = clampW(cur.w * factor), nh = nw * (cur.h / cur.w);
    moveTo({ x: cx - fx * nw, y: cy - fy * nh, w: nw, h: nh }, ms === undefined ? CAMERA_MS / 2 : ms);
  }
  function clampW(w) { return Math.min(Math.max(w, 200), Math.max(bounds.w, MIN_VIEW_W) * 6); }
  function pan(dx, dy) {
    var cur = goal || vb;
    moveTo({ x: cur.x + dx, y: cur.y + dy, w: cur.w, h: cur.h }, CAMERA_MS / 2);
  }
  svg.addEventListener("wheel", function (e) {
    e.preventDefault();
    var box = svg.getBoundingClientRect();
    zoom(e.deltaY > 0 ? 1.15 : 1 / 1.15, (e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height, reduceMotion ? 0 : 160);
  }, { passive: false });

  /* drag with the left or middle button or one finger; two fingers pinch-zoom around their midpoint.
     A pan or pinch is followed by a click (or none at all, on touch): swallow clicks for a moment */
  var drag = null, pinch = null, pointers = {}, noClickUntil = 0;
  function startDrag(x, y, moved) {
    drag = { x: x, y: y, vx: vb.x, vy: vb.y, moved: moved, lx: x, ly: y, lt: performance.now(), sx: 0, sy: 0 };
  }
  function startPinch() {
    var ids = Object.keys(pointers), a = pointers[ids[0]], b = pointers[ids[1]], box = svg.getBoundingClientRect();
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, vb: { x: vb.x, y: vb.y, w: vb.w, h: vb.h },
      mx: (a.x + b.x) / 2 - box.left, my: (a.y + b.y) / 2 - box.top };
    drag = null;
    svg.classList.add("panning");
  }
  svg.addEventListener("mousedown", function (e) { if (e.button === 1) e.preventDefault(); });
  svg.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 && e.button !== 1) return;
    if (e.button === 1) e.preventDefault();
    stopCamera();
    if (e.pointerType === "touch") {
      pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      if (Object.keys(pointers).length === 2) { startPinch(); return; }
      if (pinch) return;
    }
    /* no pointer capture: capturing re-targets the click to the <svg>, which breaks the <a> links */
    startDrag(e.clientX, e.clientY, false);
    if (e.button === 1) svg.classList.add("panning");
  });
  window.addEventListener("pointermove", function (e) {
    if (pointers[e.pointerId]) pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
    if (pinch) {
      var ids = Object.keys(pointers);
      if (ids.length < 2) return;
      var a = pointers[ids[0]], b = pointers[ids[1]], box = svg.getBoundingClientRect();
      var s0 = pinch.vb.w / box.width, nw = clampW(pinch.vb.w * pinch.d / (Math.hypot(a.x - b.x, a.y - b.y) || 1));
      var s1 = nw / box.width, mx = (a.x + b.x) / 2 - box.left, my = (a.y + b.y) / 2 - box.top;
      /* the spot that was under the fingers stays under them while they spread and move */
      vb = { x: pinch.vb.x + pinch.mx * s0 - mx * s1, y: pinch.vb.y + pinch.my * s0 - my * s1, w: nw, h: nw * pinch.vb.h / pinch.vb.w };
      apply();
      return;
    }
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
  function pointerUp(e) {
    delete pointers[e.pointerId];
    if (pinch) {
      noClickUntil = performance.now() + 400;
      var rest = Object.keys(pointers);
      if (rest.length < 2) pinch = null;
      /* one finger still down: keep panning with it, without a jump */
      if (rest.length === 1) startDrag(pointers[rest[0]].x, pointers[rest[0]].y, true);
      else svg.classList.remove("panning");
      return;
    }
    if (!drag) return;
    svg.classList.remove("panning");
    if (drag.moved) noClickUntil = performance.now() + 400;
    var vx = drag.sx, vy = drag.sy, idle = performance.now() - drag.lt;
    drag = null;
    if (e.type === "pointercancel" || reduceMotion || idle > 80 || Math.abs(vx) + Math.abs(vy) < 0.02) return;
    var last = performance.now();
    (function frame(now) {
      var dt = now - last; last = now;
      vb.x += vx * dt; vb.y += vy * dt; apply();
      var decay = Math.pow(0.995, dt);
      vx *= decay; vy *= decay;
      glide = Math.abs(vx) + Math.abs(vy) > 0.005 ? requestAnimationFrame(frame) : null;
    })(last);
  }
  window.addEventListener("pointerup", pointerUp);
  window.addEventListener("pointercancel", pointerUp);
  function swallowAfterDrag(e) {
    if (performance.now() < noClickUntil) { e.preventDefault(); e.stopPropagation(); noClickUntil = 0; }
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
    else if (e.key === "0") fit(true, true);
    else return;
    e.preventDefault();
  });
  stage.querySelectorAll("[data-zoom]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var z = btn.dataset.zoom;
      if (z === "in") zoom(1 / 1.25); else if (z === "out") zoom(1.25); else fit(true, true);
    });
  });
  var stageW = stage.clientWidth;
  window.addEventListener("resize", function () {
    sizeStage();
    if (stage.clientWidth !== stageW) { stageW = stage.clientWidth; syncOrientBtn(); syncNamesBtn(); fit(false); return; }
    /* only the height changed (a phone browser's toolbar slid in or out while scrolling): keep the zoom */
    var box = svg.getBoundingClientRect();
    stopCamera();
    vb.h = vb.w * box.height / Math.max(box.width, 1);
    apply();
  });

  var orientBtn = document.getElementById("tree-orient");
  /* on a phone the toolbar buttons keep just their symbol; the full label becomes the tooltip */
  function label(btn, icon, text) {
    btn.textContent = phone.matches ? icon : (icon ? icon + " " : "") + text;
    btn.title = text; btn.setAttribute("aria-label", text);
  }
  function syncOrientBtn() { if (orientBtn) label(orientBtn, vertical ? "⇄" : "⇅", tr(vertical ? "horizontal" : "vertical")); }
  if (orientBtn) orientBtn.addEventListener("click", function () {
    vertical = !vertical;
    try { localStorage.setItem(ORIENT_KEY, vertical ? "vertical" : "horizontal"); } catch (e) { /* storage unavailable */ }
    syncOrientBtn();
    /* the budget depends on the orientation, so refold around the current selection */
    if (selected) select(selected); else { unfoldRoot(); update(true); }
  });
  syncOrientBtn();

  var namesBtn = document.getElementById("tree-names");
  function syncNamesBtn() {
    if (!namesBtn) return;
    label(namesBtn, phone.matches ? "Aa" : "", tr(fullNames ? "short names" : "full names"));
    namesBtn.setAttribute("aria-pressed", fullNames ? "true" : "false");
  }
  if (namesBtn) namesBtn.addEventListener("click", function () {
    fullNames = !fullNames;
    try { localStorage.setItem(NAMES_KEY, fullNames ? "full" : "short"); } catch (e) { /* storage unavailable */ }
    syncNamesBtn();
    setCardHeight();
    /* redraw cards in place, then let them glide to the re-spaced layout */
    all.forEach(function (n) {
      if (!n.g) return;
      n.badges = {};
      var g = drawNode(n);
      n.g.replaceWith(g); n.g = g;
    });
    if (selected) select(selected); else update(true);
  });
  syncNamesBtn();

  /* ---- actions menu of a card: right-click, a long press (touch, pen) or the context-menu key on
     a focused card. Adding relatives opens a dialog that posts to /people/<id>/relate and comes back
     here with the card selected ---- */
  var menu = document.getElementById("tree-menu"), dialog = document.getElementById("relate-dialog");
  var menuNode = null, press = null, LONG_PRESS_MS = 500;
  function nodeOf(target) {
    var g = target && target.closest ? target.closest(".node") : null;
    return g ? all.filter(function (n) { return n.g === g; })[0] || null : null;
  }
  function menuItems() {
    return Array.prototype.filter.call(menu.querySelectorAll("[role=menuitem]"), function (i) { return !i.hidden; });
  }
  function closeMenu(refocus) {
    if (!menuNode) return;
    var n = menuNode;
    menuNode = null;
    menu.hidden = true;
    if (n.g) n.g.classList.remove("menu-open");
    if (refocus) (n.g && n.g.querySelector("a") || svg).focus();
  }
  function openMenu(n, x, y) {
    if (menuNode === n) return;  /* a long press that also fired the browser's contextmenu */
    closeMenu();
    menuNode = n;
    var id = n.d.id;
    document.getElementById("tree-menu-head").textContent = n.d.name;
    menu.querySelector("[data-act=open]").href = personUrl.replace("PID", id);
    menu.querySelector("[data-act=edit]").href = withBack(editUrl.replace("PID", id), id);
    var focusItem = menu.querySelector("[data-act=focus]");
    focusItem.href = treeUrl.replace("PID", id);
    focusItem.hidden = n === rootNode;
    menu.querySelector("[data-act=delete]").href = withBack(deleteUrl.replace("PID", id), "");
    if (n.g) n.g.classList.add("menu-open");
    menu.classList.toggle("sheet", phone.matches);
    menu.hidden = false;
    if (!phone.matches) {
      menu.style.left = Math.max(4, Math.min(x, window.innerWidth - menu.offsetWidth - 4)) + "px";
      menu.style.top = Math.max(4, Math.min(y, window.innerHeight - menu.offsetHeight - 4)) + "px";
    }
    menuItems()[0].focus({ preventScroll: true });
  }
  svg.addEventListener("contextmenu", function (e) {
    var n = nodeOf(e.target);
    if (!n) return;
    e.preventDefault();
    cancelPress();
    drag = null;
    svg.classList.remove("panning");
    noClickUntil = performance.now() + 600;
    var x = e.clientX, y = e.clientY;
    if (!x && !y) { var r = n.g.getBoundingClientRect(); x = r.left + 16; y = r.top + r.height / 2; }  /* keyboard */
    openMenu(n, x, y);
  });
  /* touch and pen: hold a card still for a moment (moving pans, a second finger pinches) */
  function cancelPress() { if (press) { clearTimeout(press.t); press = null; } }
  function startPress(e) {
    cancelPress();
    var n = nodeOf(e.target), x = e.clientX, y = e.clientY;
    if (!n) return;
    press = { x: x, y: y, t: setTimeout(function () {
      press = null;
      drag = null;
      svg.classList.remove("panning");
      noClickUntil = performance.now() + 800;  /* the release must not also unfold the card */
      openMenu(n, x, y);
      if (navigator.vibrate) navigator.vibrate(10);
    }, LONG_PRESS_MS) };
  }
  svg.addEventListener("pointerdown", function (e) {
    if (e.pointerType !== "mouse" && e.button === 0 && !pinch) startPress(e); else cancelPress();
  });
  window.addEventListener("pointermove", function (e) {
    if (press && (pinch || Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10)) cancelPress();
  });
  window.addEventListener("pointerup", cancelPress);
  window.addEventListener("pointercancel", cancelPress);
  document.addEventListener("pointerdown", function (e) { if (menuNode && !menu.contains(e.target)) closeMenu(); }, true);
  document.addEventListener("keydown", function (e) {
    if (!menuNode) return;
    var items = menuItems(), i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); closeMenu(true); }
    else if (e.key === "Tab") closeMenu();
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1) + items.length) % items.length].focus();
    }
    else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
  });
  ["resize", "scroll"].forEach(function (ev) { window.addEventListener(ev, function () { closeMenu(); }); });
  svg.addEventListener("wheel", function () { closeMenu(); });
  menu.addEventListener("click", function (e) {
    var item = e.target.closest("[data-act]"), n = menuNode;
    if (!item || !n) return;
    closeMenu();  /* links go on to navigate */
    if (item.tagName === "BUTTON") openRelate(n, item.dataset.act, item.textContent.replace(/…$/, ""));
  });

  var relateForm = dialog.querySelector("form"), relateError = document.getElementById("relate-error"), surnameHint = "";
  function unionName(id) { return tr("union with {name}").replace("{name}", people[id] ? people[id].name : "?"); }
  /* the unions a new relative can join: [value, label], the default first */
  function unionChoices(id, role) {
    var out = [];
    if (role === "child") {
      var lone = false;
      (asPartner[id] || []).forEach(function (f) {
        var other = f.partners.filter(function (p) { return p !== id; })[0];
        if (!other) lone = true;
        out.push([f.id, other ? unionName(other) : tr("unknown partner union")]);
      });
      if (!lone) out.push(["", tr("new union")]);  /* the server reuses a union without a partner */
    } else if (role === "partner") {
      out.push(["", tr("new union")]);
      (asPartner[id] || []).forEach(function (f) { if (f.partners.length < 2) out.push([f.id, tr("unknown partner union")]); });
    } else if (role === "parent") {
      (asChild[id] || []).forEach(function (l) {
        if (l.fam.partners.length < 2) out.push([l.fam.id, l.fam.partners.length ? unionName(l.fam.partners[0]) : tr("unknown partner union")]);
      });
      if (out.length) out.push(["new", tr("new union")]);
    }
    return out;
  }
  function defaultSex() {
    var f = relateForm.elements, role = f.role.value, id = relateForm.dataset.pid, other = "";
    if (role === "partner") other = people[id].sex;
    if (role === "parent") {
      var fam = graph.families.filter(function (x) { return x.id === f.family_id.value; })[0];
      other = fam && fam.partners[0] && people[fam.partners[0]] ? people[fam.partners[0]].sex : "";
    }
    var sex = { M: "F", F: "M" }[other];
    if (sex) f.new_sex.value = sex;
  }
  function openRelate(n, role, title) {
    var f = relateForm.elements, id = n.d.id;
    relateForm.reset();
    relateForm.action = relateForm.dataset.action.replace("PID", id);
    relateForm.dataset.pid = id;
    f.role.value = role;
    f.back.value = hereUrl(id);
    document.getElementById("relate-title").textContent = title + " — " + n.d.name;
    var choices = unionChoices(id, role), sel = f.family_id;
    sel.innerHTML = "";
    choices.forEach(function (c) {
      var o = document.createElement("option");
      o.value = c[0]; o.textContent = c[1];
      sel.appendChild(o);
    });
    sel.disabled = !choices.length;  /* a single choice is still sent, just not shown */
    sel.closest("label").hidden = choices.length < 2;
    Array.prototype.forEach.call(f.existing_id.options, function (o) { o.disabled = o.value === id; });
    surnameHint = role === "child" || role === "sibling" ? people[id].surname || "" : "";
    f.new_surname.value = surnameHint;
    f.new_living.checked = role === "child" || role === "sibling";
    relateForm.querySelector("label.relation").hidden = role === "partner";
    defaultSex();
    relateError.hidden = true;
    dialog.showModal();
    f.existing_id.focus();
  }
  relateForm.elements.family_id.addEventListener("change", function () { if (relateForm.elements.role.value === "parent") defaultSex(); });
  relateForm.addEventListener("submit", function (e) {
    var f = relateForm.elements, surname = f.new_surname.value.trim();
    if (f.existing_id.value || f.new_given.value.trim() || (surname && surname !== surnameHint)) return;
    e.preventDefault();
    relateError.textContent = tr("need person");
    relateError.hidden = false;
    f.new_given.focus();
  });
  dialog.querySelector("[data-close]").addEventListener("click", function () { dialog.close(); });
  dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });  /* the backdrop */

  setCardHeight();
  unfoldRoot();
  update(false);
  /* back from an edit started here: reselect that card, then drop the marker from the address */
  (function restoreSelection() {
    var m = /^#sel=(.+)$/.exec(location.hash);
    if (!m) return;
    var id = decodeURIComponent(m[1]), n = all.filter(function (x) { return x.d.id === id; })[0];
    try { history.replaceState(null, "", location.pathname + location.search); } catch (e) { /* unsupported */ }
    if (n) select(n, undefined, true);
  })();

  // Focus person and generations redraw on their own once a value is actually chosen.
  (function autoRedraw() {
    var form = document.getElementById("tree-controls");
    if (!form) return;
    var focusSel = form.elements.focus, depth = form.elements.depth;
    var submitted = false, stepping = false, pending = false, timer = null;
    var startFocus = focusSel.value, startDepth = depth.value;
    function go() {
      clearTimeout(timer);
      if (submitted || (focusSel.value === startFocus && depth.value === startDepth)) return;
      if (!depth.checkValidity()) { depth.reportValidity(); return; }
      submitted = true;
      form.submit();
    }
    // Arrow/letter keys on a closed <select> fire "change" per step: treat those as browsing and
    // redraw on Enter or when the field is left. A pick from the open list redraws at once.
    focusSel.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && pending) { e.preventDefault(); go(); }
      else if (e.key !== "Enter" && e.key !== "Tab" && e.key !== "Escape") stepping = true;
    });
    focusSel.addEventListener("keyup", function () { stepping = false; });
    focusSel.addEventListener("change", function () { if (stepping) pending = true; else go(); });
    focusSel.addEventListener("blur", function () { if (pending) go(); });
    depth.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(go, 600); });
    depth.addEventListener("blur", go);
    form.addEventListener("submit", function (e) { e.preventDefault(); go(); });
  })();
})();
