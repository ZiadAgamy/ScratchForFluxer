/* The changelog's dates: the four newest are always there, and "All dates" opens the rest.

   The full list is already in the page (every date is a jump link), so this only shows and hides it:
     - the button opens it and closes it again, and says which it is doing (aria-expanded),
     - Escape closes it and puts the focus back on the button,
     - a click anywhere outside the dates closes it,
     - picking a date closes it and the browser jumps to that day, as before.

   Nothing is sent anywhere and nothing is stored. */
(function () {
  "use strict";

  var nav = document.querySelector(".changelog-jump");
  if (!nav) return;

  var button = nav.querySelector("[data-dates-toggle]");
  var panel = nav.querySelector("#changelog-all-dates");
  if (!button || !panel) return;

  function isOpen() {
    return !panel.hidden;
  }

  function setOpen(open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
  }

  button.addEventListener("click", function () {
    setOpen(!isOpen());
  });

  nav.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) return;
    if (panel.contains(target) && target.closest("a[href^='#']")) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || !isOpen()) return;
    setOpen(false);
    button.focus();
  });

  document.addEventListener("click", function (event) {
    if (!isOpen() || nav.contains(event.target)) return;
    setOpen(false);
  });
})();
