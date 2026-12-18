/* The block editor starts here: loads the blocks and the bot's saved work, puts the pieces together (blocks, Python,
   files, problems, console, saving), and runs the toolbar and the panel layout. */
(function () {
  "use strict";

  var E = window.sffEditor;
  var sff = window.sff;
  var root = document.getElementById("editor");
  if (!root) return;

  var botId = root.dataset.botId;
  var canEdit = root.dataset.canEdit !== "no"; /* the server decides what each person may do; this only hides what would be refused */
  var canRun = root.dataset.canRun !== "no";
  var canSee = root.dataset.canConsole !== "no";
  var canFiles = root.dataset.canFiles !== "no";
  var workspaceUrl = "/api/bots/" + encodeURIComponent(botId) + "/workspace";
  var saver = null;
  var latest = null;
  var started = false;

  var refs = {
    status: document.getElementById("ed-status"),
    statusText: document.getElementById("ed-status-text"),
    loading: document.getElementById("ed-loading"),
    failed: document.getElementById("ed-failed"),
    failedText: document.getElementById("ed-failed-text"),
    tools: document.getElementById("ed-tools"),
    tip: document.getElementById("ed-tip"),
  };

  // ------------------------------------------------------------------------------------------------ the save status
  var STATUS = {
    loading: ["ph-spinner-gap ed-spin", "Loading"],
    saved: ["ph-cloud-check", "Saved"],
    dirty: ["ph-cloud-arrow-up", "Unsaved changes"],
    saving: ["ph-spinner-gap ed-spin", "Saving…"],
    offline: ["ph-cloud-slash", "Can't reach the server. Trying again…"],
    limited: ["ph-hourglass", "Saving slowly. Trying again…"],
    error: ["ph-warning-circle", "Not saved"],
    conflict: ["ph-warning", "Changed somewhere else"],
  };

  function setStatus(name, detail) {
    var spec = STATUS[name] || STATUS.saved;
    var icon = refs.status.querySelector("i");
    refs.status.dataset.state = name;
    icon.className = "ph-fill " + spec[0];
    refs.statusText.textContent = name === "error" && detail ? "Not saved" : spec[1];
    refs.status.title = detail || "";
    var action = name === "conflict" || name === "error";
    refs.status.classList.toggle("is-action", action);
    if (action) {
      refs.status.setAttribute("role", "button");
      refs.status.setAttribute("tabindex", "0");
      if (name === "error" && detail) refs.status.title = detail + " Click to try again.";
    } else {
      refs.status.removeAttribute("tabindex");
      refs.status.setAttribute("role", "status");
    }
  }

  // ------------------------------------------------------------------------------------------------ what the server compiled
  function resolveOwner(blockId) {
    var workspace = E.blocks.workspace();
    var block = workspace && workspace.getBlockById(blockId);
    while (block) {
      if (latest && latest.lines && latest.lines[block.id]) return block.id;
      block = block.getParent();
    }
    return null;
  }

  function updateDownloads(compile) {
    var ok = compile.ok;
    ["get-py", "get-zip"].forEach(function (id) {
      var link = document.getElementById(id);
      link.setAttribute("aria-disabled", ok ? "false" : "true");
      link.classList.toggle("is-disabled", !ok);
    });
    document.getElementById("get-note").hidden = ok;
  }

  function applyCompile(compile) {
    latest = compile;
    E.code.render(compile);
    E.problems.render(compile);
    E.blocks.showProblems(compile.diagnostics);
    updateDownloads(compile);
    if (E.runner) E.runner.refresh();
  }

  // ------------------------------------------------------------------------------------------------ tabs and views
  var TABS = ["code", "files", "problems"];

  function selectTab(name) {
    if (TABS.indexOf(name) === -1) return;
    TABS.forEach(function (tab) {
      var button = document.getElementById("tab-" + tab);
      var pane = document.getElementById("pane-" + tab);
      var on = tab === name;
      button.setAttribute("aria-selected", on ? "true" : "false");
      button.tabIndex = on ? 0 : -1;
      pane.hidden = !on;
    });
    E.store.set("tab", name);
    if (root.dataset.view !== "blocks" && root.dataset.view !== "console") showView(name);
    E.bus.emit("tab:shown", name);
  }

  /* On a phone the editor shows one thing at a time: blocks, Python, files, problems or the console. */
  function showView(view) {
    root.dataset.view = view;
    document.querySelectorAll("#ed-dock button").forEach(function (button) {
      button.setAttribute("aria-pressed", button.dataset.view === view ? "true" : "false");
    });
    if (view === "blocks") requestAnimationFrame(E.blocks.resize);
  }

  function isPhone() {
    return window.matchMedia("(max-width: 56rem)").matches;
  }

  function goTo(view) {
    if (TABS.indexOf(view) !== -1) {
      selectTab(view);
      if (isPhone()) showView(view);
    } else if (isPhone()) {
      showView(view);
    }
  }

  function wireTabs() {
    var buttons = TABS.map(function (tab) {
      return document.getElementById("tab-" + tab);
    });
    buttons.forEach(function (button, index) {
      button.addEventListener("click", function () {
        selectTab(TABS[index]);
      });
      button.addEventListener("keydown", function (event) {
        var next = null;
        if (event.key === "ArrowRight") next = (index + 1) % TABS.length;
        else if (event.key === "ArrowLeft") next = (index + TABS.length - 1) % TABS.length;
        else if (event.key === "Home") next = 0;
        else if (event.key === "End") next = TABS.length - 1;
        if (next === null) return;
        event.preventDefault();
        selectTab(TABS[next]);
        buttons[next].focus();
      });
    });
    document.querySelectorAll("#ed-dock button").forEach(function (button) {
      button.addEventListener("click", function () {
        goTo(button.dataset.view);
        if (button.dataset.view === "blocks") showView("blocks");
      });
    });
    E.bus.on("tab", function (name) {
      goTo(name);
    });
    var saved = E.store.get("tab", "code");
    selectTab(TABS.indexOf(saved) === -1 ? "code" : saved);
    showView("blocks");
  }

  // ------------------------------------------------------------------------------------------------ the draggable dividers
  function wireSplitter(handle, options) {
    var shell = root;
    var stored = E.store.get(options.key, null);
    if (typeof stored === "number") shell.style.setProperty(options.property, stored + "px");

    function limit(value) {
      var max = options.max();
      return Math.round(Math.max(options.min, Math.min(max, value)));
    }

    function set(value, remember) {
      var next = limit(value);
      shell.style.setProperty(options.property, next + "px");
      if (remember) E.store.set(options.key, next);
      E.blocks.resize();
      return next;
    }

    handle.addEventListener("pointerdown", function (event) {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      handle.classList.add("is-dragging");
      document.body.classList.add("is-resizing");
    });
    handle.addEventListener("pointermove", function (event) {
      if (!handle.hasPointerCapture(event.pointerId)) return;
      var rect = shell.getBoundingClientRect();
      set(options.fromPointer(event, rect), false);
    });
    function stop(event) {
      if (!handle.hasPointerCapture(event.pointerId)) return;
      handle.releasePointerCapture(event.pointerId);
      handle.classList.remove("is-dragging");
      document.body.classList.remove("is-resizing");
      var size = options.current();
      E.store.set(options.key, size);
    }
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
    handle.addEventListener("keydown", function (event) {
      var step = event.shiftKey ? 80 : 24;
      var delta = 0;
      if (event.key === options.grow) delta = step;
      else if (event.key === options.shrink) delta = -step;
      else return;
      event.preventDefault();
      set(options.current() + delta, true);
    });
    handle.addEventListener("dblclick", function () {
      shell.style.removeProperty(options.property);
      E.store.set(options.key, null);
      E.blocks.resize();
    });
  }

  function wireSplitters() {
    var side = document.querySelector(".ed-side");
    var details = document.querySelector(".ed-details");
    wireSplitter(document.getElementById("split-side"), {
      key: "side-w",
      property: "--side-w",
      min: 300,
      max: function () { return Math.min(760, window.innerWidth - 420); },
      fromPointer: function (event, rect) { return rect.right - event.clientX; },
      current: function () { return side.getBoundingClientRect().width; },
      grow: "ArrowLeft",
      shrink: "ArrowRight",
    });
    wireSplitter(document.getElementById("split-console"), {
      key: "console-h",
      property: "--console-h",
      min: 120,
      max: function () { return Math.max(160, side.getBoundingClientRect().height - 180); },
      fromPointer: function (event) { return side.getBoundingClientRect().bottom - event.clientY; },
      current: function () { return document.getElementById("view-console").getBoundingClientRect().height; },
      grow: "ArrowUp",
      shrink: "ArrowDown",
    });
    void details;
  }

  // ------------------------------------------------------------------------------------------------ toolbar buttons
  function updateUndo() {
    document.getElementById("tool-undo").disabled = !E.blocks.canUndo();
    document.getElementById("tool-redo").disabled = !E.blocks.canRedo();
  }

  function wireTools() {
    var on = function (id, fn) {
      document.getElementById(id).addEventListener("click", fn);
    };
    on("tool-undo", function () { E.blocks.undo(false); updateUndo(); });
    on("tool-redo", function () { E.blocks.undo(true); updateUndo(); });
    on("tool-tidy", function () { E.blocks.tidy(); });
    on("tool-zoom-in", function () { E.blocks.zoom(1); });
    on("tool-zoom-out", function () { E.blocks.zoom(-1); });
    on("tool-zoom-fit", function () { E.blocks.fit(); });
    E.bus.on("undo-state", updateUndo);

    document.getElementById("ed-tip-close").addEventListener("click", function () {
      refs.tip.hidden = true;
      E.store.set("tip-closed", true);
    });
    if (!E.store.get("tip-closed", false)) refs.tip.hidden = false;

    ["get-py", "get-zip"].forEach(function (id) {
      document.getElementById(id).addEventListener("click", function (event) {
        if (latest && !latest.ok) {
          event.preventDefault();
          sff.toast("Fix the problems listed in the editor first, then download your code.", "warn", 5000);
          return;
        }
        document.getElementById("ed-get").removeAttribute("open");
        /* make sure the file has everything the person just did */
        if (saver && saver.isDirty()) {
          event.preventDefault();
          var link = event.currentTarget;
          saver.flush().then(function (ok) {
            if (ok) link.click();
          });
          return;
        }
        /* the download is going ahead: whoever wants to know (the FluxerHost pop-up, when the site shows it) can hear it */
        E.bus.emit("download:started", id === "get-zip" ? "zip" : "py");
      });
    });

    document.addEventListener("keydown", function (event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        if (!saver) return;
        saver.flush().then(function (ok) {
          if (ok) sff.toast("Saved", "ok", 1400);
        });
      }
    });

    refs.status.addEventListener("click", function () {
      if (refs.status.classList.contains("is-action") && saver) saver.retry();
    });
    refs.status.addEventListener("keydown", function (event) {
      if ((event.key === "Enter" || event.key === " ") && refs.status.classList.contains("is-action") && saver) {
        event.preventDefault();
        saver.retry();
      }
    });
  }

  // ------------------------------------------------------------------------------------------------ saving
  async function reloadFromServer() {
    var data = await sff.api(workspaceUrl);
    E.blocks.load(data.workspace);
    saver.setVersion(data.version);
    E.files.set(data.files);
    applyCompile(data.compile);
    sff.toast("Loaded the newer version of your blocks.", "info", 3200);
  }

  function onConflict() {
    return E.dialogs
      .choose({
        title: "These blocks changed somewhere else",
        message:
          "Another tab or device saved this bot after you opened it. Pick which version to keep. You can only keep one of them.",
        choices: [
          { id: "load", label: "Load the other version", hint: "The changes you made in this tab are dropped.", kind: "primary" },
          { id: "keep", label: "Keep the version in this tab", hint: "The other version is replaced.", kind: "danger" },
        ],
        cancelLabel: "Decide later",
      })
      .then(function (choice) {
        if (choice === "load") {
          return reloadFromServer().then(
            function () { return "load"; },
            function (error) {
              sff.toast(error.message, "error", 6000);
              return null;
            }
          );
        }
        return choice;
      });
  }

  var reopenWarned = false;

  /* Where two copies of the blocks first differ, in a few words (for the console and for error messages). */
  function firstDifference(sent, kept) {
    function normal(state) {
      var copy = Object.assign({}, state);
      copy.variables = (state && state.variables ? state.variables.slice() : []).sort(function (a, b) {
        return String(a.id) < String(b.id) ? -1 : 1;
      });
      return copy;
    }
    function show(value) {
      var text = JSON.stringify(value);
      return text === undefined ? "nothing" : text.length > 60 ? text.slice(0, 57) + "..." : text;
    }
    function walk(a, b, path) {
      if (a === b) return "";
      var aObject = a && typeof a === "object";
      var bObject = b && typeof b === "object";
      if (!aObject || !bObject || Array.isArray(a) !== Array.isArray(b)) return path + ": " + show(a) + " became " + show(b);
      var keys = Object.keys(a).concat(Object.keys(b).filter(function (key) { return !(key in a); }));
      for (var i = 0; i < keys.length; i++) {
        var found = walk(a[keys[i]], b[keys[i]], path + (Array.isArray(a) ? "[" + keys[i] + "]" : "." + keys[i]));
        if (found) return found;
      }
      return "";
    }
    try {
      return walk(normal(sent), normal(kept), "workspace");
    } catch (problem) {
      return "";
    }
  }

  function showSavedCopyProblem(error, difference) {
    if (window.console) console.error("[editor] could not open the saved blocks", error, difference);
    if (reopenWarned) return;
    reopenWarned = true;
    sff.toast(
      "Your blocks were saved, but the editor can't reopen the saved copy" +
        (error && error.message ? " (" + String(error.message).slice(0, 120) + ")" : "") +
        (difference ? " [" + difference.slice(0, 160) + "]" : "") +
        ". What you see here is your own work, and you can keep adding blocks.",
      "warn",
      14000
    );
  }

  /* The server keeps its own tidy copy of what is saved. Nearly always it is the same blocks (it may trim a space or
     write an option the way it likes), and then nothing is reloaded: reloading throws away what can be undone and
     moves the view. Only when it had to remove blocks does the editor show what was kept. */
  function onSaved(result, newer, sent) {
    E.files.set(result.files);
    applyCompile(result.compile);
    if (!result.workspace) return;
    var difference = firstDifference(sent, result.workspace);
    if (!result.dropped) {
      if (window.console && difference) console.info("[editor] the server kept a slightly different copy: " + difference);
      return;
    }
    if (newer) return; /* more changes were made while saving: the next save brings the answer again */
    if (E.blocks.isDragging()) {
      setTimeout(function () { onSaved(result, false, sent); }, 600); /* never replace the blocks under a block being dragged */
      return;
    }
    try {
      E.blocks.load(result.workspace, { keepView: true });
    } catch (error) {
      /* The blocks were saved, but the editor can't open the version the server kept. What is on screen is still
         the person's own work (the failed load put it back), so it stays. */
      showSavedCopyProblem(error, difference);
      return;
    }
    sff.toast(E.plural(result.dropped, "block") + " couldn't be kept and " + (result.dropped === 1 ? "was" : "were") + " removed.", "warn", 6000);
  }

  // ------------------------------------------------------------------------------------------------ start
  function start(blocksPayload, data) {
    if (!window.Blockly) throw new Error("The block library didn't load. Check your connection and try again.");

    E.blocks.init(blocksPayload);
    E.files.init(botId, data.files, data.limits);
    E.code.init(resolveOwner);
    E.problems.init();
    E.console.init();
    E.runner.init({
      botId: botId,
      mode: canRun || canSee ? root.dataset.runner : "off",
      compile: function () { return latest; },
      flush: function () { return saver.flush(); },
      showProblems: function () { goTo("problems"); },
      showConsole: function () { if (isPhone()) showView("console"); },
    });
    E.saved.init({
      botId: botId,
      /* Someone who may see the files, read the console or run the bot may look at what the bot remembers; only a person
         who may run it can forget it. A site that doesn't run bots has nothing to show. */
      canLook: root.dataset.runner !== "off" && (canFiles || canSee || canRun),
      canForget: canRun,
    });

    E.blocks.create(document.getElementById("blockly"), { readOnly: !canEdit });
    E.blocks.load(data.workspace);

    saver = E.autosave.create({
      botId: botId,
      version: data.version,
      serialize: function () {
        return E.blocks.isEmpty() ? null : E.blocks.save();
      },
      onSaved: onSaved,
      onConflict: onConflict,
      onStatus: setStatus,
    });

    applyCompile(data.compile);
    setStatus("saved");

    E.bus.on("change", function () {
      if (!canEdit) return; /* nothing to save: this person can only look */
      saver.touch();
      updateUndo();
    });
    E.bus.on("select", function (id) {
      E.code.highlight(id, resolveOwner);
    });
    E.bus.on("code:pick", function (id) {
      if (isPhone()) showView("blocks");
      E.blocks.reveal(id);
    });
    E.bus.on("problem:pick", function (id) {
      if (isPhone()) showView("blocks");
      E.blocks.reveal(id);
    });
    E.bus.on("files:reveal", function (name) {
      if (isPhone()) showView("blocks");
      if (!E.blocks.revealFile(name)) sff.toast("No block uses " + name + " right now.", "info", 2600);
    });
    E.bus.on("flyout", function (open) {
      refs.tip.classList.toggle("is-covered", open); /* the block list would hide half of the tip */
      if (open && !refs.tip.hidden) {
        /* they have found the family rail, so the tip has done its job and would only sit in the way of the blocks */
        refs.tip.hidden = true;
        E.store.set("tip-closed", true);
      }
    });
    E.bus.on("compile", applyCompile);
    E.bus.on("files:dropped", function () {
      goTo("files");
    });

    refs.tools.hidden = false;
    refs.loading.hidden = true;
    E.blocks.resize();
    updateUndo();
    started = true;

    if (data.damaged) {
      sff.toast("Your saved blocks were damaged, so you're starting again with the starter blocks.", "warn", 8000);
    } else if (data.dropped) {
      sff.toast(E.plural(data.dropped, "saved block") + " couldn't be loaded and " + (data.dropped === 1 ? "was" : "were") + " left out.", "warn", 8000);
    }
  }

  async function boot() {
    refs.failed.hidden = true;
    refs.loading.hidden = false;
    setStatus("loading");
    try {
      var results = await Promise.all([sff.api("/api/blocks"), sff.api(workspaceUrl), E.fontsReady()]);
      start(results[0], results[1]);
    } catch (error) {
      if (window.console) console.error("[editor] could not start", error);
      refs.loading.hidden = true;
      refs.failed.hidden = false;
      refs.failedText.textContent = (error && error.message) || "Something went wrong while loading your blocks.";
      setStatus("error", "");
      refs.statusText.textContent = "Not loaded";
    }
  }

  wireTabs();
  wireTools();
  wireSplitters();
  document.getElementById("ed-retry").addEventListener("click", function () {
    if (started) return;
    boot();
  });
  /* Some browsers (a resized window on a tablet, a toolbar that hides) report the page's size late or wrongly and
     leave a strip at the side or the bottom. The window knows its real size, so the editor is set to it. */
  function fitWindow() {
    var vv = window.visualViewport;
    var width = Math.round(vv && vv.scale === 1 ? vv.width : window.innerWidth);
    var height = Math.round(vv && vv.scale === 1 ? vv.height : window.innerHeight);
    var body = document.body;
    if (width > 200 && height > 200) {
      body.style.width = width + "px";
      body.style.height = height + "px";
    }
  }
  fitWindow();
  /* The family rail hides its scrollbar, so on a window too short for all of it the chevron under it is the only
     sign there is more below. It is shown only while the last family is still out of reach. */
  function markRail() {
    var shell = document.getElementById("editor");
    var rail = shell && shell.querySelector(".blocklyToolbox");
    if (!rail) return;
    var below = rail.scrollHeight - rail.clientHeight - rail.scrollTop;
    shell.setAttribute("data-rail-more", below > 4 ? "yes" : "no");
  }
  /* The rail is Blockly's own element and only turns up once the workspace is injected, so the first mark waits
     for it rather than running before it exists. */
  function wireRail() {
    var rail = document.querySelector(".blocklyToolbox");
    if (rail) {
      if (!rail.dataset.railWired) {
        rail.dataset.railWired = "yes";
        rail.addEventListener("scroll", markRail, { passive: true });
      }
      markRail();
      wireFlyout();
      return;
    }
    if (window.MutationObserver) {
      var watch = new MutationObserver(function () {
        if (!document.querySelector(".blocklyToolbox")) return;
        watch.disconnect();
        wireRail();
      });
      watch.observe(document.getElementById("blockly"), { childList: true, subtree: true });
    }
  }
  /* A family's own list of blocks is as tall as the window too, so a long family runs past its bottom edge. The
     list scrolls by itself; these cues fade the block at the edge and offer a page arrow while there is more in
     that direction, and take their width from the flyout. */
  function markFlyout() {
    var shell = document.getElementById("editor");
    var fly = document.querySelector(".blocklyFlyout");
    if (!shell || !fly) return;
    var box = fly.getBoundingClientRect();
    var blocks = fly.querySelectorAll(".blocklyDraggable");
    var open = getComputedStyle(fly).display !== "none" && blocks.length > 0;
    var below = false;
    var above = false;
    if (open) {
      var bottom = -Infinity;
      for (var i = 0; i < blocks.length; i++) {
        var rect = blocks[i].getBoundingClientRect();
        if (rect.bottom > bottom) bottom = rect.bottom;
      }
      below = bottom > box.bottom + 2;
      above = !!E.blocks.flyoutScrollValue && E.blocks.flyoutScrollValue() > 2;
    }
    shell.setAttribute("data-flyout-more", below ? "yes" : "no");
    shell.setAttribute("data-flyout-less", above ? "yes" : "no");
    if (!open) return;
    /* The list can be wider than the space the side panel leaves, and its right edge is then under the panel, so
       the cues stop at the edge of what can be seen. */
    var stage = shell.querySelector(".ed-stage");
    var view = stage ? stage.getBoundingClientRect() : box;
    var left = Math.round(box.left);
    var right = Math.min(Math.round(box.right), Math.round(view.right));
    var cues = shell.querySelectorAll(".ed-flyout-cue");
    for (var j = 0; j < cues.length; j++) {
      cues[j].style.left = left + "px";
      cues[j].style.width = Math.max(80, right - left) + "px";
    }
  }
  /* The arrows page the list: one page on a tap, and a page every so often while held. */
  function wireFlyoutArrows() {
    [["ed-flyout-up", -1], ["ed-flyout-down", 1]].forEach(function (pair) {
      var button = document.getElementById(pair[0]);
      if (!button || button.dataset.wired) return;
      button.dataset.wired = "yes";
      var dir = pair[1];
      var delay = null;
      var repeat = null;
      var page = function () {
        var fly = document.querySelector(".blocklyFlyout");
        var height = fly ? fly.getBoundingClientRect().height : 0;
        if (E.blocks.scrollFlyoutBy) {
          E.blocks.scrollFlyoutBy(dir * Math.max(120, Math.round(height * 0.78)));
        }
        markFlyout();
      };
      var stop = function () {
        clearTimeout(delay);
        clearInterval(repeat);
        delay = repeat = null;
      };
      button.addEventListener("pointerdown", function (event) {
        event.preventDefault();
        page();
        delay = setTimeout(function () {
          repeat = setInterval(page, 110);
        }, 420);
      });
      ["pointerup", "pointerleave", "pointercancel", "blur"].forEach(function (name) {
        button.addEventListener(name, stop);
      });
      button.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " " || event.key === "Spacebar") {
          event.preventDefault();
          page();
        }
      });
    });
  }
  /* The flyout is Blockly's as well. Its blocks move when it scrolls, so the cue follows the flyout rather than
     being read once. */
  function wireFlyout() {
    var fly = document.querySelector(".blocklyFlyout");
    if (!fly || fly.dataset.cueWired) return;
    fly.dataset.cueWired = "yes";
    var pending = null;
    var update = function () {
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(markFlyout);
    };
    if (window.MutationObserver) {
      new MutationObserver(update).observe(fly, { childList: true, subtree: true, attributes: true });
    }
    fly.addEventListener("wheel", update, { passive: true });
    if (E.blocks.wireFlyoutTouch) E.blocks.wireFlyoutTouch();
    wireFlyoutArrows();
    markFlyout();
  }
  window.addEventListener("resize", function () {
    fitWindow();
    E.blocks.resize();
    markRail();
    markFlyout();
  });
  window.addEventListener("orientationchange", function () {
    setTimeout(function () { fitWindow(); E.blocks.resize(); markRail(); markFlyout(); }, 250);
  });
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", function () {
      fitWindow();
      E.blocks.resize();
      markRail();
      markFlyout();
    });
  }
  if (window.ResizeObserver) {
    var pending = null;
    new ResizeObserver(function () {
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(function () {
        E.blocks.resize();
        markRail();
        markFlyout();
      });
    }).observe(document.getElementById("blockly"));
  }
  boot();
  wireRail();
})();
