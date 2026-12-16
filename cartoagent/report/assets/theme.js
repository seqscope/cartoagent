/* cartoagent pages: the theme. It stands in the head of the Report, the Front page and the Prompt page, so the
   page is drawn once, in the right colours. The page follows the system setting until the reader chooses:
   ?theme=dark|light in the address, then the saved choice (localStorage "report-theme", shared by the pages),
   else nothing is set and the style follows the system. The button #theme-btn names the theme a click switches
   to. Without scripts the page still follows the system and the button stays hidden. */
(function () {
  "use strict";
  var KEY = "report-theme", root = document.documentElement, t = null;
  function ok(v) { return v === "dark" || v === "light"; }
  try { t = new URLSearchParams(location.search).get("theme"); } catch (e) { t = null; }
  if (!ok(t)) { try { t = localStorage.getItem(KEY); } catch (e) { t = null; } }
  if (ok(t)) { root.setAttribute("data-theme", t); }
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function now() { return root.getAttribute("data-theme") || (mq && mq.matches ? "dark" : "light"); }
  function start() {
    var b = document.getElementById("theme-btn");
    if (!b) { return; }
    var w = b.querySelector(".w") || b;
    function show() { w.textContent = now() === "dark" ? "Light" : "Dark"; }
    b.hidden = false;
    show();
    b.addEventListener("click", function () {
      var next = now() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem(KEY, next); } catch (e) { /* storage blocked: the choice lasts for this page */ }
      show();
      try { document.dispatchEvent(new Event("themechange")); } catch (e) { /* old browser */ }
    });
    if (mq && mq.addEventListener) { mq.addEventListener("change", show); }
  }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", start); } else { start(); }
})();
