// Menubar built from a JSON tree of app-model menus.
//
// Item format: {k: key, t: "c" (command) | "m" (submenu) | "s" (separator),
//               title, shortcut, children}
// State format: {disabled: [keys], hidden: [keys], checked: [keys]}

// Delay (ms) before a submenu opens or closes on hover, as in Qt.
const SUBMENU_HOVER_DELAY = 150;

const MenuList = {
  name: "HimenaMenuList",
  props: { items: Array, sets: Object },
  emits: ["command"],
  data() {
    // key of the submenu open in this list
    return { openKey: null };
  },
  template: `
    <q-list dense class="himena-menu-list">
      <template v-for="item in items" :key="item.k">
        <q-separator v-if="item.t === 's'" class="himena-menu-separator" />
        <q-item
          v-else-if="item.t === 'm' && !sets.hidden.has(item.k)"
          clickable
          dense
          :disable="sets.disabled.has(item.k)"
          class="himena-menu-item"
          @mouseenter="onItemEnter(item)"
        >
          <q-item-section side class="himena-menu-check" />
          <q-item-section>{{ item.title }}</q-item-section>
          <q-item-section side>
            <q-icon name="keyboard_arrow_right" size="xs" />
          </q-item-section>
          <q-menu
            :model-value="openKey === item.k"
            @update:model-value="(v) => setOpen(item.k, v)"
            anchor="top end"
            self="top start"
            class="himena-menu"
            transition-show="none"
            transition-hide="none"
          >
            <himena-menu-list
              :items="item.children"
              :sets="sets"
              @command="(k) => $emit('command', k)"
            />
          </q-menu>
        </q-item>
        <q-item
          v-else-if="item.t === 'c' && !sets.hidden.has(item.k)"
          clickable
          dense
          v-close-popup="-1"
          :disable="sets.disabled.has(item.k)"
          class="himena-menu-item"
          @click="$emit('command', item.k)"
          @mouseenter="onItemEnter(item)"
        >
          <q-item-section side class="himena-menu-check">
            <q-icon v-if="sets.checked.has(item.k)" name="check" size="xs" />
          </q-item-section>
          <q-item-section>{{ item.title }}</q-item-section>
          <q-item-section v-if="item.shortcut" side class="himena-menu-shortcut">
            {{ item.shortcut }}
          </q-item-section>
        </q-item>
      </template>
    </q-list>
  `,
  beforeUnmount() {
    clearTimeout(this._hoverTimer);
  },
  methods: {
    // Hovering an item opens its submenu (or closes the open one) after a delay.
    // Leaving the item for the submenu itself does not close it.
    onItemEnter(item) {
      clearTimeout(this._hoverTimer);
      const target = item.t === "m" && !this.sets.disabled.has(item.k) ? item.k : null;
      if (target === this.openKey) return;
      this._hoverTimer = setTimeout(() => {
        this.openKey = target;
      }, SUBMENU_HOVER_DELAY);
    },
    setOpen(k, visible) {
      if (visible) {
        clearTimeout(this._hoverTimer);
        this.openKey = k;
      } else if (this.openKey === k) {
        this.openKey = null;
      }
    },
  },
};
MenuList.components = { HimenaMenuList: MenuList };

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
      const s = this.state || {};
      return {
        disabled: new Set(s.disabled || []),
        hidden: new Set(s.hidden || []),
        checked: new Set(s.checked || []),
      };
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
