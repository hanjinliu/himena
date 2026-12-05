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

function isEditable(target) {
  if (!target) return false;
  // an input that only receives the keys of a widget (e.g. a table not editing a cell)
  if (target.dataset && target.dataset.himenaKeys === "widget") return false;
  const tag = (target.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || target.isContentEditable;
}

export default {
  components: { HimenaMenuList: MenuList },
  props: {
    menus: Array,
    state: Object,
    keymap: Array,
  },
  emits: ["command", "shortcut"],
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
  },
  mounted() {
    this._onKeyDown = (e) => this.handleKey(e);
    // Bubbling phase: focused widgets (e.g. code editors) handle the keys first.
    document.addEventListener("keydown", this._onKeyDown);
  },
  unmounted() {
    document.removeEventListener("keydown", this._onKeyDown);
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
    handleKey(e) {
      if (e.defaultPrevented || e.repeat) return;
      const code = normalizeCode(e.code);
      if (!code) return;
      const hasModifier = e.ctrlKey || e.altKey || e.metaKey;
      if (!hasModifier && (isEditable(e.target) || !/^F\d+$/.test(code))) return;
      const parts = [];
      if (e.ctrlKey) parts.push("Ctrl");
      if (e.shiftKey) parts.push("Shift");
      if (e.altKey) parts.push("Alt");
      if (e.metaKey) parts.push("Meta");
      parts.push(code);
      const key = parts.join("+");
      if (this.keymapSet.has(key)) {
        e.preventDefault();
        e.stopPropagation();
        this.$emit("shortcut", key);
      }
    },
  },
};
