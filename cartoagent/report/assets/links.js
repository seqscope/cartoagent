/* cartoagent report, the Report route only (`report export`): the "copy" controls beside a notebook path or a
   command. A `report build` page never has this file. Works from a page opened by double-click and offline.
   The control tries the browser's own way, then the older way, and says so when neither works; the line is
   then selected and copied by hand (one click on a printed line selects all of it, with or without scripts).
   One listener on the page serves every control, also those the enlarged view of a figure adds later. */
(function () {
  "use strict";
  document.documentElement.classList.add("can-copy");
  function say(btn, words) {
    var s = btn.nextElementSibling;
    if (s && s.className === "copysaid") { s.textContent = words; }
  }
  function oldWay(text) {
    var box = null, ok = false;
    try {
      box = document.createElement("textarea");
      box.value = text;
      box.setAttribute("readonly", "");
      box.style.position = "fixed"; box.style.top = "0"; box.style.left = "0"; box.style.opacity = "0";
      document.body.appendChild(box);
      box.select();
      ok = document.execCommand("copy");
    } catch (e) { ok = false; }
    if (box && box.parentNode) { box.parentNode.removeChild(box); }
    return ok;
  }
  document.addEventListener("click", function (ev) {
    var btn = ev.target && ev.target.closest ? ev.target.closest("button.copybtn") : null;
    if (!btn) { return; }
    var line = btn.parentNode.querySelector(".copyline");
    var text = btn.getAttribute("data-copy") || (line ? line.textContent : "");
    function second() { say(btn, oldWay(text) ? "copied" : "select the line and copy it by hand"); }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { say(btn, "copied"); }, second);
    } else { second(); }
  });
})();
