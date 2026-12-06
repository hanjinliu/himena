// A (nested) list of menu items, shared by the menubar and the popup menus.
//
// Item format: {k: key, t: "c" (command) | "m" (submenu) | "s" (separator),
//               title, shortcut, tooltip, children}
// The states of the items are given by `sets` (see `menuSets`).

// Delay (ms) before a submenu opens or closes on hover, as in Qt.
const SUBMENU_HOVER_DELAY = 150;

export const MenuList = {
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
          :title="item.tooltip"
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

// Convert the state {disabled: [keys], hidden: [keys], checked: [keys]} to sets.
export function menuSets(state) {
  const s = state || {};
  return {
    disabled: new Set(s.disabled || []),
    hidden: new Set(s.hidden || []),
    checked: new Set(s.checked || []),
  };
}
