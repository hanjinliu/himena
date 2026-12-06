// Tab bar of the main window.
//
// Tab format: {k: key, title}
//
// The tabs are drop targets of the windows and models dragged by `himena_drag`.

// loaded here so that `window.himenaDrag` is always available
import "himena_drag";

export default {
  props: {
    tabs: Array,
    current: Number,
  },
  emits: ["select", "close", "rename", "add"],
  data() {
    return { renaming: -1, renameText: "" };
  },
  template: `
    <div class="himena-tabbar">
      <div
        v-for="(tab, i) in tabs"
        :key="tab.k"
        :class="['himena-tab', {'himena-tab-active': i === current}]"
        :title="tab.title"
        :data-himena-tab="i"
        @click="onSelect(i)"
        @dblclick.stop="startRename(i)"
        @mousedown.middle.prevent="$emit('close', i)"
      >
        <input
          v-if="renaming === i"
          ref="renameInput"
          v-model="renameText"
          class="himena-tab-rename"
          @click.stop
          @keydown.enter.prevent="finishRename(true)"
          @keydown.esc.prevent="finishRename(false)"
          @blur="finishRename(true)"
        />
        <span v-else class="himena-tab-title">{{ tab.title }}</span>
        <span class="himena-tab-close" title="Close tab" @click.stop="$emit('close', i)">&#x2715;</span>
      </div>
      <div class="himena-tab-add" title="New tab" @click="$emit('add')">+</div>
    </div>
  `,
  methods: {
    onSelect(i) {
      if (i !== this.current) this.$emit("select", i);
    },
    startRename(i) {
      this.renaming = i;
      this.renameText = this.tabs[i].title;
      this.$nextTick(() => {
        const el = Array.isArray(this.$refs.renameInput) ? this.$refs.renameInput[0] : this.$refs.renameInput;
        if (el) {
          el.focus();
          el.select();
        }
      });
    },
    finishRename(accept) {
      const i = this.renaming;
      if (i < 0) return;
      this.renaming = -1;
      const text = this.renameText.trim();
      if (accept && text && this.tabs[i] && text !== this.tabs[i].title) {
        this.$emit("rename", [i, text]);
      }
    },
  },
};
