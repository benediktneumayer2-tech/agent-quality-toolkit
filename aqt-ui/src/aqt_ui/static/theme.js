// The colouring of the page, set before it is drawn: the stored choice on <html data-theme>, where Auto (the
// default) follows the system's light or dark setting (Studio grey / Night shift). Linux draws text a little
// larger (os-linux), as the Instrument design does. app.js changes the choice through window.aqtTheme.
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
})();
