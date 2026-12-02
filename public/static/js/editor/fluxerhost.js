/* The FluxerHost pop-up: after a person downloads their code ("Get code", then the Python file or the folder), the editor
   shows it once and offers FluxerHost, where Scratch For Fluxer's own runner lives and where a downloaded bot can keep
   running all day.

   The site only loads this script when SHOW_PARTNERSHIP_TEXT is on (it is off unless the person who runs the site turns
   it on). Even then the pop-up is polite:
     - it comes at most once per visit to the editor, a moment after the download has started;
     - "Don't show this again" switches it off for good in this browser;
     - Escape, the X, a click outside and the keyboard all close it, and it never takes the focus off the close button,
       so a key that is still held down from pressing Enter on the download can't open FluxerHost by accident.

   The words and the address are written here once so a test can hold them against the page. */
(function () {
  "use strict";

  var E = window.sffEditor;
  var el = E.el;

  var HOST_URL = "https://docs.google.com/forms/d/e/1FAIpQLSfkDWvm8BYuEAClpWq3tAuKvVOxtyzbQruLsMujJZL5inu-sA/viewform?usp=send_form";
  var PAGE_URL = "/fluxerhost";
  var STORE_KEY = "fluxerhost-popup";
  var DELAY_MS = 600; /* long enough for the browser to start the download first */

  var TEXT = {
    headline: "Want to host your bot 24/7?",
    line: "FluxerHost gives free bot hosting. Apply to host your own Fluxer bot.",
    note: "Scratch For Fluxer uses FluxerHost too. :)",
    button: "Apply for FluxerHost",
    more: "How does it work?",
    never: "Don't show this again",
    close: "Close",
  };

  var shownThisVisit = false;
  var pending = null;

  function switchedOff() {
    return E.store.get(STORE_KEY, "") === "off";
  }

  function build(dialog, close) {
    dialog.classList.add("fh-dialog");
    dialog.setAttribute("aria-labelledby", "fh-title");
    dialog.setAttribute("aria-describedby", "fh-text");
    dialog.dataset.fluxerhost = "popup";

    dialog.appendChild(
      el("div", { class: "fh-pop" }, [
        el("button", {
          class: "fh-pop-close" /* its cross is drawn by the style sheet */,
          type: "button",
          "aria-label": TEXT.close,
          "data-autofocus": true,
          on: {
            click: function () {
              close("closed");
            },
          },
        }),
        el("div", { class: "fh-pop-top" }, [
          el("span", { class: "fh-pop-badge" }, [E.icon("rocket-launch")]),
          el("span", { class: "fh-mark" }, [
            "Fluxer",
            el("span", { class: "fh-mark-host", text: "Host" }),
          ]),
        ]),
        el("h2", { id: "fh-title", text: TEXT.headline }),
        el("p", { class: "fh-pop-text", id: "fh-text", text: TEXT.line }),
        el(
          "a",
          {
            class: "btn btn-lg fh-btn",
            href: HOST_URL,
            target: "_blank",
            rel: "noopener noreferrer",
            on: {
              click: function () {
                close("went");
              },
            },
          },
          [el("span", { text: TEXT.button }), E.icon("arrow-up-right")]
        ),
        el("p", { class: "fh-pop-note", text: TEXT.note }),
        el("div", { class: "fh-pop-foot" }, [
          el("a", { href: PAGE_URL, target: "_blank", rel: "noopener", text: TEXT.more }),
          el("button", {
            class: "fh-pop-skip",
            type: "button",
            text: TEXT.never,
            on: {
              click: function () {
                E.store.set(STORE_KEY, "off");
                close("never");
              },
            },
          }),
        ]),
      ])
    );
  }

  function show() {
    pending = null;
    return E.dialogs.open(build, "dismissed");
  }

  /* A download has started (the Python file or the folder: the pop-up is the same for both). */
  function onDownload() {
    if (shownThisVisit || pending || switchedOff()) return;
    shownThisVisit = true;
    pending = setTimeout(show, DELAY_MS);
  }

  E.bus.on("download:started", onDownload);

  E.fluxerhost = {
    text: TEXT,
    url: HOST_URL,
    page: PAGE_URL,
    show: show,
    shownThisVisit: function () {
      return shownThisVisit;
    },
  };
})();
