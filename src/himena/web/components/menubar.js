// Menubar built from a JSON tree of app-model menus.
//
// Item format: {k: key, t: "c" (command) | "m" (submenu) | "s" (separator),
//               title, shortcut, children}
// State format: {disabled: [keys], hidden: [keys], checked: [keys]}

import { MenuList, menuSets } from "himena_menulist";

const _CODE_ALIASES = {};

function normalizeCode(code) {
  if (!code) return null;
  if (/^(Control|Shift|Alt|Meta|OS)(Left|Right)?$/.test(code)) return null;
  return _CODE_ALIASES[code] || code;
}

// "Ctrl+Shift+Alt+Meta+<KeyboardEvent.code>" of a key event (null for modifiers only)
function keyString(e) {
  const code = normalizeCode(e.code);
  if (!code) return null;
  const parts = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.shiftKey) parts.push("Shift");
  if (e.altKey) parts.push("Alt");
  if (e.metaKey) parts.push("Meta");
  parts.push(code);
  return parts.join("+");
}

function consume(e) {
  e.preventDefault();
  e.stopPropagation();
}

function isEditable(target) {
  if (!target) return false;
  // an input that only receives the keys of a widget (e.g. a table not editing a cell)
  if (target.dataset && target.dataset.himenaKeys === "widget") return false;
  const tag = (target.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || target.isContentEditable;
}

// The standard editing keys of text fields (copy, paste, undo, moving the caret by
// words, ...). As in Qt, a focused text field handles them instead of the keybindings
// of the application, e.g. Ctrl+V pastes the text instead of running "From Clipboard".
const EDIT_KEYS = new Set();
for (const mod of ["Ctrl", "Meta"]) {
  for (const code of [
    "KeyA", "KeyC", "KeyV", "KeyX", "KeyY", "KeyZ", "Backspace", "Delete", "Insert",
    "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End",
  ]) {
    EDIT_KEYS.add(`${mod}+${code}`);
  }
  for (const code of [
    "KeyV", "KeyZ", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End",
  ]) {
    // keyString() puts "Shift" after "Ctrl" and before "Meta"
    EDIT_KEYS.add(mod === "Ctrl" ? `Ctrl+Shift+${code}` : `Shift+Meta+${code}`);
  }
}

export default {
  components: { HimenaMenuList: MenuList },
  props: {
    menus: Array,
    state: Object,
    keymap: Array,
  },
  // "shortcut": the keys of a keymap entry, such as "Ctrl+KeyO" or "Ctrl+KeyK Ctrl+KeyO"
  // "chord": {keys, state} where state is "pending" (waiting for the next key),
  //          "unmatched" (the keys are not in the keymap) or "cancelled"
  emits: ["command", "shortcut", "chord"],
  data() {
    // key of the open top-level menu
    return { openMenu: null };
  },
  template: `
    <div class="himena-menubar">
      <q-btn
        v-for="menu in menus"
        :key="menu.k"
        flat
        dense
        no-caps
        :label="menu.title"
        :class="['himena-menubar-button', {'himena-menubar-open': openMenu === menu.k}]"
        @mouseenter="onMenuEnter(menu.k)"
      >
        <q-menu
          :model-value="openMenu === menu.k"
          @update:model-value="(v) => setMenuOpen(menu.k, v)"
          class="himena-menu"
          transition-show="none"
          transition-hide="none"
        >
          <himena-menu-list :items="menu.children" :sets="sets" @command="onCommand" />
        </q-menu>
      </q-btn>
    </div>
  `,
  computed: {
    sets() {
      return menuSets(this.state);
    },
    keymapSet() {
      return new Set(this.keymap || []);
    },
    // keys that start a chord, e.g. "Ctrl+KeyK" of "Ctrl+KeyK Ctrl+KeyO"
    chordPrefixes() {
      const out = new Set();
      for (const keys of this.keymap || []) {
        const parts = keys.split(" ");
        for (let i = 1; i < parts.length; i++) out.add(parts.slice(0, i).join(" "));
      }
      return out;
    },
  },
  mounted() {
    // keys of the chord waiting for the next key (null if not in a chord)
    this._chord = null;
    this._onKeyDown = (e) => this.handleKey(e);
    this._onChordKeyDown = (e) => this.handleChordKey(e);
    this._cancelChord = () => this.cancelChord();
    // Bubbling phase: focused widgets (e.g. code editors) handle the keys first.
    document.addEventListener("keydown", this._onKeyDown);
    // Capture phase: the rest of a chord is not given to the focused widget.
    document.addEventListener("keydown", this._onChordKeyDown, true);
    document.addEventListener("pointerdown", this._cancelChord, true);
    window.addEventListener("blur", this._cancelChord);
  },
  unmounted() {
    document.removeEventListener("keydown", this._onKeyDown);
    document.removeEventListener("keydown", this._onChordKeyDown, true);
    document.removeEventListener("pointerdown", this._cancelChord, true);
    window.removeEventListener("blur", this._cancelChord);
  },
  methods: {
    onCommand(k) {
      this.$emit("command", k);
    },
    // As in Qt, the first menu opens on click, then hovering switches the menus.
    onMenuEnter(k) {
      if (this.openMenu !== null && this.openMenu !== k) this.openMenu = k;
    },
    setMenuOpen(k, visible) {
      if (visible) this.openMenu = k;
      else if (this.openMenu === k) this.openMenu = null;
    },
    // The first key of a shortcut (and the only one if not a chord).
    handleKey(e) {
      if (this._chord !== null || e.defaultPrevented || e.repeat) return;
      const code = normalizeCode(e.code);
      if (!code) return;
      const hasModifier = e.ctrlKey || e.altKey || e.metaKey;
      if (!hasModifier && (isEditable(e.target) || !/^F\d+$/.test(code))) return;
      const key = keyString(e);
      if (EDIT_KEYS.has(key) && isEditable(e.target)) return;
      // As in Qt, a keybinding wins over the chords starting with the same key.
      if (this.keymapSet.has(key)) {
        consume(e);
        this.$emit("shortcut", key);
      } else if (this.chordPrefixes.has(key)) {
        consume(e);
        this.setChord(key);
      }
    },
    // The next key of a chord. Any key (except modifiers) is consumed, and finishes
    // the chord unless it continues a longer one.
    handleChordKey(e) {
      if (this._chord === null) return;
      const key = keyString(e);
      if (!key) return;
      consume(e);
      if (e.repeat) return;  // the first key is held down
      if (key === "Escape") return this.cancelChord();
      const keys = this._chord + " " + key;
      if (this.keymapSet.has(keys)) {
        this._chord = null;
        this.$emit("shortcut", keys);
      } else if (this.chordPrefixes.has(keys)) {
        this.setChord(keys);
      } else {
        this._chord = null;
        this.$emit("chord", { keys, state: "unmatched" });
      }
    },
    setChord(keys) {
      this._chord = keys;
      this.$emit("chord", { keys, state: "pending" });
    },
    cancelChord() {
      if (this._chord === null) return;
      const keys = this._chord;
      this._chord = null;
      this.$emit("chord", { keys, state: "cancelled" });
    },
  },
};
