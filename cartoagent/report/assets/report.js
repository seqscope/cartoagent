/* cartoagent report: vanilla JS, no build step, works from file:// and offline. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var DATA = {};
  try { DATA = JSON.parse(($("#report-data") || {}).textContent || "{}"); } catch (e) { DATA = {}; }
  var ITEMS = DATA.items || {};

  /* ---------------- theme: set by theme.js in the head of the page ---------------- */
  function initTheme() { document.addEventListener("themechange", renderAllSankeys); }

  /* ---------------- contents bar: the part of the page in view is marked ---------------- */
  function initContents() {
    var nav = $(".toc");
    if (!nav) { return; }
    var pairs = [];
    $$("a[href^='#']", nav).forEach(function (a) {
      if (a.getAttribute("aria-current") === "page") { return; }   /* the name of this page, not a part of it */
      var sec = document.getElementById(a.getAttribute("href").slice(1));
      if (sec) { pairs.push([a, sec]); }
    });
    if (!pairs.length) { return; }
    function mark() {
      var line = window.innerHeight * 0.3, cur = pairs[0][0];
      pairs.forEach(function (p) { if (p[1].getBoundingClientRect().top <= line) { cur = p[0]; } });
      if (window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
        cur = pairs[pairs.length - 1][0];
      }
      pairs.forEach(function (p) {
        var on = p[0] === cur;
        if (on && p[0].getAttribute("aria-current") !== "true" && nav.scrollWidth > nav.clientWidth) {
          nav.scrollLeft = p[0].offsetLeft - nav.offsetLeft - 16;
        }
        if (on) { p[0].setAttribute("aria-current", "true"); } else { p[0].removeAttribute("aria-current"); }
      });
    }
    window.addEventListener("scroll", mark, { passive: true });
    window.addEventListener("resize", mark);
    mark();
  }

  /* ---------------- folds: a place opened by its address shows what is folded in and around it ---------------- */
  function openFor(id) {
    var el = id ? document.getElementById(id) : null;
    if (!el) { return null; }
    for (var p = el; p; p = p.parentElement) { if (p.tagName === "DETAILS") { p.open = true; } }
    if (el.classList && el.classList.contains("claim")) {
      if (el.style.display === "none") { showAllClaims(); }   /* a claim the status filter hides is shown again */
      var more = $("details.claim-more", el);
      if (more) { more.open = true; }
    }
    return el;
  }
  function initFolds() {
    document.addEventListener("click", function (e) {
      var a = e.target.closest ? e.target.closest("a[href^='#']") : null;
      if (!a) { return; }
      var id = decodeURIComponent(a.getAttribute("href").slice(1));
      if (id && id.indexOf("row-") !== 0) { openFor(id); }
    });
    window.addEventListener("beforeprint", function () {
      $$("details.fold").forEach(function (d) { d.open = true; });
    });
  }

  /* ---------------- images: evidence thumbnails share the gallery's embedded data ---------------- */
  function srcOf(id) { var im = document.getElementById("img-" + id); return im ? im.getAttribute("src") : null; }
  function initThumbs() {
    $$("img[data-ref]").forEach(function (im) {
      var s = srcOf(im.getAttribute("data-ref"));
      if (s) { im.src = s; }
    });
  }

  /* ---------------- lightbox ---------------- */
  var lb = null, lbIds = [], lbPos = 0, lastFocus = null;
  function galleryImageIds() {
    return $$(".card[data-kind='image'], .card[data-kind='sankey'][data-has-png='1']").filter(function (c) {
      return c.style.display !== "none";
    }).map(function (c) { return c.getAttribute("data-item"); });
  }
  function openLightbox(id) {
    lb = lb || $("#lightbox");
    if (!lb || !srcOf(id)) { var el = document.getElementById("item-" + id); if (el) { el.scrollIntoView({ block: "center" }); } return; }
    lbIds = galleryImageIds();
    if (lbIds.indexOf(id) < 0) { lbIds.unshift(id); }
    lbPos = lbIds.indexOf(id);
    if (lb.hidden) { lastFocus = document.activeElement; }
    showLightbox();
    lb.hidden = false;
    document.body.style.overflow = "hidden";
    $("#lb-close").focus();
  }
  function showLightbox() {
    var id = lbIds[lbPos], it = ITEMS[id] || {};
    var main = $("#lb-main");
    main.classList.remove("zoom");
    $("#lb-img").src = srcOf(id);
    $("#lb-img").alt = it.title || id;
    $("#lb-title").textContent = (lbPos + 1) + "/" + lbIds.length + "  " + (it.title || id);
    $("#lb-cap").innerHTML = (it.caption_html || "") + (it.how ? "<pre>" + escapeHtml(it.how) + "</pre>" : "") +
      (it.note ? "<div>" + escapeHtml(it.note) + "</div>" : "");
    var o = $("#lb-orig");
    if (it.orig) { o.href = it.orig; o.hidden = false; } else { o.hidden = true; }
  }
  function closeOverlays() {
    var wasOpen = false;
    ["#lightbox", "#compare"].forEach(function (s) { var e = $(s); if (e) { wasOpen = wasOpen || !e.hidden; e.hidden = true; } });
    document.body.style.overflow = "";
    /* give focus back to the thumbnail / button that opened the overlay */
    if (wasOpen && lastFocus && lastFocus.focus && document.body.contains(lastFocus)) { lastFocus.focus(); }
    lastFocus = null;
  }
  function initLightbox() {
    lb = $("#lightbox");
    if (!lb) { return; }
    $("#lb-close").addEventListener("click", closeOverlays);
    $("#lb-prev").addEventListener("click", function () { lbPos = (lbPos - 1 + lbIds.length) % lbIds.length; showLightbox(); });
    $("#lb-next").addEventListener("click", function () { lbPos = (lbPos + 1) % lbIds.length; showLightbox(); });
    $("#lb-img").addEventListener("click", function () { $("#lb-main").classList.toggle("zoom"); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { closeOverlays(); return; }
      if (lb.hidden) { return; }
      if (e.key === "ArrowLeft") { $("#lb-prev").click(); }
      else if (e.key === "ArrowRight") { $("#lb-next").click(); }
      else if (e.key === "z") { $("#lb-main").classList.toggle("zoom"); }
    });
    document.addEventListener("click", function (e) {
      var t = e.target.closest("[data-open]");
      if (t) { e.preventDefault(); openLightbox(t.getAttribute("data-open")); }
    });
    document.addEventListener("keydown", function (e) {
      var t = (e.key === "Enter" || e.key === " ") && e.target.closest && e.target.closest("div[data-open]");
      if (t && lb.hidden) { e.preventDefault(); openLightbox(t.getAttribute("data-open")); }
    });
  }

  /* ---------------- compare ---------------- */
  function selectedCompare() { return $$("input.cmp:checked").map(function (c) { return c.getAttribute("data-item"); }); }
  function updateCmpBar() {
    var n = selectedCompare().length, bar = $("#cmpbar");
    if (!bar) { return; }
    bar.hidden = n === 0;
    $("#cmp-n").textContent = n + " selected";
    $("#cmp-open").disabled = n < 2;
  }
  function openCompare() {
    var ids = selectedCompare().filter(function (id) { return !!srcOf(id); });
    if (ids.length < 2) { return; }
    var grid = $("#cmp-grid");
    grid.innerHTML = "";
    var cols = ids.length <= 3 ? ids.length : (ids.length === 4 ? 2 : 3);
    grid.style.gridTemplateColumns = "repeat(" + cols + ", minmax(0, 1fr))";
    ids.forEach(function (id) {
      var cell = document.createElement("div"); cell.className = "cmp-cell";
      var h = document.createElement("div"); h.className = "h"; h.textContent = (ITEMS[id] || {}).title || id;
      var s = document.createElement("div"); s.className = "s";
      var im = document.createElement("img"); im.src = srcOf(id); im.alt = h.textContent;
      s.appendChild(im); cell.appendChild(h); cell.appendChild(s); grid.appendChild(cell);
    });
    var syncing = false;
    $$(".cmp-cell .s", grid).forEach(function (s) {
      s.addEventListener("scroll", function () {
        if (syncing || !$("#cmp-sync").checked) { return; }
        syncing = true;
        var fx = s.scrollLeft / Math.max(1, s.scrollWidth - s.clientWidth);
        var fy = s.scrollTop / Math.max(1, s.scrollHeight - s.clientHeight);
        $$(".cmp-cell .s", grid).forEach(function (o) {
          if (o !== s) {
            o.scrollLeft = fx * (o.scrollWidth - o.clientWidth);
            o.scrollTop = fy * (o.scrollHeight - o.clientHeight);
          }
        });
        window.requestAnimationFrame(function () { syncing = false; });
      });
    });
    setZoom($("#cmp-zoom").value);
    lastFocus = document.activeElement;
    $("#compare").hidden = false;
    $("#cmp-close").focus();
    document.body.style.overflow = "hidden";
  }
  function setZoom(v) { $("#cmp-grid").style.setProperty("--z", v); $("#cmp-zv").textContent = v + "%"; }
  function initCompare() {
    if (!$("#compare")) { return; }
    $$("input.cmp").forEach(function (c) { c.addEventListener("change", updateCmpBar); });
    $("#cmp-open").addEventListener("click", openCompare);
    $("#cmp-clear").addEventListener("click", function () { $$("input.cmp").forEach(function (c) { c.checked = false; }); updateCmpBar(); });
    $("#cmp-close").addEventListener("click", closeOverlays);
    $("#cmp-zoom").addEventListener("input", function (e) { setZoom(e.target.value); });
    updateCmpBar();
  }

  /* ---------------- filters (claims by status, gallery by group/search) ---------------- */
  function initChips(container, attr, targets, onChange) {
    var chips = $$(".chip", container);
    chips.forEach(function (ch) {
      ch.addEventListener("click", function () {
        var v = ch.getAttribute("data-v");
        chips.forEach(function (o) { o.setAttribute("aria-pressed", o === ch ? "true" : "false"); });
        container.setAttribute("data-active", v);
        if (onChange) { onChange(); }
      });
    });
  }
  function showAllClaims() {
    var all = $("#claim-filter .chip[data-v='all']");
    if (all) { all.click(); } else { $$(".claim").forEach(function (c) { c.style.display = ""; }); }
  }
  function initClaimFilter() {
    var box = $("#claim-filter");
    if (!box) { return; }
    initChips(box, "data-status", null, function () {
      var v = box.getAttribute("data-active") || "all";
      $$(".claim").forEach(function (c) { c.style.display = (v === "all" || c.getAttribute("data-status") === v) ? "" : "none"; });
    });
  }
  function initGalleryFilter() {
    var box = $("#gallery-filter");
    if (!box) { return; }
    var q = $("#gallery-q");
    function apply() {
      var g = box.getAttribute("data-active") || "all";
      var terms = (q && q.value || "").toLowerCase().split(/\s+/).filter(Boolean);
      $$(".gallery .card").forEach(function (c) {
        var okG = g === "all" || c.getAttribute("data-group") === g;
        var hay = (c.getAttribute("data-search") || "").toLowerCase();
        var okQ = terms.every(function (t) { return hay.indexOf(t) >= 0; });
        c.style.display = okG && okQ ? "" : "none";
      });
      $$(".gallery .group-title").forEach(function (h) {
        var grp = h.getAttribute("data-group");
        var any = $$(".gallery .card[data-group='" + cssEsc(grp) + "']").some(function (c) { return c.style.display !== "none"; });
        h.style.display = any ? "" : "none";
      });
    }
    initChips(box, "data-group", null, apply);
    if (q) { q.addEventListener("input", apply); }
  }
  function cssEsc(s) { return String(s).replace(/["'\\]/g, "\\$&"); }

  /* ---------------- tables: sort, filter, row highlight ---------------- */
  function cellVal(td) { var t = td.getAttribute("data-v"); return t === null ? td.textContent : t; }
  function initTables() {
    $$("table.data").forEach(function (tbl) {
      var ths = $$("thead th", tbl);
      ths.forEach(function (th, ci) {
        th.tabIndex = 0;   /* sortable from the keyboard too */
        th.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); th.click(); } });
        th.addEventListener("click", function () {
          var dir = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
          ths.forEach(function (o) { o.removeAttribute("aria-sort"); });
          th.setAttribute("aria-sort", dir);
          var body = tbl.tBodies[0], rows = Array.prototype.slice.call(body.rows);
          var numeric = rows.every(function (r) { var v = cellVal(r.cells[ci]).trim(); return v === "" || v === "NA" || !isNaN(Number(v)); });
          var sgn = dir === "ascending" ? 1 : -1;
          rows.sort(function (a, b) {
            var x = cellVal(a.cells[ci]).trim(), y = cellVal(b.cells[ci]).trim();
            if (numeric) {
              var nx = x === "" || x === "NA" ? NaN : Number(x), ny = y === "" || y === "NA" ? NaN : Number(y);
              if (isNaN(nx) && isNaN(ny)) { return 0; }
              if (isNaN(nx)) { return 1; }
              if (isNaN(ny)) { return -1; }
              return sgn * (nx - ny);
            }
            return sgn * x.localeCompare(y, undefined, { numeric: true });
          });
          rows.forEach(function (r) { body.appendChild(r); });
        });
      });
    });
    $$("input.tbl-q").forEach(function (q) {
      q.addEventListener("input", function () { filterTable(q); });
    });
  }
  function filterTable(q) {
    var tbl = document.getElementById(q.getAttribute("data-table"));
    var terms = q.value.toLowerCase().split(/\s+/).filter(Boolean), shown = 0, rows = tbl.tBodies[0].rows;
    for (var i = 0; i < rows.length; i++) {
      var txt = rows[i].textContent.toLowerCase();
      var ok = terms.every(function (t) { return txt.indexOf(t) >= 0; });
      rows[i].style.display = ok ? "" : "none";
      if (ok) { shown++; }
    }
    var c = document.getElementById(q.getAttribute("data-count"));
    if (c) { c.textContent = shown + " of " + rows.length + " rows shown"; }
  }
  function revealRow(id) {
    var tr = document.getElementById(id);
    if (!tr || tr.tagName !== "TR") { return false; }
    var d = tr.closest("details");
    if (d) { d.open = true; }
    var tbl = tr.closest("table");
    var q = $("input.tbl-q[data-table='" + tbl.id + "']");
    if (q && q.value) { q.value = ""; filterTable(q); }
    $$("tr.hl").forEach(function (r) { r.classList.remove("hl"); });
    tr.classList.add("hl");
    tr.scrollIntoView({ block: "center" });
    return true;
  }
  function revealHash() {
    var h = decodeURIComponent(location.hash.slice(1));
    if (!h) { return; }
    if (h.indexOf("row-") === 0) { revealRow(h); return; }
    openFor(h);
  }

  /* ---------------- copy buttons ---------------- */
  function initCopy() {
    $$("button.copy").forEach(function (b) {
      b.addEventListener("click", function () {
        var el = document.getElementById(b.getAttribute("data-target"));
        var txt = el ? el.textContent : "";
        function done() { var o = b.textContent; b.textContent = "Copied"; setTimeout(function () { b.textContent = o; }, 1200); }
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(txt).then(done, function () { fallbackCopy(el); done(); });
        } else { fallbackCopy(el); done(); }
      });
    });
  }
  function fallbackCopy(el) {
    try {
      var r = document.createRange(); r.selectNodeContents(el);
      var s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
      document.execCommand("copy"); s.removeAllRanges();
    } catch (e) { /* select manually */ }
  }

  /* ---------------- Sankey: plotly when loaded, else a built-in SVG renderer ---------------- */
  var plotlyOk = false;
  function hexToRgba(c, a) {
    if (!c) { return "rgba(128,128,128," + a + ")"; }
    if (c.indexOf("rgb") === 0) { return c.replace(/rgba?\(([^)]+)\)/, function (m, x) { var p = x.split(","); return "rgba(" + p.slice(0, 3).join(",") + "," + a + ")"; }); }
    var h = c.replace("#", "");
    if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
    var n = parseInt(h.slice(0, 6), 16);
    if (isNaN(n)) { return "rgba(128,128,128," + a + ")"; }
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }
  var PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"];
  function nodeColor(n, i) { return n.color || PALETTE[i % PALETTE.length]; }
  function fmt(v) { return v >= 100 ? Math.round(v).toLocaleString() : (Math.round(v * 100) / 100).toString(); }
  function specOf(box) {
    if (box._spec) { return box._spec; }
    var s = document.getElementById(box.getAttribute("data-spec"));
    try { box._spec = JSON.parse(s.textContent); } catch (e) { box._spec = null; }
    return box._spec;
  }
  function renderAllSankeys() {
    $$(".sankey[data-spec]").forEach(function (box) {
      var sp = specOf(box), plot = $(".sk-plot", box);
      if (!sp || !plot) { return; }
      var png = $("img.sk-png", box);
      if (box.getAttribute("data-view") === "png" && png) { png.style.display = ""; plot.style.display = "none"; return; }
      if (png) { png.style.display = "none"; }
      plot.style.display = "";
      if (plotlyOk && window.Plotly) {
        try { renderPlotly(plot, sp); box.setAttribute("data-engine", "plotly"); updateEngine(box); return; }
        catch (e) { if (window.console) { console.warn("ma report: plotly failed, using the SVG renderer:", e); } }
      }
      renderSvg(plot, sp);
      box.setAttribute("data-engine", "svg");
      updateEngine(box);
    });
  }
  function updateEngine(box) {
    var e = $(".sk-engine", box);
    if (e) { e.textContent = box.getAttribute("data-engine") === "plotly" ? "interactive (plotly.js)" : "built-in SVG (offline)"; }
  }
  function renderPlotly(el, sp) {
    el.innerHTML = "";
    var nodes = sp.nodes, total = {};
    sp.links.forEach(function (l) { total[l.source] = (total[l.source] || 0) + l.value; });
    var pos = nodePositions(sp);
    var data = [{
      type: "sankey", arrangement: "snap", valueformat: ",.0f", valuesuffix: sp.unit ? " " + sp.unit : "",
      /* x/y keep the spec's stage columns and node order (plotly would otherwise re-sort the nodes);
         nodes under 1% of their column get no text label (hover still names them) */
      node: { label: nodes.map(function (n, i) { return pos.share[i] < 0.01 ? "" : n.label; }), x: pos.x, y: pos.y,
        customdata: nodes.map(function (n) { return n.label; }), hovertemplate: "%{customdata}<br>%{value}<extra></extra>",
        color: nodes.map(nodeColor), pad: 12, thickness: 16, line: { width: 0 } },
      link: { source: sp.links.map(function (l) { return l.source; }), target: sp.links.map(function (l) { return l.target; }),
        value: sp.links.map(function (l) { return l.value; }),
        color: sp.links.map(function (l) { return l.color || hexToRgba(nodeColor(nodes[l.source], l.source), 0.38); }),
        customdata: sp.links.map(function (l) { return nodes[l.source].label + " \u2192 " + nodes[l.target].label + "<br>" +
          (100 * l.value / total[l.source]).toFixed(1) + "% of " + nodes[l.source].label; }),
        hovertemplate: "%{customdata}<br>%{value}<extra></extra>" }
    }];
    var fg = "#1b1a17";   /* a flow chart stands on a white plate in both themes */
    var nS = (sp.stages || []).length, ann = [];
    (sp.stages || []).forEach(function (s, i) {
      if (!s) { return; }   /* keep the stage index: an unnamed stage must not shift the others */
      ann.push({ x: nS > 1 ? i / (nS - 1) : 0.5, y: 1, yanchor: "bottom", yshift: 6, xref: "paper", yref: "paper", text: "<b>" + escapeHtml(s) + "</b>",
        showarrow: false, xanchor: nS === 1 ? "center" : (i === 0 ? "left" : (i === nS - 1 ? "right" : "center")), font: { color: fg } });
    });
    var h = Math.max(360, Math.min(900, 22 * maxStageCount(sp) + 120));
    Plotly.newPlot(el, data, { margin: { l: 8, r: 8, t: 36, b: 8 }, height: h, font: { color: fg, size: 12 },
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", annotations: ann },
      { displaylogo: false, responsive: true, modeBarButtonsToRemove: ["select2d", "lasso2d"] });
  }
  function nodePositions(sp) {
    /* plotly node centres in (0,1): column by stage, stacked in spec order, gaps of `gap` between nodes */
    var n = sp.nodes.length, v = new Array(n).fill(0), vin = new Array(n).fill(0), byStage = {};
    sp.links.forEach(function (l) { v[l.source] += l.value; vin[l.target] += l.value; });
    var nS = Math.max(1, (sp.stages || []).length), x = [], y = [], share = [];
    sp.nodes.forEach(function (nd, i) { v[i] = Math.max(v[i], vin[i]); (byStage[nd.stage] = byStage[nd.stage] || []).push(i); });
    var clamp = function (a) { return Math.min(0.999, Math.max(0.001, a)); };
    Object.keys(byStage).forEach(function (st) {
      var ids = byStage[st].filter(function (i) { return v[i] > 0; });
      var tot = ids.reduce(function (a, i) { return a + v[i]; }, 0) || 1, gap = ids.length > 1 ? 0.02 : 0;
      var scale = 1 - gap * (ids.length - 1), acc = 0;
      ids.forEach(function (i, k) {
        share[i] = v[i] / tot;
        y[i] = clamp(acc * scale + k * gap + share[i] * scale / 2);
        acc += share[i];
      });
      byStage[st].forEach(function (i) {
        x[i] = clamp(nS > 1 ? Number(st) / (nS - 1) : 0.5);
        if (y[i] === undefined) { y[i] = 0.999; share[i] = 0; }
      });
    });
    return { x: x, y: y, share: share };
  }
  function maxStageCount(sp) {
    var c = {}; sp.nodes.forEach(function (n) { c[n.stage] = (c[n.stage] || 0) + 1; });
    return Math.max.apply(null, Object.keys(c).map(function (k) { return c[k]; }));
  }
  function renderSvg(el, sp) {
    var NS = "http://www.w3.org/2000/svg";
    var W = Math.max(480, el.clientWidth || 900), nS = sp.stages.length || 1;
    var nodes = sp.nodes.map(function (n, i) { return { i: i, n: n, inV: 0, outV: 0, inOff: 0, outOff: 0 }; });
    sp.links.forEach(function (l) { nodes[l.source].outV += l.value; nodes[l.target].inV += l.value; });
    var byStage = [];
    nodes.forEach(function (d) { d.v = Math.max(d.inV, d.outV); (byStage[d.n.stage] = byStage[d.n.stage] || []).push(d); });
    var pad = 10, top = 28, maxN = 0;
    byStage.forEach(function (s) { if (s) { maxN = Math.max(maxN, s.length); } });
    var H = Math.max(320, Math.min(900, 22 * maxN + 120)), avail = H - top - 10;
    var k = Infinity;
    byStage.forEach(function (s) {
      if (!s) { return; }
      var tot = s.reduce(function (a, d) { return a + d.v; }, 0);
      if (tot > 0) { k = Math.min(k, (avail - pad * (s.length - 1)) / tot); }
    });
    if (!isFinite(k) || k <= 0) { k = 1; }
    var nodeW = 14;
    var x0 = 4, x1 = W - nodeW - 4;
    var colX = function (s) { return nS === 1 ? x0 : x0 + (x1 - x0) * s / (nS - 1); };
    byStage.forEach(function (s) {
      if (!s) { return; }
      var y = top;
      s.forEach(function (d) { d.x = colX(d.n.stage); d.y = y; d.h = Math.max(1, d.v * k); y += d.h + pad; });
    });
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H); svg.setAttribute("width", "100%");
    svg.setAttribute("role", "img"); svg.setAttribute("aria-label", sp.title || "Sankey diagram");
    var links = sp.links.map(function (l) { return { l: l, s: nodes[l.source], t: nodes[l.target] }; });
    links.slice().sort(function (a, b) { return a.t.y - b.t.y; }).forEach(function (o) { o.sy = o.s.y + o.s.outOff; o.s.outOff += o.l.value * k; });
    links.slice().sort(function (a, b) { return a.s.y - b.s.y; }).forEach(function (o) { o.ty = o.t.y + o.t.inOff; o.t.inOff += o.l.value * k; });
    var gL = document.createElementNS(NS, "g");
    links.forEach(function (o) {
      var w = Math.max(0.5, o.l.value * k), xa = o.s.x + nodeW, xb = o.t.x, ya = o.sy + w / 2, yb = o.ty + w / 2, xm = (xa + xb) / 2;
      var p = document.createElementNS(NS, "path");
      p.setAttribute("d", "M" + xa + "," + ya + " C" + xm + "," + ya + " " + xm + "," + yb + " " + xb + "," + yb);
      p.setAttribute("fill", "none"); p.setAttribute("stroke", o.l.color || nodeColor(o.s.n, o.s.i));
      p.setAttribute("stroke-opacity", o.l.color ? "0.8" : "0.38"); p.setAttribute("stroke-width", w);
      var t = document.createElementNS(NS, "title");
      t.textContent = o.s.n.label + " \u2192 " + o.t.n.label + ": " + fmt(o.l.value) + (sp.unit ? " " + sp.unit : "") +
        " (" + (100 * o.l.value / o.s.outV).toFixed(1) + "% of " + o.s.n.label + ")";
      p.appendChild(t);
      p.addEventListener("mouseenter", function () { p.setAttribute("stroke-opacity", "0.75"); });
      p.addEventListener("mouseleave", function () { p.setAttribute("stroke-opacity", o.l.color ? "0.8" : "0.38"); });
      gL.appendChild(p);
    });
    svg.appendChild(gL);
    nodes.forEach(function (d) {
      if (d.x === undefined) { return; }
      var r = document.createElementNS(NS, "rect");
      r.setAttribute("x", d.x); r.setAttribute("y", d.y); r.setAttribute("width", nodeW); r.setAttribute("height", d.h);
      r.setAttribute("fill", nodeColor(d.n, d.i));
      var t = document.createElementNS(NS, "title"); t.textContent = d.n.label + ": " + fmt(d.v) + (sp.unit ? " " + sp.unit : "");
      r.appendChild(t); svg.appendChild(r);
      if (d.h >= 7) {
        var last = d.n.stage === nS - 1 && nS > 1;
        var tx = document.createElementNS(NS, "text");
        tx.setAttribute("x", last ? d.x - 4 : d.x + nodeW + 4); tx.setAttribute("y", d.y + d.h / 2 + 4);
        tx.setAttribute("text-anchor", last ? "end" : "start");
        var lab = d.n.label.length > 40 ? d.n.label.slice(0, 39) + "\u2026" : d.n.label;
        tx.textContent = lab; svg.appendChild(tx);
      }
    });
    (sp.stages || []).forEach(function (s, i) {
      if (!s) { return; }
      var tx = document.createElementNS(NS, "text");
      tx.setAttribute("class", "stage"); tx.setAttribute("y", 16);
      tx.setAttribute("x", nS === 1 ? x0 : (i === 0 ? x0 : (i === nS - 1 ? x1 + nodeW : colX(i) + nodeW / 2)));
      tx.setAttribute("text-anchor", i === 0 ? "start" : (i === nS - 1 ? "end" : "middle"));
      tx.textContent = s; svg.appendChild(tx);
    });
    el.innerHTML = ""; el.appendChild(svg);
  }
  function initSankeyTools() {
    $$(".sk-toggle").forEach(function (b) {
      b.addEventListener("click", function () {
        var box = b.closest(".sankey");
        box.setAttribute("data-view", box.getAttribute("data-view") === "png" ? "chart" : "png");
        b.textContent = box.getAttribute("data-view") === "png" ? "Show chart" : "Show static image";
        renderAllSankeys();
      });
    });
    var t = null;
    window.addEventListener("resize", function () {
      clearTimeout(t);
      t = setTimeout(function () { if (!plotlyOk) { renderAllSankeys(); } }, 200);
    });
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; });
  }

  window.CAReport = {
    plotlyReady: function () { plotlyOk = !!window.Plotly; renderAllSankeys(); },
    plotlyFailed: function () { plotlyOk = false; }
  };

  function init() {
    initTheme(); initContents(); initFolds(); initThumbs(); initLightbox(); initCompare(); initClaimFilter(); initGalleryFilter();
    initTables(); initCopy(); initSankeyTools();
    if (window.Plotly) { plotlyOk = true; }
    renderAllSankeys();
    revealHash();
    window.addEventListener("hashchange", revealHash);
    document.addEventListener("click", function (e) {
      var a = e.target.closest("a[href^='#row-']");
      if (a) { e.preventDefault(); var id = a.getAttribute("href").slice(1); history.replaceState(null, "", "#" + id); revealRow(id); }
    });
  }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", init); } else { init(); }
})();
