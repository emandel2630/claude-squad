// Vanilla-JS port of src/app/components/ThemeToggle.tsx
// Light/dark theme toggle with persisted preference and the same default-theme logic.
(function () {
  "use strict";

  var MOON_SVG =
    '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>' +
    "</svg>";

  var SUN_SVG =
    '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<circle cx="12" cy="12" r="5"></circle>' +
    '<line x1="12" y1="1" x2="12" y2="3"></line>' +
    '<line x1="12" y1="21" x2="12" y2="23"></line>' +
    '<line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line>' +
    '<line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line>' +
    '<line x1="1" y1="12" x2="3" y2="12"></line>' +
    '<line x1="21" y1="12" x2="23" y2="12"></line>' +
    '<line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line>' +
    '<line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line>' +
    "</svg>";

  function render(button, theme) {
    // Moon SVG when light, Sun SVG when dark (matches the React component).
    button.innerHTML = theme === "light" ? MOON_SVG : SUN_SVG;
    var label = "Switch to " + (theme === "light" ? "dark" : "light") + " mode";
    button.setAttribute("aria-label", label);
    button.setAttribute("title", label);
  }

  function init() {
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }

    // Mirror the React useEffect on-mount logic.
    var theme = "light";
    var savedTheme = null;
    try {
      savedTheme = localStorage.getItem("theme");
    } catch (e) {
      savedTheme = null;
    }
    if (savedTheme === "light" || savedTheme === "dark") {
      theme = savedTheme;
      document.documentElement.setAttribute("data-theme", savedTheme);
    } else {
      // Default to light if no valid theme is saved.
      document.documentElement.setAttribute("data-theme", "light");
    }
    render(button, theme);

    button.addEventListener("click", function () {
      var newTheme = theme === "light" ? "dark" : "light";
      theme = newTheme;
      try {
        localStorage.setItem("theme", newTheme);
      } catch (e) {
        // localStorage unavailable: still functions with in-memory state.
      }
      document.documentElement.setAttribute("data-theme", newTheme);
      render(button, newTheme);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
