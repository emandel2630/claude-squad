// Vanilla-JS port of src/app/components/CopyButton.tsx
// Copy-to-clipboard button with the same copied-state feedback (checkmark for 2s).
(function () {
  "use strict";

  var COPY_SVG =
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>' +
    '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>' +
    "</svg>";

  var CHECK_SVG =
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<polyline points="20 6 9 17 4 12"></polyline>' +
    "</svg>";

  function wire(button) {
    button.innerHTML = COPY_SVG;
    var textToCopy = button.getAttribute("data-copy-text") || "";
    var resetTimer = null;

    button.addEventListener("click", function () {
      navigator.clipboard
        .writeText(textToCopy)
        .then(function () {
          button.innerHTML = CHECK_SVG;
          if (resetTimer) {
            clearTimeout(resetTimer);
          }
          resetTimer = setTimeout(function () {
            button.innerHTML = COPY_SVG;
            resetTimer = null;
          }, 2000);
        })
        .catch(function (err) {
          console.error("Failed to copy text: ", err);
        });
    });
  }

  function init() {
    var buttons = document.querySelectorAll(".copyButton");
    for (var i = 0; i < buttons.length; i++) {
      wire(buttons[i]);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
