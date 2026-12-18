/* The block workspace: registers the blocks from /api/blocks with Blockly, sets up the theme and the toolbox, and
   keeps the pieces that are not part of Blockly itself (variables, the file dropdown, problem markers, selection).
   Nothing here decides what a block does. The server says which blocks exist, and writes the Python from them. */
(function () {
  "use strict";

  var E = window.sffEditor;
  var B = window.Blockly;
  var el = E.el;

  /* The most a text block holds. The server's limit is the same number (tests/test_text_limits.py keeps them equal). */
  var TEXT_LIMIT = 2000;

  var payload = null;
  var workspace = null;
  var loading = false;
  var categories = {};
  var lockedTypes = [];
  var problemBlocks = {};

  // ------------------------------------------------------------------------------------------------ colours
  function channels(hex) {
    var value = hex.replace("#", "");
    return [parseInt(value.slice(0, 2), 16), parseInt(value.slice(2, 4), 16), parseInt(value.slice(4, 6), 16)];
  }

  function toHex(rgb) {
    return (
      "#" +
      rgb
        .map(function (part) {
          var n = Math.max(0, Math.min(255, Math.round(part)));
          return (n < 16 ? "0" : "") + n.toString(16);
        })
        .join("")
    );
  }

  /* `hex` blended towards `other` by `amount` (0 = hex, 1 = other). */
  function mix(hex, other, amount) {
    var a = channels(hex);
    var b = channels(other);
    return toHex(
      a.map(function (part, index) {
        return part + (b[index] - part) * amount;
      })
    );
  }

  // ------------------------------------------------------------------------------------------------ the theme
  function buildTheme() {
    var blockStyles = {};
    var categoryStyles = {};
    payload.categories.forEach(function (category) {
      blockStyles[category.id] = {
        colourPrimary: category.color,
        colourSecondary: mix(category.color, "#000000", 0.3),
        colourTertiary: mix(category.color, "#000000", 0.5),
      };
      categoryStyles[category.id] = { colour: category.color };
    });
    var bot = categories.bot.color;
    /* The two blocks that start and end every bot share the Bot colour. */
    blockStyles.config = {
      colourPrimary: bot,
      colourSecondary: mix(bot, "#000000", 0.3),
      colourTertiary: mix(bot, "#000000", 0.5),
    };
    /* Text and number boxes: white pills (the dark ink on top is set in CSS). */
    blockStyles.literal = { colourPrimary: "#ffffff", colourSecondary: "#e7e5ee", colourTertiary: "#9d99ad" };

    return B.Theme.defineTheme("sff", {
      name: "sff",
      base: B.Themes.Zelos,
      blockStyles: blockStyles,
      categoryStyles: categoryStyles,
      fontStyle: { family: '"IBM Plex Sans", system-ui, sans-serif', weight: "600", size: 12 },
      startHats: false,
      componentStyles: {
        workspaceBackgroundColour: "#0f0e11",
        toolboxBackgroundColour: "#17161b",
        toolboxForegroundColour: "#f3f2f6",
        flyoutBackgroundColour: "#1d1c22",
        flyoutForegroundColour: "#f3f2f6",
        flyoutOpacity: 1,
        scrollbarColour: "#4b4958",
        scrollbarOpacity: 0.55,
        insertionMarkerColour: "#ffffff",
        insertionMarkerOpacity: 0.3,
        markerColour: "#4589ff",
        cursorColour: "#4589ff",
        selectedGlowColour: "#4589ff",
        selectedGlowOpacity: 0.6,
        replacementGlowColour: "#ffffff",
        replacementGlowOpacity: 0.5,
      },
    });
  }

  // ------------------------------------------------------------------------------------------------ icons drawn inside blocks
  var glyphs = {};
  /* The character a Phosphor icon is drawn with, read from the icon font's own stylesheet. */
  function glyph(name) {
    if (glyphs[name] === undefined) {
      var probe = document.createElement("i");
      probe.className = "ph-fill ph-" + name;
      probe.style.cssText = "position:absolute;visibility:hidden";
      document.body.appendChild(probe);
      var content = window.getComputedStyle(probe, "::before").content;
      probe.remove();
      glyphs[name] = content && content !== "none" && content !== "normal" ? content.replace(/^["']|["']$/g, "") : "";
    }
    return glyphs[name];
  }

  function iconField(name) {
    return new B.FieldLabel(glyph(name), "sff-glyph");
  }

  // ------------------------------------------------------------------------------------------------ the file dropdown
  var UPLOAD = "__upload__";
  var NONE_CHOSEN = "choose a file";

  class FieldAsset extends B.FieldDropdown {
    constructor(kinds, value) {
      super(function () {
        return [[NONE_CHOSEN, ""]];
      });
      this.kinds = kinds || [];
      this.setValue(typeof value === "string" ? value : this.firstFile());
    }

    static fromJson(options) {
      return new FieldAsset(options.kinds, options.value);
    }

    firstFile() {
      var names = E.files ? E.files.names(this.kinds) : [];
      return names.length ? names[0] : "";
    }

    /* The files this block can use, plus the one it names now (even if that file is gone) so the choice is never lost. */
    getOptions() {
      var names = E.files ? E.files.names(this.kinds || []) : [];
      var options = names.map(function (name) {
        return [name, name];
      });
      var value = this.value_;
      if (!value) options.unshift([NONE_CHOSEN, ""]);
      else if (names.indexOf(value) === -1) options.push([value, value]);
      options.push(B.FieldDropdown.SEPARATOR, ["Upload a file…", UPLOAD]);
      this.generatedOptions = options;
      return options;
    }

    doClassValidation_(value) {
      return typeof value === "string" && value !== UPLOAD ? value : null;
    }

    onItemSelected_(menu, item) {
      if (item.getValue() === UPLOAD) {
        var field = this;
        E.files.pick(this.kinds).then(function (added) {
          if (added.length) field.setValue(added[added.length - 1]);
        });
        return;
      }
      super.onItemSelected_(menu, item);
    }

    getDisplayText_() {
      return this.value_ ? super.getDisplayText_() : NONE_CHOSEN;
    }

    render_() {
      super.render_();
      var group = this.fieldGroup_;
      if (!group) return;
      var missing = !!this.value_ && !(E.files && E.files.find(this.value_));
      var empty = !this.value_;
      group.classList.toggle("sff-missing", missing);
      group.classList.toggle("sff-empty", empty);
    }

    /* Called when files are added or removed: pick up the new list and redraw. */
    refresh() {
      this.generatedOptions = null;
      this.doValueUpdate_(this.value_);
      this.forceRerender();
    }
  }

  // ------------------------------------------------------------------------------------------------ the category buttons
  /* Blockly's category row, drawn as a coloured icon with its name underneath. */
  class SffCategory extends B.ToolboxCategory {
    createIconDom_() {
      var wrap = document.createElement("span");
      wrap.className = "sff-cat-icon";
      var name = this.toolboxItemDef_.icon;
      if (name) wrap.appendChild(E.icon(name));
      return wrap;
    }

    addColourBorder_(colour) {
      if (this.htmlDiv_) this.htmlDiv_.style.setProperty("--cat", colour || "#8b8998");
    }

    setSelected(selected) {
      if (!this.rowDiv_) return;
      this.rowDiv_.classList.toggle("blocklyToolboxSelected", !!selected);
      this.htmlDiv_.setAttribute("aria-selected", selected ? "true" : "false");
    }
  }

  // ------------------------------------------------------------------------------------------------ registering
  function defineBlocks() {
    B.fieldRegistry.register("field_sff_asset", FieldAsset);
    E.embeds.configure(payload.embed, payload.codenames);
    E.embeds.register();
    B.defineBlocksWithJsonArray(payload.blocks);

    /* A "hat" has a curved top and nothing can snap on above it. Blockly ignores a "hat" key in the JSON, so it is set
       when the block is made. */
    payload.hats.concat(["sff_bot_setup"]).forEach(function (type) {
      var definition = B.Blocks[type];
      var original = definition.init;
      definition.init = function () {
        original.call(this);
        this.hat = "cap";
      };
    });

    function addIcon(type, name) {
      var definition = B.Blocks[type];
      var original = definition.init;
      definition.init = function () {
        original.call(this);
        this.inputList[0].insertFieldAt(0, iconField(name));
      };
    }
    addIcon("sff_bot_setup", "robot");
    addIcon("sff_bot_login", "lock-key");
  }

  function trimMessages() {
    var Msg = B.Msg;
    Msg.NEW_VARIABLE = "Make a variable…";
    Msg.RENAME_VARIABLE = "Rename “%1”…";
    Msg.RENAME_VARIABLE_TITLE = "Rename “%1” to:";
    Msg.DELETE_VARIABLE = "Delete “%1”";
    Msg.DELETE_VARIABLE_CONFIRMATION = "%1 blocks use “%2”. Delete it and those blocks?";
    Msg.VARIABLE_ALREADY_EXISTS = "There is already something called “%1”.";
    Msg.VARIABLE_ALREADY_EXISTS_FOR_ANOTHER_TYPE = "There is already something called “%1”.";
    Msg.DELETE_ALL_BLOCKS = "Delete all %1 blocks?";
    Msg.CLEAN_UP = "Tidy up the blocks";
    Msg.COLLAPSE_ALL = "Collapse all blocks";
    Msg.EXPAND_ALL = "Expand all blocks";
    Msg.DUPLICATE_BLOCK = "Duplicate";
    Msg.DISABLE_BLOCK = "Turn this block off";
    Msg.ENABLE_BLOCK = "Turn this block on";
    Msg.DELETE_BLOCK = "Delete this block";
    Msg.DELETE_X_BLOCKS = "Delete %1 blocks";
    Msg.COLLAPSE_BLOCK = "Collapse this block";
    Msg.EXPAND_BLOCK = "Expand this block";
  }

  /* Things the saved blocks cannot hold (comments, "external inputs", help pages) are left out of the right-click menu. */
  function trimContextMenu() {
    var registry = B.ContextMenuRegistry.registry;
    ["blockComment", "blockInline", "blockHelp"].forEach(function (id) {
      try {
        registry.unregister(id);
      } catch (_) {
        /* already gone */
      }
    });
  }

  function hookDialogs() {
    B.dialog.setPrompt(function (message, defaultValue, callback) {
      /* On a touch screen, Blockly edits the text of a block in a dialog that asks "Change value:". That one is for
         text people write (a rule, a welcome), so it takes as much as a text block can hold and keeps it as typed.
         A box with a shorter limit of its own (a command name, say) still cuts the text to that limit. */
      var editingText = /change value/i.test(String(message));
      var options = editingText
        ? {
            title: "Edit text",
            label: "Text",
            value: defaultValue,
            maxLength: TEXT_LIMIT,
            trim: false,
            hint: "Up to " + TEXT_LIMIT + " characters.",
            confirmLabel: "Done",
            validate: function () { return ""; },
          }
        : { title: "Rename", label: message, value: defaultValue, validate: function (v) { return v ? "" : "Type a name first."; } };
      E.dialogs.prompt(options).then(callback);
    });
    B.dialog.setConfirm(function (message, callback) {
      E.dialogs.confirm({ title: "Are you sure?", message: message, confirmLabel: "Yes", danger: true }).then(callback);
    });
    B.dialog.setAlert(function (message, callback) {
      E.dialogs.alert({ title: "Heads up", message: message }).then(function () {
        if (callback) callback();
      });
    });
    B.dialog.setToast(function (_workspace, options) {
      window.sff.toast((options && options.message) || "", "info");
    });
  }

  // ------------------------------------------------------------------------------------------------ variables
  function variableMap() {
    return workspace.getVariableMap();
  }

  function normal(name) {
    return String(name).split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  }

  /* The sentence to show if `name` can't be used for a new variable or list ("" if it's fine). */
  function nameProblem(name) {
    var trimmed = String(name || "").split(/\s+/).filter(Boolean).join(" ");
    if (!trimmed) return "Give it a name first.";
    if (trimmed.length > 60) return "That name is too long. Use 60 characters or fewer.";
    var taken = variableMap()
      .getAllVariables()
      .some(function (variable) {
        return normal(variable.getName()) === normal(trimmed);
      });
    if (taken) return "There is already a variable or list called “" + trimmed + "”. Pick another name.";
    return "";
  }

  async function makeVariable(kind) {
    var isList = kind === "List";
    /* The dialog takes the focus, and Blockly closes the open block list when that happens. Open it again afterwards,
       so the new variable's blocks are right there. */
    var toolbox = workspace.getToolbox();
    var shown = toolbox && toolbox.getSelectedItem();
    var name = await E.dialogs.prompt({
      title: isList ? "Make a list" : "Make a variable",
      label: "Name",
      hint: isList ? "A list keeps many values together, like a list of jokes." : "A variable remembers one value, like a score.",
      maxLength: 60,
      confirmLabel: isList ? "Make list" : "Make variable",
      validate: nameProblem,
    });
    var variable = null;
    if (name) variable = variableMap().createVariable(name.split(/\s+/).filter(Boolean).join(" "), kind);
    if (toolbox && shown) {
      try {
        if (toolbox.getSelectedItem() === shown) toolbox.refreshSelection();
        else toolbox.setSelectedItem(shown);
      } catch (_) {
        /* the list simply stays closed */
      }
    }
    return variable;
  }

  /* Delete one of the person's variables or lists, and the blocks that use it (after asking). */
  async function deleteVariable(kind) {
    var noun = kind === "List" ? "list" : "variable";
    var found = variablesOf([kind]);
    if (!found.length) return;
    var toolbox = workspace.getToolbox();
    var shown = toolbox && toolbox.getSelectedItem();
    var chosen = found[0];
    if (found.length > 1) {
      var id = await E.dialogs.choose({
        title: "Delete a " + noun,
        message: "Which one?",
        choices: found.map(function (variable) {
          return { id: variable.getId(), label: variable.getName(), kind: "ghost" };
        }),
        cancelLabel: "Cancel",
      });
      if (!id) return;
      chosen = variableMap().getVariableById(id);
    }
    if (!chosen) return;
    var uses = B.Variables.getVariableUsesById(workspace, chosen.getId()).length;
    var sentence = uses
      ? uses + (uses === 1 ? " block uses" : " blocks use") + " “" + chosen.getName() + "”. Delete it and " + (uses === 1 ? "that block?" : "those blocks?")
      : "Delete the " + noun + " “" + chosen.getName() + "”?";
    var yes = await E.dialogs.confirm({ title: "Delete " + noun, message: sentence, confirmLabel: "Delete", danger: true });
    if (yes) variableMap().deleteVariable(chosen);
    if (toolbox && shown) {
      try {
        if (toolbox.getSelectedItem() === shown) toolbox.refreshSelection();
        else toolbox.setSelectedItem(shown);
      } catch (_) {
        /* the list simply stays closed */
      }
    }
  }

  // ------------------------------------------------------------------------------------------------ the toolbox
  function variablesOf(kinds) {
    return variableMap()
      .getAllVariables()
      .filter(function (variable) {
        return kinds.indexOf(variable.getType()) !== -1;
      })
      .sort(function (a, b) {
        return a.getName().toLowerCase() < b.getName().toLowerCase() ? -1 : 1;
      });
  }

  /* Which kind of thing a block is waiting for: its own variable or a list. */
  function nounFor(kinds) {
    return kinds.indexOf("") !== -1 ? "variable" : "list";
  }

  /* The flyout items for one toolbox entry (several when it gets one block per variable), or what it is waiting for. */
  function blocksFor(entry) {
    var block = { kind: "block", type: entry.type };
    if (entry.inputs) block.inputs = entry.inputs;
    if (!entry.variable) return { blocks: [block] };
    var found = variablesOf(entry.variable.kinds);
    if (entry.variable.each) {
      return {
        blocks: found.map(function (variable) {
          var copy = Object.assign({}, block);
          copy.fields = {};
          copy.fields[entry.variable.field] = { id: variable.getId() };
          return copy;
        }),
      };
    }
    if (!found.length) return { blocks: [], waiting: nounFor(entry.variable.kinds) };
    block.fields = {};
    block.fields[entry.variable.field] = { id: found[0].getId() };
    return { blocks: [block] };
  }

  // ------------------------------------------------------------------------------------------------ searching
  var filters = {}; /* what was typed into each family's search box */
  var searchIndex = null;

  /* Lower-case words with accents and punctuation out of the way, so "Ban" finds "ban" and "role's" finds "roles". */
  function plain(text) {
    return String(text).toLowerCase().replace(/[^a-z0-9\u0600-\u06ff ]+/g, " ").replace(/\s+/g, " ").trim();
  }

  function indexOfSearch() {
    if (searchIndex) return searchIndex;
    searchIndex = {};
    (payload.search || []).forEach(function (row) {
      var family = categories[row.family];
      searchIndex[row.type] = {
        type: row.type,
        family: row.family,
        familyName: family ? family.name : row.family,
        label: row.label,
        title: plain(row.label),
        text: plain(row.label + " " + row.tip + " " + (family ? family.name : "")),
      };
    });
    return searchIndex;
  }

  /* Every typed word has to appear somewhere in the block's words, tooltip or family. */
  function matches(type, query) {
    var row = indexOfSearch()[type];
    if (!row) return false;
    return plain(query).split(" ").every(function (word) {
      return !word || row.text.indexOf(word) !== -1;
    });
  }

  /* Blocks that fit `query`, best first: ones whose own words start with it, then ones containing it, then the rest. */
  function search(query, limit) {
    var wanted = plain(query);
    if (!wanted) return [];
    var words = wanted.split(" ");
    var scored = [];
    Object.keys(indexOfSearch()).forEach(function (type) {
      var row = indexOfSearch()[type];
      if (!words.every(function (word) { return row.text.indexOf(word) !== -1; })) return;
      var score = 3;
      if (row.title.indexOf(wanted) === 0) score = 0;
      else if (row.title.indexOf(wanted) !== -1) score = 1;
      else if (words.every(function (word) { return row.title.indexOf(word) !== -1; })) score = 2;
      scored.push({ row: row, score: score, order: scored.length });
    });
    scored.sort(function (a, b) {
      return a.score - b.score || a.order - b.order;
    });
    return scored.slice(0, limit || 40).map(function (hit) {
      return hit.row;
    });
  }

  /* Filter one family's block list and redraw it. */
  function setFilter(categoryId, query, silent) {
    filters[categoryId] = query;
    if (silent) return;
    var flyout = workspace && workspace.getFlyout();
    if (!flyout || !categories[categoryId]) return;
    try {
      flyout.show(flyoutContents(categoryId)); /* redraws just the list: no select events, so the search box keeps focus */
    } catch (_) {
      /* the list simply stays as it was */
    }
  }

  /* Only the open family keeps what was typed; the rest start fresh next time. */
  function resetFilters(keep) {
    Object.keys(filters).forEach(function (key) {
      if (key !== keep) filters[key] = "";
    });
  }

  function selectFamily(id) {
    var toolbox = workspace && workspace.getToolbox();
    var item = toolbox && toolbox.getToolboxItemById("cat-" + id);
    if (item) toolbox.setSelectedItem(item);
  }

  function closeFlyout() {
    var toolbox = workspace && workspace.getToolbox();
    if (toolbox) toolbox.clearSelection();
  }

  function currentFamily() {
    var item = workspace && workspace.getToolbox() && workspace.getToolbox().getSelectedItem();
    if (!item || !item.getId) return null;
    var id = String(item.getId());
    return id.indexOf("cat-") === 0 ? id.slice(4) : null;
  }

  /* Put a new block in the middle of what the person is looking at and select it. Returns "" or why it couldn't. */
  function addBlock(type) {
    var entry = null;
    Object.keys(payload.toolbox).forEach(function (key) {
      payload.toolbox[key].forEach(function (candidate) {
        if (candidate.type === type) entry = candidate;
      });
    });
    if (!entry) return "That block isn't available.";
    var made = blocksFor(entry);
    if (!made.blocks.length) return "Make a " + (made.waiting || "variable") + " first; this block needs one.";
    var json = made.blocks[0];
    if (lockedTypes.indexOf(type) !== -1 && workspace.getBlocksByType(type, false).length) return "You already have one of these.";
    var view = workspace.getMetricsManager().getViewMetrics(true);
    var spec = { type: json.type, x: Math.round(view.left + view.width / 2 - 60), y: Math.round(view.top + view.height / 3) };
    if (json.inputs) spec.inputs = json.inputs;
    if (json.fields) spec.fields = json.fields;
    B.Events.setGroup(true);
    try {
      var block = B.serialization.blocks.append(spec, workspace);
      block.select();
    } catch (_) {
      return "That block couldn't be added.";
    } finally {
      B.Events.setGroup(false);
    }
    return "";
  }

  /* What the flyout of one category shows. Blocks that need a variable get one of the person's own; if there is none the
     block waits until they have made one (opening a flyout never makes variables up). */
  function flyoutContents(categoryId) {
    var items = [{ kind: "sep", gap: 50 }]; /* room for the family's search box, which sits over the top of the list */
    var category = categories[categoryId];
    var own = null; /* the thing this category already has a "Make a ..." button for */
    if (category.button) {
      own = category.button.kind === "List" ? "list" : "variable";
      items.push({ kind: "button", text: category.button.label, callbackKey: own === "list" ? "SFF_MAKE_LIST" : "SFF_MAKE_VARIABLE" });
      if (variablesOf([own === "list" ? "List" : ""]).length) {
        items.push({ kind: "button", text: "Delete a " + own, callbackKey: own === "list" ? "SFF_DELETE_LIST" : "SFF_DELETE_VARIABLE" });
      }
    }
    var waiting = { variable: false, list: false };
    var query = filters[categoryId] || "";
    (payload.toolbox[categoryId] || []).forEach(function (entry) {
      if (query && !matches(entry.type, query)) return;
      var made = blocksFor(entry);
      if (made.waiting) waiting[made.waiting] = true;
      made.blocks.forEach(function (block) {
        items.push(block);
      });
    });
    if (query && !items.some(function (item) { return item.kind === "block"; }) && !Object.keys(waiting).some(function (k) { return waiting[k]; })) {
      items.push({ kind: "label", text: "No block matches “" + query + "”" });
    }
    if (query) waiting = { variable: false, list: false }; /* a search shows what it found, not the hints */
    var needed = ["variable", "list"].filter(function (noun) {
      return waiting[noun];
    });
    if (needed.length) {
      items.push({ kind: "label", text: "Make " + needed.map(function (noun) { return "a " + noun; }).join(" and ") + " to see more blocks here" });
      needed.forEach(function (noun) {
        if (noun !== own) {
          items.push({ kind: "button", text: "Make a " + noun, callbackKey: noun === "list" ? "SFF_MAKE_LIST" : "SFF_MAKE_VARIABLE" });
        }
      });
    }
    return items;
  }

  function toolboxDefinition() {
    return {
      kind: "categoryToolbox",
      contents: payload.categories.map(function (category) {
        return {
          kind: "category",
          name: category.name,
          categorystyle: category.id,
          custom: "SFF_" + category.id.toUpperCase(),
          icon: category.icon,
          toolboxitemid: "cat-" + category.id,
        };
      }),
    };
  }

  // ------------------------------------------------------------------------------------------------ the workspace
  function create(container, options) {
    var readOnly = !!(options && options.readOnly); /* a person who may only look: blocks can be read and moved around, not changed */
    var theme = buildTheme();
    var limits = {};
    lockedTypes.forEach(function (type) {
      limits[type] = 1;
    });

    workspace = B.inject(container, {
      toolbox: toolboxDefinition(),
      theme: theme,
      renderer: "zelos",
      sounds: false,
      readOnly: readOnly,
      media: "/static/vendor/blockly/media/",
      trashcan: !readOnly,
      comments: false,
      collapse: true,
      disable: true,
      maxInstances: limits,
      zoom: {
        controls: false,
        wheel: true,
        startScale: container.clientWidth < 700 ? 0.7 : 0.85, /* blocks start smaller on a phone */
        maxScale: 1.6,
        minScale: 0.35,
        scaleSpeed: 1.15,
        pinch: true,
      },
      move: { scrollbars: true, drag: true, wheel: true },
      grid: { spacing: 28, length: 2, colour: "#26242d", snap: false },
    });

    payload.categories.forEach(function (category) {
      workspace.registerToolboxCategoryCallback("SFF_" + category.id.toUpperCase(), function () {
        return flyoutContents(category.id);
      });
    });
    workspace.registerButtonCallback("SFF_MAKE_VARIABLE", function () {
      makeVariable("");
    });
    workspace.registerButtonCallback("SFF_MAKE_LIST", function () {
      makeVariable("List");
    });
    workspace.registerButtonCallback("SFF_DELETE_VARIABLE", function () {
      deleteVariable("");
    });
    workspace.registerButtonCallback("SFF_DELETE_LIST", function () {
      deleteVariable("List");
    });

    workspace.addChangeListener(onEvent);
    guardFlyoutScrollbar(workspace);
    return workspace;
  }

  /* Blockly counts a press anywhere outside the family rail as a click away and closes the open family, and its own
     flyout scrollbar is outside the rail. So dragging the scrollbar's track to reach the blocks further down used to
     throw the family away mid-scroll. While a press is on that scrollbar the selection stays. */
  function guardFlyoutScrollbar(ws) {
    var toolbox = ws.getToolbox && ws.getToolbox();
    var bars = document.querySelectorAll(".blocklyFlyoutScrollbar");
    if (!toolbox || !toolbox.clearSelection || !bars.length) return;
    var pressed = false;
    var down = function () { pressed = true; };
    var up = function () { setTimeout(function () { pressed = false; }, 0); };
    Array.prototype.forEach.call(bars, function (bar) {
      bar.addEventListener("pointerdown", down, true);
      bar.addEventListener("mousedown", down, true);
      bar.addEventListener("touchstart", down, true);
    });
    document.addEventListener("pointerup", up, true);
    document.addEventListener("mouseup", up, true);
    var clear = toolbox.clearSelection.bind(toolbox);
    toolbox.clearSelection = function () {
      if (pressed) return;
      return clear();
    };
  }

  /* The family's list of blocks scrolls inside a workspace of its own, so a finger and the page arrows both drive it
     through Blockly rather than through the scrollbar. */
  function flyoutOf() {
    return workspace && workspace.getFlyout ? workspace.getFlyout() : null;
  }

  function flyoutScrollValue() {
    var flyout = flyoutOf();
    return flyout ? -flyout.getWorkspace().scrollY : 0;
  }

  function flyoutScrollTo(value) {
    var flyout = flyoutOf();
    if (!flyout) return;
    var own = flyout.getWorkspace();
    var next = Math.max(0, value);
    if (next !== -own.scrollY) own.scroll(0, -next);
  }

  function scrollFlyoutBy(delta) {
    flyoutScrollTo(flyoutScrollValue() + delta);
  }

  /* A finger on the family list used to be read as a press on a block: dragging it pulled a copy of the block out
     onto the canvas and closed the family. On a touch screen the list scrolls instead, and a tap still adds the
     block. Mouse presses are left alone, so dragging a block out with a mouse works as before. */
  function wireFlyoutTouch() {
    var fly = document.querySelector(".blocklyFlyout");
    if (!fly || fly.dataset.touchWired) return;
    fly.dataset.touchWired = "yes";
    fly.style.touchAction = "none"; /* the browser must not pan or zoom the page from a finger here */
    var id = null;
    var fromY = 0;
    var fromValue = 0;
    var moved = false;

    fly.addEventListener("pointerdown", function (event) {
      if (event.pointerType === "mouse" || id !== null) return;
      id = event.pointerId;
      fromY = event.clientY;
      fromValue = flyoutScrollValue();
      moved = false;
      event.stopPropagation();
    }, true);

    fly.addEventListener("pointermove", function (event) {
      if (event.pointerId !== id) return;
      event.stopPropagation();
      var dy = event.clientY - fromY;
      if (!moved && Math.abs(dy) < 6) return;
      moved = true;
      if (event.cancelable) event.preventDefault();
      flyoutScrollTo(fromValue - dy);
    }, true);

    fly.addEventListener("pointerup", function (event) {
      if (event.pointerId !== id) return;
      event.stopPropagation();
      var tap = !moved;
      id = null;
      if (tap) addFromFlyout(event.clientX, event.clientY);
    }, true);

    fly.addEventListener("pointercancel", function (event) {
      if (event.pointerId === id) id = null;
    }, true);
  }

  /* A tap on a block in the list adds that block to the canvas, through the same call the block search uses. */
  function addFromFlyout(x, y) {
    var flyout = flyoutOf();
    var node = document.elementFromPoint(x, y);
    node = node && node.closest ? node.closest(".blocklyDraggable") : null;
    if (!flyout || !node) return;
    var listed = flyout.getWorkspace().getAllBlocks(false);
    for (var i = 0; i < listed.length; i++) {
      if (listed[i].getSvgRoot && listed[i].getSvgRoot() === node) {
        var problem = addBlock(listed[i].type);
        if (problem && window.sff && window.sff.toast) window.sff.toast(problem, "info", 2600);
        return;
      }
    }
  }

  function onEvent(event) {
    if (event.type === B.Events.SELECTED) {
      E.bus.emit("select", event.newElementId || null);
      return;
    }
    if (event.type === B.Events.TOOLBOX_ITEM_SELECT) {
      E.bus.emit("flyout", !!event.newItem); /* a block list opened (true) or closed (false) */
      return;
    }
    if (loading) return;
    if (event.type === B.Events.VAR_CREATE || event.type === B.Events.VAR_DELETE || event.type === B.Events.VAR_RENAME) {
      workspace.refreshToolboxSelection();
    }
    if (event.isUiEvent) return;
    if (event.type === B.Events.FINISHED_LOADING) return;
    E.bus.emit("change", event);
  }

  /* True when there is nothing in the workspace at all. The two locked blocks can't be deleted, so this only happens
     when something went wrong (a failed load); an empty workspace must never be saved over the person's blocks. */
  function isEmpty() {
    return !!workspace && workspace.getAllBlocks(false).length === 0;
  }

  /* Blockly changes a few settings while it opens blocks and puts them back when it is done, but not when it fails
     halfway: it leaves "group these changes" on and "remember for undo" off. Left like that, what is done next
     (adding a block, say) is not recorded properly. */
  function keepEventSettings(work) {
    var group = B.Events.getGroup();
    var record = B.Events.getRecordUndo();
    try {
      return work();
    } finally {
      B.Events.setGroup(group || false);
      B.Events.setRecordUndo(record);
    }
  }

  /* Put `state` (what the server sent) into the workspace without it counting as a change.
     All or nothing: if the blocks can't be opened, what was on screen is put back and the error is thrown.
     `options.keepView`: stay where you are (same place and zoom) instead of going back to the first block. */
  function load(state, options) {
    options = options || {};
    var before = workspace.getAllBlocks(false).length ? B.serialization.workspaces.save(workspace) : null;
    var view = options.keepView ? { x: workspace.scrollX, y: workspace.scrollY, scale: workspace.getScale() } : null;
    loading = true;
    B.Events.disable();
    try {
      keepEventSettings(function () {
        try {
          workspace.clear();
          B.serialization.workspaces.load(state, workspace);
        } catch (error) {
          try {
            workspace.clear();
            if (before) B.serialization.workspaces.load(before, workspace);
          } catch (restoreError) {
            if (window.console) console.error("[editor] could not put the blocks back", restoreError);
          }
          throw error;
        }
      });
    } finally {
      B.Events.enable();
      loading = false;
    }
    workspace.clearUndo();
    problemBlocks = {};
    refreshFiles();
    if (view) {
      workspace.setScale(view.scale);
      workspace.scroll(view.x, view.y);
    } else {
      scrollToStart();
    }
    E.bus.emit("undo-state");
  }

  /* Replace the blocks with `state` but as one step the undo button can take back. */
  function loadUndoable(state) {
    var before = B.serialization.workspaces.save(workspace);
    keepEventSettings(function () {
      try {
        B.Events.setGroup(true);
        workspace.clear();
        B.serialization.workspaces.load(state, workspace);
      } catch (error) {
        B.Events.setGroup(false);
        workspace.clear();
        B.serialization.workspaces.load(before, workspace); /* put back what was there */
        throw error;
      }
    });
    problemBlocks = {};
    refreshFiles();
    scrollToStart();
    E.bus.emit("undo-state");
  }

  function save() {
    var state = B.serialization.workspaces.save(workspace);
    if (!state.variables) state.variables = []; /* Blockly leaves the key out when there are none; the server always has it */
    return state;
  }

  /* Show the first block at the top left, with a little room around it. */
  function scrollToStart() {
    var box = workspace.getBlocksBoundingBox();
    if (!box || (box.right === box.left && box.bottom === box.top)) return;
    var scale = workspace.getScale();
    var margin = window.innerWidth < 900 ? 18 : 48; /* room left of the first block, less on a phone */
    workspace.scroll(margin - box.left * scale, 36 - box.top * scale);
  }

  // ------------------------------------------------------------------------------------------------ problems on blocks
  /* diagnostics: [{ level, message, block }]. A block with a problem gets a warning sign and a red outline. */
  function showProblems(diagnostics) {
    if (!workspace) return;
    var byBlock = {};
    (diagnostics || []).forEach(function (item) {
      if (!item.block) return;
      (byBlock[item.block] = byBlock[item.block] || []).push(item);
    });
    Object.keys(problemBlocks).forEach(function (id) {
      if (byBlock[id]) return;
      var gone = workspace.getBlockById(id);
      if (gone) {
        gone.setWarningText(null);
        gone.removeClass("sff-error");
      }
    });
    Object.keys(byBlock).forEach(function (id) {
      var block = workspace.getBlockById(id);
      if (!block) return;
      var text = byBlock[id]
        .map(function (item) {
          return item.message;
        })
        .join("\n");
      block.setWarningText(text);
      if (byBlock[id].some(function (item) { return item.level === "error"; })) block.addClass("sff-error");
      else block.removeClass("sff-error");
    });
    problemBlocks = byBlock;
  }

  // ------------------------------------------------------------------------------------------------ finding blocks
  function reveal(blockId) {
    var block = blockId && workspace.getBlockById(blockId);
    if (!block) return false;
    workspace.centerOnBlock(blockId, true);
    B.common.setSelected(block);
    return true;
  }

  var cursor = {};
  /* Select the next block that uses the file called `name` (again and again to go through them all). */
  function revealFile(name) {
    var users = workspace.getAllBlocks(true).filter(function (block) {
      return block.inputList.some(function (input) {
        return input.fieldRow.some(function (field) {
          return field instanceof FieldAsset && field.getValue() === name;
        });
      });
    });
    if (!users.length) return false;
    cursor[name] = ((cursor[name] === undefined ? -1 : cursor[name]) + 1) % users.length;
    return reveal(users[cursor[name]].id);
  }

  function refreshFiles() {
    if (!workspace) return;
    workspace.getAllBlocks(false).forEach(function (block) {
      block.inputList.forEach(function (input) {
        input.fieldRow.forEach(function (field) {
          if (field instanceof FieldAsset) field.refresh();
        });
      });
    });
  }

  // ------------------------------------------------------------------------------------------------ small controls
  function resize() {
    if (workspace) B.svgResize(workspace);
  }

  function zoom(direction) {
    workspace.zoomCenter(direction);
  }

  function fit() {
    workspace.zoomToFit();
  }

  function tidy() {
    workspace.cleanUp();
  }

  function undo(redo) {
    workspace.undo(!!redo);
  }

  function canUndo() {
    return workspace ? workspace.getUndoStack().length > 0 : false;
  }

  function canRedo() {
    return workspace ? workspace.getRedoStack().length > 0 : false;
  }

  // ------------------------------------------------------------------------------------------------ start
  function init(blocksPayload) {
    payload = blocksPayload;
    lockedTypes = payload.locked || [];
    payload.categories.forEach(function (category) {
      categories[category.id] = category;
    });
    trimMessages();
    trimContextMenu();
    B.registry.register(B.registry.Type.TOOLBOX_ITEM, B.ToolboxCategory.registrationName, SffCategory, true);
    defineBlocks();
    hookDialogs();
  }

  E.blocks = {
    init: init,
    create: create,
    load: load,
    loadUndoable: loadUndoable,
    save: save,
    isEmpty: isEmpty,
    isDragging: function () {
      /* a block being carried, either one already in the workspace or one picked up from a block list */
      if (!workspace) return false;
      if (workspace.isDragging()) return true;
      var flyout = workspace.getFlyout ? workspace.getFlyout() : null;
      var listed = flyout && flyout.getWorkspace ? flyout.getWorkspace() : null;
      return !!listed && listed.isDragging();
    },
    showProblems: showProblems,
    reveal: reveal,
    revealFile: revealFile,
    refreshFiles: refreshFiles,
    resize: resize,
    zoom: zoom,
    fit: fit,
    tidy: tidy,
    undo: undo,
    canUndo: canUndo,
    canRedo: canRedo,
    makeVariable: makeVariable,
    search: search,
    addBlock: addBlock,
    setFilter: setFilter,
    filterOf: function (id) {
      return filters[id] || "";
    },
    resetFilters: resetFilters,
    closeFlyout: closeFlyout,
    selectFamily: selectFamily,
    scrollFlyoutBy: scrollFlyoutBy,
    flyoutScrollValue: flyoutScrollValue,
    wireFlyoutTouch: wireFlyoutTouch,
    flyoutShape: function () {
      var flyout = workspace && workspace.getFlyout();
      var svg = document.querySelector(".blocklyToolboxFlyout");
      if (!flyout || !svg) return null;
      var rect = svg.getBoundingClientRect();
      return { left: rect.left, top: rect.top, width: flyout.getWidth(), count: flyout.getWorkspace().getTopBlocks(false).length };
    },
    payload: function () {
      return payload;
    },
    currentFamily: currentFamily,
    workspace: function () {
      return workspace;
    },
  };

  /* The file list changed: the dropdowns on the blocks follow. */
  E.bus.on("files", refreshFiles);
})();
