// Command palette: a search box with a list of commands (or choices).
//
// Item format: [key, text, tooltip, enabled (0 | 1)]
//
// The items are filtered, ranked and highlighted in the browser with the same rules as
// the command palette of the Qt backend. The palette opens when `token` changes, and
// closes itself when an item is chosen ("execute" event with the key) or when it is
// dismissed ("hidden" event).

const MAX_MATCHES = 80;

function matchScore(text, input) {
  const name = text.toLowerCase();
  const lower = input.toLowerCase();
  if (lower.split(" ").every((word) => name.includes(word))) return 1.0;
  if (input.length < 4 && [...lower].every((char) => name.includes(char))) return 0.7;
  return 0.0;
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Split the text into [segment, highlighted] pairs.
function highlight(text, input) {
  if (!input) return [[text, false]];
  const words = input.split(" ").filter((word) => word);
  if (words.length > 0) {
    const pattern = new RegExp(words.map(escapeRegExp).join("|"), "gi");
    const out = [];
    let last = 0;
    for (const match of text.matchAll(pattern)) {
      out.push([text.slice(last, match.index), false], [match[0], true]);
      last = match.index + match[0].length;
    }
    if (last > 0) {
      out.push([text.slice(last), false]);
      return out.filter((seg) => seg[0]);
    }
  }
  if (input.length < 4) {
    // no word-wise match: highlight the first occurrence of each character
    const lower = text.toLowerCase();
    const marks = new Set();
    for (const char of input.toLowerCase()) {
      const index = lower.indexOf(char);
      if (index >= 0) marks.add(index);
    }
    return [...text].map((char, index) => [char, marks.has(index)]);
  }
  return [[text, false]];
}

export default {
  props: {
    items: Array,
    placeholder: String,
    title: String,
    message: String,
    token: Number,
  },
  emits: ["execute", "hidden"],
  data() {
    return { visible: false, text: "", selected: 0 };
  },
  template: `
    <div v-if="visible" class="himena-command-palette">
      <div v-if="title" class="himena-command-palette-title">{{ title }}</div>
      <div v-if="message" class="himena-command-palette-message">{{ message }}</div>
      <input
        ref="input"
        v-model="text"
        class="himena-command-palette-input"
        :placeholder="placeholder"
        spellcheck="false"
        @keydown="onKey"
        @blur="close"
      />
      <div ref="list" class="himena-command-palette-list" @mousedown.prevent>
        <div
          v-for="(hit, i) in hits"
          :key="hit.item[0]"
          :class="['himena-command-palette-item', {
            'himena-selected': i === selected,
            'himena-disabled': !hit.item[3],
          }]"
          :title="hit.item[2] || null"
          @mousemove="selected = i"
          @click="execute(i)"
        ><template v-for="(seg, j) in hit.segments" :key="j"
          ><b v-if="seg[1]" class="himena-command-palette-match">{{ seg[0] }}</b
          ><template v-else>{{ seg[0] }}</template></template
        ></div>
        <div v-if="hits.length === 0" class="himena-command-palette-empty">No matches</div>
      </div>
    </div>
  `,
  computed: {
    hits() {
      const input = this.text;
      const scored = [];
      (this.items || []).forEach((item, index) => {
        let score = matchScore(item[1], input);
        if (score > 0) {
          if (item[3]) score += 10;
          scored.push({ item, score, index });
        }
      });
      scored.sort((a, b) => b.score - a.score || a.index - b.index);
      return scored.slice(0, MAX_MATCHES).map(({ item }) => ({
        item,
        segments: item[3] ? highlight(item[1], input) : [[item[1], false]],
      }));
    },
  },
  watch: {
    token() {
      this.text = "";
      this.selected = 0;
      this.visible = true;
      this.$nextTick(() => this.$refs.input && this.$refs.input.focus());
    },
    text() {
      this.selected = 0;
      this.scrollToSelected();
    },
  },
  methods: {
    onKey(e) {
      if (e.isComposing) return;
      let handled = true;
      if (e.key === "ArrowDown") this.move(1);
      else if (e.key === "ArrowUp") this.move(-1);
      else if (e.key === "PageDown") this.move(10);
      else if (e.key === "PageUp") this.move(-10);
      else if (e.key === "Enter") this.execute(this.selected);
      else if (e.key === "Escape") this.close();
      else handled = false;
      if (handled) {
        e.preventDefault();
        e.stopPropagation();
      }
    },
    move(step) {
      const n = this.hits.length;
      if (n === 0) return;
      this.selected = Math.min(n - 1, Math.max(0, this.selected + step));
      this.scrollToSelected();
    },
    scrollToSelected() {
      this.$nextTick(() => {
        const list = this.$refs.list;
        const el = list && list.children[this.selected];
        if (el) el.scrollIntoView({ block: "nearest" });
      });
    },
    execute(i) {
      const hit = this.hits[i];
      if (!hit || !hit.item[3]) return;
      this.visible = false;
      this.$emit("execute", hit.item[0]);
    },
    close() {
      if (!this.visible) return;
      this.visible = false;
      this.$emit("hidden");
    },
  },
};
