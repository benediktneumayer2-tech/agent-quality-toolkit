// The colouring of the page, set before it is drawn: the stored choice on <html data-theme>, where Auto (the
// default) follows the system's light or dark setting (Studio grey / Night shift). Linux draws text a little
// larger (os-linux), as the Instrument design does. app.js changes the choice through window.aqtTheme. The text size
// (100, 150 or 200 %, Settings › Appearance) is kept the same way on <html data-text>; window.aqtText changes it.
(function () {
  const THEMES = ["studio-grey", "night-shift", "lagoon", "cold-steel"];
  const root = document.documentElement;
  const dark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  let choice = "auto";
  try { const kept = localStorage.getItem("aqt-ui-theme"); if (THEMES.includes(kept)) choice = kept; } catch (e) { /* storage blocked: Auto */ }
  function apply() { root.dataset.theme = choice === "auto" ? (dark && dark.matches ? "night-shift" : "studio-grey") : choice; }
  function set(next) {
    choice = THEMES.includes(next) ? next : "auto";
    try { localStorage.setItem("aqt-ui-theme", choice); } catch (e) { /* not remembered; works for this page */ }
    apply();
  }
  if (dark && dark.addEventListener) dark.addEventListener("change", () => { if (choice === "auto") apply(); });
  if (/Linux/.test(navigator.userAgent) && !/Android/.test(navigator.userAgent)) root.classList.add("os-linux");
  apply();
  window.aqtTheme = { get: () => choice, set };
  const SIZES = ["100", "150", "200"];
  let size = "100";
  try { const kept = localStorage.getItem("aqt-ui-text"); if (SIZES.includes(kept)) size = kept; } catch (e) { /* storage blocked: 100 % */ }
  function applySize() { if (size === "100") delete root.dataset.text; else root.dataset.text = size; }
  applySize();
  window.aqtText = { get: () => size, set: (next) => {
    size = SIZES.includes(String(next)) ? String(next) : "100";
    try { localStorage.setItem("aqt-ui-text", size); } catch (e) { /* not remembered; works for this page */ }
    applySize();
  } };
})();
