// File dialog that browses the file system of the server.
//
// Entry format: [name, isDir (0 | 1), size (-1 for folders), mtime (seconds)]

function formatSize(size) {
  if (size < 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = size;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return (i === 0 ? value : value.toFixed(1)) + " " + units[i];
}

function formatTime(seconds) {
  if (!seconds) return "";
  const d = new Date(seconds * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}`
  );
}

export default {
  props: {
    mode: String, // "r" | "rm" | "w" | "d"
    caption: String,
    acceptLabel: String,
    path: String,
    parent: String,
    entries: Array,
    filters: Array,
    filter: Number,
    filename: String,
    places: Array,
    error: String,
    confirm: String,
  },
  emits: ["navigate", "filter", "accept", "cancel", "confirm"],
  data() {
    return { pathText: this.path, name: this.filename || "", selected: [], anchor: -1 };
  },
  template: `
    <div class="himena-file-dialog" @keydown="onDialogKey">
      <div class="himena-dialog-titlebar">
        <span class="himena-dialog-title">{{ caption }}</span>
        <q-btn
          flat
          dense
          round
          size="sm"
          icon="close"
          title="Close"
          class="himena-dialog-close"
          @click="$emit('cancel')"
        />
      </div>
      <div class="himena-file-dialog-pathbar">
        <button class="himena-file-dialog-tool" title="Up" :disabled="!parent" @click="goUp">
          <svg viewBox="0 0 16 16"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" /></svg>
        </button>
        <input
          v-model="pathText"
          class="himena-file-dialog-path"
          spellcheck="false"
          @keydown.enter.prevent="$emit('navigate', {path: pathText})"
        />
        <button class="himena-file-dialog-tool" title="Reload" @click="$emit('navigate', {path: path})">
          <svg viewBox="0 0 16 16"><path d="M13 8a5 5 0 1 1-1.5-3.5M13 2.5V5h-2.5" /></svg>
        </button>
      </div>
      <div class="himena-file-dialog-body">
        <div class="himena-file-dialog-places">
          <div
            v-for="place in places"
            :key="place.path"
            :class="['himena-file-dialog-place', {'himena-active': place.path === path}]"
            :title="place.path"
            @click="$emit('navigate', {path: place.path})"
          >{{ place.label }}</div>
        </div>
        <div ref="list" class="himena-file-dialog-list" tabindex="0" @keydown="onListKey">
          <div class="himena-file-dialog-row himena-file-dialog-header">
            <span class="himena-file-dialog-name">Name</span>
            <span class="himena-file-dialog-size">Size</span>
            <span class="himena-file-dialog-time">Modified</span>
          </div>
          <div
            v-for="(entry, i) in entries"
            :key="entry[0]"
            :class="['himena-file-dialog-row', {'himena-selected': selected.includes(i)}]"
            @mousedown="onRowClick(i, $event)"
            @dblclick="onRowDoubleClick(i)"
          >
            <span class="himena-file-dialog-name" :title="entry[0]">
              <svg v-if="entry[1]" viewBox="0 0 16 16" class="himena-file-dialog-icon himena-folder">
                <path d="M1.5 3.5h4.5l1.5 1.5h7v8h-13z" />
              </svg>
              <svg v-else viewBox="0 0 16 16" class="himena-file-dialog-icon">
                <path d="M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3" />
              </svg>
              {{ entry[0] }}
            </span>
            <span class="himena-file-dialog-size">{{ formatSize(entry[2]) }}</span>
            <span class="himena-file-dialog-time">{{ formatTime(entry[3]) }}</span>
          </div>
          <div v-if="entries.length === 0" class="himena-file-dialog-empty">This folder is empty.</div>
        </div>
      </div>
      <div v-if="confirm" class="himena-file-dialog-message">
        <span>{{ confirm }}</span>
        <button class="himena-file-dialog-button himena-primary" @click="$emit('confirm', true)">Replace</button>
        <button class="himena-file-dialog-button" @click="$emit('confirm', false)">Cancel</button>
      </div>
      <div v-else-if="error" class="himena-file-dialog-message himena-error">{{ error }}</div>
      <div class="himena-file-dialog-footer">
        <span>{{ mode === 'd' ? 'Folder:' : 'File name:' }}</span>
        <input
          ref="nameInput"
          v-model="name"
          class="himena-file-dialog-filename"
          spellcheck="false"
          @input="selected = []"
          @keydown.enter.prevent="accept"
        />
        <select
          v-if="mode !== 'd'"
          class="himena-file-dialog-filter"
          :value="filter"
          @change="$emit('filter', Number($event.target.value))"
        >
          <option v-for="(label, i) in filters" :key="i" :value="i">{{ label }}</option>
        </select>
      </div>
      <div class="himena-file-dialog-footer himena-file-dialog-buttons">
        <button class="himena-file-dialog-button himena-primary" @click="accept">{{ acceptLabel }}</button>
        <button class="himena-file-dialog-button" @click="$emit('cancel')">Cancel</button>
      </div>
    </div>
  `,
  watch: {
    path(value) {
      this.pathText = value;
      this.selected = [];
      this.anchor = -1;
      if (this.mode === "d") this.name = "";
      this.$nextTick(() => {
        if (this.$refs.list) this.$refs.list.scrollTop = 0;
      });
    },
    filename(value) {
      this.name = value || "";
    },
  },
  mounted() {
    this.$nextTick(() => {
      const target = this.mode === "w" ? this.$refs.nameInput : this.$refs.list;
      if (target) target.focus();
    });
  },
  methods: {
    formatSize,
    formatTime,
    goUp() {
      if (this.parent) this.$emit("navigate", { path: this.parent });
    },
    onRowClick(i, e) {
      if (e.button !== 0) return;
      if (this.mode === "rm" && (e.ctrlKey || e.metaKey)) {
        const at = this.selected.indexOf(i);
        if (at >= 0) this.selected.splice(at, 1);
        else this.selected.push(i);
        this.anchor = i;
      } else if (this.mode === "rm" && e.shiftKey && this.anchor >= 0) {
        const lo = Math.min(this.anchor, i);
        const hi = Math.max(this.anchor, i);
        this.selected = [];
        for (let j = lo; j <= hi; j++) this.selected.push(j);
      } else {
        this.selected = [i];
        this.anchor = i;
      }
      this.updateName();
    },
    onRowDoubleClick(i) {
      const entry = this.entries[i];
      if (!entry) return;
      if (entry[1]) {
        this.$emit("navigate", { name: entry[0] });
      } else if (this.mode !== "d") {
        this.selected = [i];
        this.updateName();
        this.accept();
      }
    },
    updateName() {
      // Folders are opened rather than chosen, except in the folder mode.
      const chosen = this.selected
        .map((i) => this.entries[i])
        .filter((e) => e && (this.mode === "d" ? e[1] : !e[1]));
      if (chosen.length === 0) return;
      if (chosen.length === 1) this.name = chosen[0][0];
      else this.name = chosen.map((e) => `"${e[0]}"`).join(" ");
    },
    selectedFolder() {
      if (this.selected.length !== 1) return null;
      const entry = this.entries[this.selected[0]];
      return entry && entry[1] ? entry[0] : null;
    },
    accept() {
      // As in desktop applications, "Open" on a selected folder opens the folder.
      const folder = this.selectedFolder();
      if (folder !== null && this.mode !== "d") {
        this.$emit("navigate", { name: folder });
        return;
      }
      this.$emit("accept", this.name);
    },
    onListKey(e) {
      const n = this.entries.length;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (n === 0) return;
        const last = this.selected.length ? this.selected[this.selected.length - 1] : -1;
        const next = e.key === "ArrowDown" ? Math.min(last + 1, n - 1) : Math.max(last - 1, 0);
        this.selected = [next];
        this.anchor = next;
        this.updateName();
        const row = this.$refs.list.children[next + 1];
        if (row) row.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        e.preventDefault();
        this.accept();
      } else if (e.key === "Backspace") {
        e.preventDefault();
        this.goUp();
      }
    },
    onDialogKey(e) {
      // Do not let the shortcuts of the main window run while the dialog is open.
      if (e.key !== "Escape") e.stopPropagation();
    },
  },
};
