/* The Christmas theme's moving parts: the tree button in the header, and the snow.

   Whether the theme is on is <html data-festive="on">. The server sets it as the default (CHRISTMAS_THEME: on, off,
   or auto = 1 December to 6 January). The tree button flips it for this browser and remembers the choice.

   The snow is one <canvas> with three depths: small slow flakes far away, big fast soft ones close by. They sway, a slow wind
   pushes them about, and a quick mouse movement stirs up a gust. It stops while the tab is hidden, and with "reduce motion"
   there is just a still sprinkle. The canvas never takes a click. The editor gets none of this. */
(function () {
  "use strict";

  var root = document.documentElement;
  if (document.body.classList.contains("editor-page")) return;

  var KEY = "sff-festive";
  var reduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  var toggle = document.getElementById("festive-toggle");

  function stored() {
    try {
      var value = window.localStorage.getItem(KEY);
      return value === "on" || value === "off" ? value : null;
    } catch (_) {
      return null;
    }
  }

  function remember(value) {
    try {
      window.localStorage.setItem(KEY, value);
    } catch (_) {
      /* private window: the choice lasts until the page is closed */
    }
  }

  function serverDefault() {
    var meta = document.querySelector('meta[name="festive-default"]');
    return meta && meta.getAttribute("content") === "on" ? "on" : "off";
  }

  // ------------------------------------------------------------------------------------------------ snow
  var canvas = null;
  var ctx = null;
  var sprite = null;
  var flakes = [];
  var raf = 0;
  var last = 0;
  var clock = 0;
  var gust = 0;
  var lastX = null;
  var width = 0;
  var height = 0;
  var ratio = 1;

  function makeSprite() {
    var size = 32;
    var c = document.createElement("canvas");
    c.width = c.height = size;
    var g = c.getContext("2d");
    var fill = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    fill.addColorStop(0, "rgba(255,255,255,1)");
    fill.addColorStop(0.35, "rgba(240,248,255,0.85)");
    fill.addColorStop(1, "rgba(235,245,255,0)");
    g.fillStyle = fill;
    g.fillRect(0, 0, size, size);
    return c;
  }

  function flake(anywhere) {
    var depth = Math.random(); /* 0 far, 1 near */
    return {
      x: Math.random() * width,
      y: anywhere ? Math.random() * height : -20 - Math.random() * 60,
      depth: depth,
      size: 4 + depth * depth * 16,
      fall: 16 + depth * 62,
      sway: 6 + Math.random() * 16,
      phase: Math.random() * Math.PI * 2,
      alpha: 0.28 + depth * 0.62,
    };
  }

  function fit() {
    ratio = Math.min(window.devicePixelRatio || 1, 1.5);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    var wanted = Math.max(36, Math.min(130, Math.round((width * height) / 15000)));
    while (flakes.length < wanted) flakes.push(flake(true));
    flakes.length = wanted;
    if (reduce.matches) frame(0, true);
  }

  function frame(now, still) {
    var dt = still ? 0 : Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    clock += dt;
    gust *= Math.pow(0.35, dt);
    var wind = Math.sin(clock * 0.17) * 14 + gust;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      f.y += f.fall * dt;
      f.x += (Math.sin(clock * 0.9 + f.phase) * f.sway + wind * (0.3 + f.depth)) * dt;
      if (f.y > height + 20 || f.x < -40 || f.x > width + 40) {
        if (f.y > height + 20) {
          flakes[i] = flake(false);
        } else {
          f.x = f.x < 0 ? width + 30 : -30;
        }
        continue;
      }
      ctx.globalAlpha = f.alpha;
      ctx.drawImage(sprite, f.x - f.size / 2, f.y - f.size / 2, f.size, f.size);
    }
    ctx.globalAlpha = 1;
  }

  function loop(now) {
    frame(now, false);
    raf = window.requestAnimationFrame(loop);
  }

  function run() {
    if (raf || reduce.matches || document.hidden) return;
    last = performance.now();
    raf = window.requestAnimationFrame(loop);
  }

  function halt() {
    if (raf) window.cancelAnimationFrame(raf);
    raf = 0;
  }

  function onMove(event) {
    if (lastX !== null) gust = Math.max(-70, Math.min(70, gust + (event.clientX - lastX) * 0.22));
    lastX = event.clientX;
  }

  var resizeTimer = 0;
  function onResize() {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(fit, 120);
  }

  function onVisible() {
    if (document.hidden) halt();
    else if (canvas) run();
  }

  function startSnow() {
    if (canvas) return;
    canvas = document.createElement("canvas");
    canvas.className = "festive-snow";
    canvas.setAttribute("aria-hidden", "true");
    document.body.appendChild(canvas);
    ctx = canvas.getContext("2d");
    if (!ctx) {
      canvas.remove();
      canvas = null;
      return;
    }
    sprite = makeSprite();
    fit();
    run();
    window.addEventListener("resize", onResize);
    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("visibilitychange", onVisible);
  }

  function stopSnow() {
    if (!canvas) return;
    halt();
    window.removeEventListener("resize", onResize);
    window.removeEventListener("pointermove", onMove);
    document.removeEventListener("visibilitychange", onVisible);
    canvas.remove();
    canvas = null;
    flakes = [];
  }

  // ------------------------------------------------------------------------------------------------ the switch
  function apply(on) {
    if (on) root.setAttribute("data-festive", "on");
    else root.removeAttribute("data-festive");
    if (toggle) {
      toggle.setAttribute("aria-pressed", on ? "true" : "false");
      toggle.title = on ? "Christmas theme: on" : "Christmas theme: off";
    }
    if (on) startSnow();
    else stopSnow();
  }

  if (reduce.addEventListener) {
    reduce.addEventListener("change", function () {
      if (!canvas) return;
      if (reduce.matches) {
        halt();
        frame(0, true);
      } else {
        run();
      }
    });
  }

  if (toggle) {
    toggle.hidden = false;
    toggle.addEventListener("click", function () {
      var next = toggle.getAttribute("aria-pressed") === "true" ? "off" : "on";
      remember(next);
      apply(next === "on");
    });
  }

  apply((stored() || serverDefault()) === "on");
})();
