/* cartoagent report, the Report route only (`report export`): a click on a number in the text frames the table
   cell it is read from. The script of the page (report.js) opens the table, highlights the row and scrolls to
   it; this adds the cell. The cell is found by its id with getElementById. A `report build` page never has
   this file. Without scripts the cited cells are still underlined. */
(function () {
  "use strict";
  function clear() {
    var old = document.querySelectorAll("td.hlc");
    for (var i = 0; i < old.length; i++) { old[i].classList.remove("hlc"); }
  }
  document.addEventListener("click", function (ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest("a[href^='#row-']") : null;
    if (!a) { return; }
    clear();
    var id = a.getAttribute("data-cell");
    var cell = id ? document.getElementById(id) : null;
    if (cell) { cell.classList.add("hlc"); }
  });
  window.addEventListener("hashchange", clear);

  /* A row reached from a number: the table keeps its column names at the top of its own box, so the box is
     put right under the bar and the line that says what made the table, and the row in the middle of the box.
     The reader then sees the row, the framed cell and the name of its column at once. */
  function rowOf(hash) {
    var id = decodeURIComponent(String(hash || "").replace(/^#/, ""));
    var tr = id.indexOf("row-") === 0 ? document.getElementById(id) : null;
    return tr && tr.tagName === "TR" ? tr : null;
  }
  function place(tr) {
    var box = tr && tr.closest ? tr.closest(".tbl-wrap") : null;
    if (!box) { return; }
    var body = box.closest(".tbl-body");
    var strip = body ? body.querySelector(".tbl-from") : null;
    var topbar = document.querySelector(".topbar");
    var head = box.querySelector("thead");
    var free = box.clientHeight - (head ? head.offsetHeight : 0);
    box.scrollTop += tr.getBoundingClientRect().top - box.getBoundingClientRect().top
      - (head ? head.offsetHeight : 0) - Math.max(0, (free - tr.offsetHeight) / 2);
    var under = (topbar ? topbar.offsetHeight : 0) + (strip ? strip.offsetHeight : 0) + 6;
    var rowTop = tr.getBoundingClientRect().top, boxTop = box.getBoundingClientRect().top;
    /* the box under the strip; on a screen too low to show the row then, the row itself in view */
    var by = boxTop - under;
    if (rowTop - by + tr.offsetHeight > window.innerHeight) { by = rowTop + tr.offsetHeight + 12 - window.innerHeight; }
    window.scrollBy(0, by);
  }
  function later(hash) {
    /* only while the page is still at that row: the reader may have gone elsewhere in the meantime */
    setTimeout(function () {
      var tr = location.hash === hash ? rowOf(hash) : null;
      if (tr) { place(tr); }
    }, 0);
  }
  document.addEventListener("click", function (ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest("a[href^='#row-']") : null;
    if (a) { later(a.getAttribute("href")); }
  });
  window.addEventListener("hashchange", function () { later(location.hash); });
  window.addEventListener("load", function () { later(location.hash); });

  /* The height of the bar at the top, as it is on this screen (the bar wraps when the window is narrow), kept
     in --bar-now for the style: places opened by their address stop below the bar, and the line that says what
     made a table stays right under it. */
  var bar = document.querySelector(".topbar");
  function measure() {
    if (bar) { document.documentElement.style.setProperty("--bar-now", bar.offsetHeight + "px"); }
  }
  measure();
  window.addEventListener("resize", measure);
  window.addEventListener("load", measure);
  if (bar && window.ResizeObserver) { new ResizeObserver(measure).observe(bar); }
})();
