/* The little astronaut on the FluxerHost page (an Easter egg).

   He belongs to astromahdi, who runs FluxerHost. He flies in when:
     - someone types the name  a s t r o m a h d i  anywhere on the page (not into a box),
     - someone taps the FluxerHost name in the big heading five times (the way in from a phone),
     - or by himself, once per browser session, for the person who is logged in as astromahdi.
   Escape, the X, or a few seconds make him leave again. With "reduce motion" turned on he just appears and disappears.

   Nothing is sent anywhere and nothing is stored but a flag in sessionStorage so the welcome isn't repeated on every page.
   Text goes into the page with textContent only. */
(function () {
  "use strict";

  var NAME = "astromahdi";
  var STAY_MS = 14000;
  var TAPS = 5;
  var TAP_WINDOW_MS = 2600;
  var WELCOMED = "sff.fluxerhost-welcomed";

  var anchor = document.getElementById("fh-egg");
  if (!anchor) return;

  var reduce = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  var egg = null;
  var timer = null;
  var typed = "";
  var taps = 0;
  var tapTimer = null;

  function h(tag, attrs, kids) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      var value = attrs[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else node.setAttribute(key, String(value));
    });
    (kids || []).forEach(function (kid) {
      if (kid) node.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid);
    });
    return node;
  }

  function words(owner) {
    if (owner) {
      return [
        h("strong", { text: "Welcome, " + NAME + "!" }),
        " Thank you for keeping the bots of Scratch For Fluxer running.",
      ];
    }
    return [
      h("strong", { text: "You found the astronaut!" }),
      " He belongs to " + NAME + ", who runs FluxerHost, the place where the bots of Scratch For Fluxer run.",
    ];
  }

  function leave() {
    clearTimeout(timer);
    if (!egg) return;
    var node = egg;
    egg = null;
    if (reduce) {
      node.remove();
      return;
    }
    node.classList.add("is-leaving");
    setTimeout(function () {
      node.remove();
    }, 650);
  }

  function show(owner) {
    if (egg) return;
    var close = h("button", { class: "fh-egg-close", type: "button", "aria-label": "Close" });
    close.addEventListener("click", leave);
    var card = h("div", { class: "fh-egg-card" }, [h("p", { class: "fh-egg-text" }, words(owner)), close]);
    var image = h("img", {
      class: "fh-egg-image",
      src: anchor.getAttribute("data-image") || "",
      alt: "",
      width: "152",
      height: "190",
      decoding: "async",
    });
    /* The box that speaks is on the page first and its words follow, so a screen reader reads them out. */
    egg = h("div", { class: "fh-egg" + (reduce ? " is-still" : ""), role: "status", "aria-live": "polite" }, [image]);
    document.body.appendChild(egg);
    var mine = egg;
    setTimeout(function () {
      if (egg === mine) mine.insertBefore(card, image);
    }, 60);
    clearTimeout(timer);
    timer = setTimeout(leave, STAY_MS);
  }

  function typing(target) {
    if (!target || !target.tagName) return false;
    var tag = target.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable === true;
  }

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      leave();
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
    if (!event.key || event.key.length !== 1) return;
    typed = (typed + event.key.toLowerCase()).slice(-NAME.length);
    if (typed === NAME) {
      typed = "";
      show(false);
    }
  });

  Array.prototype.forEach.call(document.querySelectorAll("[data-egg-tap]"), function (node) {
    node.addEventListener("click", function () {
      taps += 1;
      clearTimeout(tapTimer);
      tapTimer = setTimeout(function () {
        taps = 0;
      }, TAP_WINDOW_MS);
      if (taps >= TAPS) {
        taps = 0;
        show(false);
      }
    });
  });

  if (anchor.getAttribute("data-greet") === "owner") {
    var seen = false;
    try {
      seen = window.sessionStorage.getItem(WELCOMED) === "1";
      if (!seen) window.sessionStorage.setItem(WELCOMED, "1");
    } catch (_) {
      /* storage is off: he is welcomed on every page, which is fine */
    }
    if (!seen) setTimeout(function () { show(true); }, 900);
  }
})();
