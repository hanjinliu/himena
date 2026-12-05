// Toolbar built from a flat JSON list of app-model menu items.
//
// Item format: {k: key, t: "c" | "s", title, tooltip, icon (data URI or null)}
// State format: {disabled: [keys], hidden: [keys], checked: [keys]}

export default {
  props: {
    items: Array,
    state: Object,
  },
  emits: ["command"],
  template: `
    <div class="himena-toolbar">
      <template v-for="item in items" :key="item.k">
        <q-separator v-if="item.t === 's'" vertical class="himena-toolbar-separator" />
        <q-btn
          v-else-if="!sets.hidden.has(item.k)"
          flat
          dense
          no-caps
          :disable="sets.disabled.has(item.k)"
          :class="['himena-toolbar-button', {'himena-checked': sets.checked.has(item.k)}]"
          @click="$emit('command', item.k)"
        >
          <span
            v-if="item.icon"
            class="himena-toolbar-icon"
            :style="{maskImage: 'url(' + item.icon + ')', webkitMaskImage: 'url(' + item.icon + ')'}"
          ></span>
          <span v-else class="himena-toolbar-text">{{ item.title }}</span>
          <q-tooltip :delay="600">{{ item.tooltip || item.title }}</q-tooltip>
        </q-btn>
      </template>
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
  },
};
