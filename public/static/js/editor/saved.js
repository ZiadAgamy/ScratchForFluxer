/* The "Saved variables" box at the bottom of the Files tab: what the bot remembers from one run to the next (the variables
   its "remember" blocks name).

   The site keeps the values. The runner reads them from the bot while it runs (every few seconds) and when it stops, and
   sends them to the site, so this box shows them without touching the bot:

     GET    /api/bots/{id}/saved          { values: [{ name, kind, value, items? }], updated_at, limit }
     DELETE /api/bots/{id}/saved/{name}   forget one value  (answers like the GET, plus { forgotten })
     DELETE /api/bots/{id}/saved          forget all of them

   A value can only be forgotten while the bot is stopped: a running bot keeps its values and would save them again, so
   the site refuses (409) and the buttons are switched off while the bot is starting, running or stopping.
   Everything the bot wrote is text to this page, never markup. */
(function () {
  "use strict";

  var E = window.sffEditor;
  var el = E.el;
  var sff = window.sff;

  var KIND_ICON = { number: "hash", text: "text-aa", list: "list-numbers", "yes/no": "toggle-left" };
  var KIND_LABEL = { number: "Number", text: "Text", list: "List", "yes/no": "Yes / no" };
  var FRESH_MS = 4000; /* a box that was filled this recently is not asked for again when the tab is opened */
  var POLL_MS = 20000; /* while the bot runs and the box is on screen (the runner sends its values every 15 seconds) */

  var s = {
    botId: "",
    canForget: false,
    values: [],
    limit: 0,
    updatedAt: "",
    loaded: false,
    failed: false,
    loading: false,
    fetchedAt: 0,
    running: false,
    busy: false,
    timer: null,
  };
  var refs = {};

  function url(name) {
    return "/api/bots/" + encodeURIComponent(s.botId) + "/saved" + (name ? "/" + encodeURIComponent(name) : "");
  }

  function isShown() {
    var pane = document.getElementById("pane-files");
    return !!pane && !pane.hidden && !document.hidden;
  }

  // ------------------------------------------------------------------------------------------------ what is shown
  function isOpen() {
    return refs.toggle.getAttribute("aria-expanded") === "true";
  }

  function setOpen(open, remember) {
    refs.toggle.setAttribute("aria-expanded", open ? "true" : "false");
    refs.body.hidden = !open;
    if (remember) E.store.set("saved-open", open);
    if (open && remember) refreshIfStale();
  }

  function note() {
    if (s.failed) return "The saved values couldn't be loaded.";
    if (!s.loaded) return "Loading…";
    if (s.running) {
      return s.values.length
        ? "Your bot is running, so these are the values it has saved so far. Stop the bot to forget any of them."
        : "Your bot is running. What it remembers shows up here a few seconds after it changes.";
    }
    if (!s.values.length) {
      return "Nothing is saved yet. Use the “remember … even after the bot restarts” block (in Variables) to keep a variable when the bot stops.";
    }
    return "The bot starts with these values the next time it runs.";
  }

  function detail(item) {
    if (item.kind === "list") return E.plural(item.items || 0, "item") + (item.value ? " · " + item.value : "");
    return item.value;
  }

  function row(item) {
    var blocked = s.running || s.busy || !s.canForget;
    var why = !s.canForget ? "Only people who may run the bot can forget its values." : s.running ? "Stop the bot first" : "Forget this value";
    return el("div", { class: "ed-saved-row", role: "listitem", data: { name: item.name } }, [
      el("span", { class: "ed-saved-icon", title: KIND_LABEL[item.kind] || item.kind }, [E.icon(KIND_ICON[item.kind] || "hash")]),
      el("div", { class: "ed-saved-main" }, [
        el("strong", { class: "ed-saved-name", text: item.name, title: item.name }),
        el("span", { class: "ed-saved-meta" }, [
          el("span", { class: "ed-saved-kind", text: KIND_LABEL[item.kind] || item.kind }),
          el("code", { class: "ed-saved-value", text: detail(item), title: detail(item) }),
        ]),
      ]),
      el("button", {
        class: "ed-icon-btn ed-saved-forget-one", /* not ed-icon-danger: that one is hidden from people who may not manage files */
        type: "button",
        "aria-label": "Forget " + item.name,
        title: why,
        disabled: blocked,
        on: { click: function () { forgetOne(item); } },
      }, [E.icon("trash")]),
    ]);
  }

  function render() {
    if (!refs.box) return;
    var count = s.values.length;
    refs.count.textContent = String(count);
    refs.note.textContent = note();
    refs.note.classList.toggle("is-error", s.failed);
    E.clear(refs.list);
    s.values.forEach(function (item) {
      refs.list.appendChild(row(item));
    });
    refs.list.hidden = !count;
    refs.empty.hidden = !(s.loaded && !s.failed && !count);
    refs.retry.hidden = !s.failed;
    refs.refresh.disabled = s.loading;
    refs.all.hidden = !count;
    refs.all.disabled = s.running || s.busy || !s.canForget;
    refs.all.title = !s.canForget ? "Only people who may run the bot can forget its values." : s.running ? "Stop the bot first" : "Forget everything the bot remembers";
    refs.updated.textContent = s.updatedAt ? "Saved " + E.timeAgo(s.updatedAt) : "";
    refs.updated.hidden = !s.updatedAt;
    refs.limit.textContent = s.limit ? "A bot can remember up to " + s.limit.toLocaleString("en-US") + " characters in all." : "";
  }

  function take(result) {
    s.values = result.values || [];
    s.limit = result.limit || s.limit;
    s.updatedAt = result.updated_at || "";
    s.loaded = true;
    s.failed = false;
    s.fetchedAt = Date.now();
  }

  // ------------------------------------------------------------------------------------------------ loading
  async function refresh(loud) {
    if (s.loading || !refs.box) return;
    s.loading = true;
    render();
    try {
      take(await sff.api(url()));
    } catch (error) {
      if (!s.loaded) s.failed = true;
      if (loud) sff.toast((error && error.message) || "The saved values couldn't be loaded.", "error", 5000);
    } finally {
      s.loading = false;
      render();
    }
  }

  function refreshIfStale() {
    if (!s.loaded || s.failed || Date.now() - s.fetchedAt > FRESH_MS) refresh(false);
  }

  /* While the bot runs its values change, so the box asks again now and then, but only while it can be seen. */
  function syncTimer() {
    var wanted = s.running && !!refs.box;
    if (wanted && !s.timer) {
      s.timer = setInterval(function () {
        if (isShown()) refresh(false);
      }, POLL_MS);
    } else if (!wanted && s.timer) {
      clearInterval(s.timer);
      s.timer = null;
    }
  }

  function onRunState(state) {
    var was = s.running;
    s.running = state === "starting" || state === "running" || state === "stopping";
    syncTimer();
    render();
    /* The runner sends the last values before the run is reported as stopped, so this is the moment to look. */
    if (was && !s.running) refresh(false);
  }

  // ------------------------------------------------------------------------------------------------ forgetting
  async function forget(name, title, message, confirmLabel) {
    if (s.busy || s.running) return;
    var ok = await E.dialogs.confirm({ title: title, message: message, confirmLabel: confirmLabel, danger: true });
    if (!ok) return;
    s.busy = true;
    render();
    try {
      var result = await sff.api(url(name), { method: "DELETE" });
      take(result);
      sff.toast(name ? "Forgot " + name : "Forgot everything the bot remembered", "ok", 2600);
    } catch (error) {
      sff.toast((error && error.message) || "The values couldn't be forgotten.", "error", 6500);
      refresh(false); /* it may have started running in another tab, or somebody else may have changed them */
    } finally {
      s.busy = false;
      render();
    }
  }

  function forgetOne(item) {
    return forget(
      item.name,
      "Forget " + item.name + "?",
      "The next time the bot runs, " + item.name + " starts again from the beginning. This can't be undone.",
      "Forget"
    );
  }

  function forgetAll() {
    var count = s.values.length;
    return forget(
      null,
      "Forget everything?",
      "The " + E.plural(count, "value") + " the bot remembers will be removed, and every remembered variable starts again from the beginning the next time the bot runs. This can't be undone.",
      "Forget all"
    );
  }

  // ------------------------------------------------------------------------------------------------ start
  function init(options) {
    s.botId = options.botId;
    s.canForget = !!options.canForget;
    refs = {
      box: document.getElementById("saved-box"),
      toggle: document.getElementById("saved-toggle"),
      body: document.getElementById("saved-body"),
      count: document.getElementById("saved-count"),
      note: document.getElementById("saved-note"),
      list: document.getElementById("saved-list"),
      empty: document.getElementById("saved-empty"),
      retry: document.getElementById("saved-retry"),
      refresh: document.getElementById("saved-refresh"),
      all: document.getElementById("saved-forget-all"),
      updated: document.getElementById("saved-updated"),
      limit: document.getElementById("saved-limit"),
    };
    if (!refs.box) return;
    if (!options.canLook) {
      refs.box = null; /* a person who may not see the files, the console or run the bot has no use for the box */
      return;
    }
    refs.box.hidden = false;
    setOpen(E.store.get("saved-open", true) !== false, false);
    refs.toggle.addEventListener("click", function () {
      setOpen(!isOpen(), true);
    });
    refs.refresh.addEventListener("click", function () {
      refresh(true);
    });
    refs.retry.addEventListener("click", function () {
      refresh(true);
    });
    refs.all.addEventListener("click", forgetAll);
    E.bus.on("run:state", onRunState);
    E.bus.on("tab:shown", function (name) {
      if (name === "files" && isOpen()) refreshIfStale();
    });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && isShown() && s.running) refreshIfStale();
    });
    if (E.runner && E.runner.state) onRunState(E.runner.state());
    render();
    refresh(false);
  }

  E.saved = {
    init: init,
    refresh: function () {
      return refresh(false);
    },
    values: function () {
      return s.values.slice();
    },
  };
})();
