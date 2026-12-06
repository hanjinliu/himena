// A virtual-scrolling table whose cell texts are fetched from the server on demand.
//
// Only the visible cells are rendered. When cells that are not cached become visible,
// the component emits "fetch" and the server answers by calling `setBlock`. The server
// increments the `version` prop when the data changes; then the cache is refreshed.
//
// The selection is owned by this component while the user interacts with it, and is
// reported to the server by the "selection" event. The server can set it by updating
// the `selection` prop (its `n` must change).
//
// The keyboard focus is always in a text input placed on the current cell. It is
// transparent until a character is typed (or an IME starts composing), so that typing
// starts editing the cell directly, like spreadsheet applications.

const STYLE_ID = "himena-table-style";
const HEADER_HEIGHT = 20;
const MAX_SCROLL_SIZE = 8000000; // larger tables are scrolled with a scale factor
const OVERSCAN_ROWS = 20;
const OVERSCAN_COLUMNS = 4;
const MIN_COLUMN_WIDTH = 16;
const KEY_SCALE = 2097152; // 2 ** 21, key of a cell is r * KEY_SCALE + c
const MAX_CACHE_SIZE = 200000;

const CSS = `
.himena-table {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  outline: none;
  font-size: 13px;
  color: var(--himena-foreground);
  background-color: var(--himena-background);
  user-select: none;
  --himena-grid-line: color-mix(in srgb, var(--himena-foreground) 14%, transparent);
}
.himena-table.himena-monospace { font-family: monospace; font-size: 12px; }
.himena-table-scroller { position: absolute; inset: 0; overflow: auto; }
.himena-table-content { position: relative; }
.himena-table-colheader {
  position: sticky; top: 0; z-index: 3; display: flex;
  background-color: var(--himena-background-dim);
}
.himena-table-corner {
  position: sticky; left: 0; z-index: 4; flex: none;
  background-color: var(--himena-background-dim);
  border-right: 1px solid var(--himena-grid-line);
  border-bottom: 1px solid var(--himena-grid-line);
  box-sizing: border-box;
}
.himena-table-rowheader {
  position: sticky; left: 0; z-index: 2;
  background-color: var(--himena-background-dim);
}
.himena-table-body { position: absolute; z-index: 1; overflow: hidden; }
.himena-table-hcell, .himena-table-vcell, .himena-table-cell {
  position: absolute; box-sizing: border-box; overflow: hidden;
  white-space: pre; text-overflow: ellipsis;
}
.himena-table-hcell, .himena-table-vcell {
  border-right: 1px solid var(--himena-grid-line);
  border-bottom: 1px solid var(--himena-grid-line);
  text-align: center; font-size: 12px; opacity: 0.85; cursor: default;
}
.himena-table-hcell { padding: 0 6px; }
.himena-table-vcell { padding: 0 4px; text-align: right; }
.himena-table-hcell.himena-selected, .himena-table-vcell.himena-selected {
  background-color: var(--himena-highlight-dim); opacity: 1;
}
.himena-table-resizer {
  position: absolute; top: 0; right: -3px; width: 6px; height: 100%;
  cursor: col-resize; z-index: 1;
}
.himena-table-cell {
  padding: 0 4px;
  border-right: 1px solid var(--himena-grid-line);
  border-bottom: 1px solid var(--himena-grid-line);
}
.himena-table-cell.himena-right { text-align: right; }
.himena-table-selection {
  position: absolute; box-sizing: border-box; pointer-events: none;
  border: 1px solid var(--himena-highlight-strong);
  background-color: color-mix(in srgb, var(--himena-highlight) 35%, transparent);
}
.himena-table:focus-within .himena-table-selection.himena-last { border-width: 2px; }
.himena-table-current {
  position: absolute; box-sizing: border-box; pointer-events: none;
  border: 2px solid var(--himena-base-color);
}
.himena-table-editor {
  position: absolute; box-sizing: border-box; z-index: 2; margin: 0;
  padding: 0 3px; font: inherit; outline: none;
  color: var(--himena-foreground); background-color: var(--himena-background);
  border: 2px solid var(--himena-base-color);
}
.himena-table-editor.himena-idle {
  opacity: 0; z-index: 0; pointer-events: none; caret-color: transparent;
}
.himena-table-menu {
  position: fixed; z-index: 9000; min-width: 160px; padding: 4px 0;
  font-size: 13px; border-radius: 6px;
  color: var(--himena-foreground); background-color: var(--himena-background);
  border: 1px solid var(--himena-foreground-dim);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
}
.himena-table-menu-item { padding: 3px 16px; cursor: default; white-space: nowrap; }
.himena-table-menu-item:hover { background-color: var(--himena-highlight-dim); }
.himena-table-menu-item.himena-disabled { opacity: 0.45; pointer-events: none; }
.himena-table-menu-separator {
  height: 1px; margin: 4px 0; background-color: var(--himena-foreground-dim);
}
.himena-selection-range { width: 110px; font-size: 12px; }
.himena-selection-range .q-field__control,
.himena-selection-range .q-field__native { min-height: 24px; height: 24px; color: var(--himena-foreground); }
.himena-array-slice-row {
  flex: none; display: flex; align-items: center; justify-content: flex-end;
  gap: 6px; padding: 2px 6px; font-size: 12px;
}
.himena-array-slice { width: 64px; }
.himena-array-slice .q-field__control,
.himena-array-slice .q-field__native { min-height: 24px; height: 24px; color: var(--himena-foreground); }
`;

// `e.code` of a letter key, from `e.key` if the event has no code (synthetic events)
function keyCode(e) {
  if (e.code) return e.code;
  return e.key && e.key.length === 1 && /[a-z]/i.test(e.key) ? "Key" + e.key.toUpperCase() : "";
}

function injectStyle() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = CSS;
  document.head.appendChild(style);
}

function alphabetLabel(index) {
  let label = "";
  let n = index + 1;
  while (n > 0) {
    const m = (n - 1) % 26;
    label = String.fromCharCode(65 + m) + label;
    n = Math.floor((n - 1) / 26);
  }
  return label;
}

// index i such that xs[i] <= x < xs[i + 1]
function bisect(xs, x, n) {
  let lo = 0;
  let hi = n;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (xs[mid + 1] <= x) lo = mid + 1;
    else hi = mid;
  }
  return Math.min(lo, Math.max(n - 1, 0));
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function rangeOf(a, b) {
  return [Math.min(a[0], b[0]), Math.max(a[0], b[0]) + 1, Math.min(a[1], b[1]), Math.max(a[1], b[1]) + 1];
}

export default {
  props: {
    shape: Array, // [rows, columns] of the grid
    dataShape: Array, // [rows, columns] of the data; cells outside are empty
    rowHeight: Number,
    colWidth: Number,
    colWidths: Object, // {column: width} that overrides `colWidth`
    colLabels: Array, // null for numbers
    rowLabels: Array, // null for numbers
    colTooltips: Array,
    colHeader: { type: Boolean, default: true }, // whether to show the column header
    labelFormat: String, // "zero" | "one" | "alpha" (column labels without `colLabels`)
    align: [String, Array], // "left" | "right", or "l" | "r" for each column
    monospace: Boolean,
    editable: Boolean,
    version: Number,
    selection: Object, // {ranges: [[r0, r1, c0, c1], ...], current: [r, c], n}
    menu: Array, // [{k, title, enabled}, {t: "s"}, ...]
    sort: Array, // [column, ascending] or null
  },
  emits: ["fetch", "selection", "edit", "command", "paste", "resize", "autofit"],
  data() {
    return {
      scrollTop: 0,
      scrollLeft: 0,
      viewW: 0,
      viewH: 0,
      tick: 0,
      ranges: [],
      current: [0, 0],
      anchor: [0, 0],
      localWidths: { ...(this.colWidths || {}) },
      editing: null, // {r, c, original, mode}; mode is "enter" (typed) or "edit" (F2)
      inputText: "", // text of the input (empty while not editing)
      menuPos: null, // [x, y]
    };
  },
  template: `
    <div
      ref="root"
      :class="['himena-table', {'himena-monospace': monospace}]"
      @mousedown.middle.prevent="startPan"
      @paste="onPaste"
      @contextmenu.prevent
    >
      <div ref="scroller" class="himena-table-scroller" @scroll="onScroll">
        <div class="himena-table-content" :style="{width: contentW + 'px', height: contentH + 'px'}">
          <div v-if="colHeader" class="himena-table-colheader" :style="{height: headerH + 'px', width: contentW + 'px'}">
            <div
              class="himena-table-corner"
              :style="{width: rowHeaderW + 'px', height: headerH + 'px'}"
              title="Select all"
              @mousedown.prevent="selectAll"
            ></div>
            <div
              v-for="h in colHeaderCells"
              :key="h.c"
              :class="['himena-table-hcell', {'himena-selected': h.selected}]"
              :style="{left: h.x + 'px', width: h.w + 'px', height: headerH + 'px', lineHeight: headerH + 'px'}"
              :title="h.tooltip"
              @mousedown.prevent="onHeaderDown($event, 'col', h.c)"
            >{{ h.label }}<div
                class="himena-table-resizer"
                @mousedown.stop.prevent="startResize($event, h.c)"
                @dblclick.stop="$emit('autofit', h.c)"
              ></div>
            </div>
          </div>
          <div class="himena-table-rowheader" :style="{width: rowHeaderW + 'px', height: bodyH + 'px'}">
            <div
              v-for="h in rowHeaderCells"
              :key="h.r"
              :class="['himena-table-vcell', {'himena-selected': h.selected}]"
              :style="{top: h.y + 'px', width: rowHeaderW + 'px', height: rowHeight + 'px', lineHeight: rowHeight + 'px'}"
              :title="h.label"
              @mousedown.prevent="onHeaderDown($event, 'row', h.r)"
            >{{ h.label }}</div>
          </div>
          <div
            class="himena-table-body"
            :style="{left: rowHeaderW + 'px', top: headerH + 'px', width: bodyW + 'px', height: bodyH + 'px'}"
            @mousedown="onBodyDown"
            @dblclick="onBodyDoubleClick"
            @contextmenu.prevent="onContextMenu"
          >
            <div
              v-for="cell in cells"
              :key="cell.k"
              :class="['himena-table-cell', {'himena-right': cell.right}]"
              :style="{left: cell.x + 'px', top: cell.y + 'px', width: cell.w + 'px', height: rowHeight + 'px', lineHeight: (rowHeight - 1) + 'px'}"
              :title="cell.text"
            >{{ cell.text }}</div>
            <div
              v-for="(box, i) in selectionBoxes"
              :key="'s' + i"
              :class="['himena-table-selection', {'himena-last': box.last}]"
              :style="box.style"
            ></div>
            <div v-if="currentBox" class="himena-table-current" :style="currentBox"></div>
            <input
              ref="editor"
              v-model="inputText"
              :class="['himena-table-editor', {'himena-idle': !editing}]"
              :style="editorStyle"
              :readonly="!editable"
              :data-himena-keys="editing ? null : 'widget'"
              spellcheck="false"
              autocomplete="off"
              @keydown="onInputKeyDown"
              @input="onInput"
              @compositionstart="onCompositionStart"
              @blur="onInputBlur"
              @mousedown.stop
            />
          </div>
        </div>
      </div>
      <Teleport to="body">
        <div
          v-if="menuPos"
          ref="menu"
          class="himena-table-menu"
          :style="{left: menuPos[0] + 'px', top: menuPos[1] + 'px'}"
          @mousedown.stop
          @contextmenu.prevent
        >
          <template v-for="(item, i) in (menu || [])" :key="i">
            <div v-if="item.t === 's'" class="himena-table-menu-separator"></div>
            <div
              v-else
              :class="['himena-table-menu-item', {'himena-disabled': item.enabled === false}]"
              @click="onMenuClick(item.k)"
            >{{ item.title }}</div>
          </template>
        </div>
      </Teleport>
    </div>
  `,
  computed: {
    nRows() {
      return this.shape ? this.shape[0] : 0;
    },
    nCols() {
      return this.shape ? this.shape[1] : 0;
    },
    headerH() {
      return this.colHeader ? HEADER_HEIGHT : 0;
    },
    rowHeaderW() {
      if (this.rowLabels) {
        const longest = this.rowLabels.reduce((n, s) => Math.max(n, s.length), 0);
        return clamp(longest * 7 + 14, 32, 200);
      }
      const digits = String(Math.max(this.nRows - 1, 0)).length;
      return Math.max(32, digits * 8 + 12);
    },
    colX() {
      const n = this.nCols;
      const xs = new Float64Array(n + 1);
      const widths = this.localWidths;
      const w0 = this.colWidth || 75;
      for (let c = 0; c < n; c++) {
        const w = widths[c];
        xs[c + 1] = xs[c] + (w === undefined ? w0 : w);
      }
      return xs;
    },
    totalW() {
      return this.colX[this.nCols];
    },
    totalH() {
      return this.nRows * this.rowHeight;
    },
    // size of the scroll area of the body (smaller than the total size if scaled)
    bodyW() {
      return Math.min(this.totalW, MAX_SCROLL_SIZE);
    },
    bodyH() {
      return Math.min(this.totalH, MAX_SCROLL_SIZE);
    },
    contentW() {
      return this.rowHeaderW + this.bodyW;
    },
    contentH() {
      return this.headerH + this.bodyH;
    },
    // position of the top-left corner of the viewport in the total table
    offsetX() {
      return this.scrollLeft * this.scale(this.totalW, this.bodyW, this.viewW);
    },
    offsetY() {
      return this.scrollTop * this.scale(this.totalH, this.bodyH, this.viewH);
    },
    // shift to convert the total table coordinates to the body coordinates
    shiftX() {
      return this.offsetX - this.scrollLeft;
    },
    shiftY() {
      return this.offsetY - this.scrollTop;
    },
    visible() {
      const rh = this.rowHeight;
      const r0 = clamp(Math.floor(this.offsetY / rh), 0, this.nRows);
      const r1 = clamp(Math.ceil((this.offsetY + this.viewH) / rh), r0, this.nRows);
      if (this.nCols === 0) return { r0, r1, c0: 0, c1: 0 };
      const c0 = bisect(this.colX, this.offsetX, this.nCols);
      let c1 = c0;
      const right = this.offsetX + this.viewW;
      while (c1 < this.nCols && this.colX[c1] < right) c1++;
      return { r0, r1, c0, c1 };
    },
    cells() {
      this.tick; // eslint-disable-line no-unused-expressions
      const { r0, r1, c0, c1 } = this.visible;
      const out = [];
      const rh = this.rowHeight;
      for (let r = r0; r < r1; r++) {
        const y = r * rh - this.shiftY;
        for (let c = c0; c < c1; c++) {
          out.push({
            k: r * KEY_SCALE + c,
            x: this.colX[c] - this.shiftX,
            y,
            w: this.colX[c + 1] - this.colX[c],
            text: this.cellText(r, c),
            right: this.alignRight(c),
          });
        }
      }
      return out;
    },
    colHeaderCells() {
      const { c0, c1 } = this.visible;
      const out = [];
      const selected = this.selectedSet(2);
      for (let c = c0; c < c1; c++) {
        let label = this.colLabels && c < this.colLabels.length ? this.colLabels[c] : this.numberLabel(c);
        if (this.sort && this.sort[0] === c) label += this.sort[1] ? " ▲" : " ▼";
        out.push({
          c,
          x: this.rowHeaderW + this.colX[c] - this.shiftX,
          w: this.colX[c + 1] - this.colX[c],
          label,
          tooltip: this.colTooltips && c < this.colTooltips.length ? this.colTooltips[c] : label,
          selected: selected(c),
        });
      }
      return out;
    },
    rowHeaderCells() {
      const { r0, r1 } = this.visible;
      const out = [];
      const selected = this.selectedSet(0);
      for (let r = r0; r < r1; r++) {
        const label = this.rowLabels && r < this.rowLabels.length ? this.rowLabels[r] : String(r);
        out.push({ r, y: r * this.rowHeight - this.shiftY, label, selected: selected(r) });
      }
      return out;
    },
    selectionBoxes() {
      const { r0, r1, c0, c1 } = this.visible;
      const out = [];
      const n = this.ranges.length;
      this.ranges.forEach((rng, i) => {
        // clip to the visible area (with margins) to avoid huge elements
        const rr0 = Math.max(rng[0], r0 - 1);
        const rr1 = Math.min(rng[1], r1 + 1);
        const cc0 = Math.max(rng[2], c0 - 1);
        const cc1 = Math.min(rng[3], c1 + 1);
        if (rr0 >= rr1 || cc0 >= cc1) return;
        const single = rng[1] - rng[0] === 1 && rng[3] - rng[2] === 1;
        if (single && n === 1) return; // only the current cell is shown
        out.push({
          last: i === n - 1,
          style: this.rectStyle(rr0, rr1, cc0, cc1),
        });
      });
      return out;
    },
    currentBox() {
      const [r, c] = this.current;
      if (r < 0 || c < 0 || r >= this.nRows || c >= this.nCols) return null;
      return this.rectStyle(r, r + 1, c, c + 1);
    },
    editorStyle() {
      // on the cell being edited, or on the current cell while not editing
      const [r, c] = this.editing ? [this.editing.r, this.editing.c] : this.current;
      if (r < 0 || c < 0 || r >= this.nRows || c >= this.nCols) {
        return { left: "0px", top: "0px", width: "1px", height: "1px" };
      }
      return this.rectStyle(r, r + 1, c, c + 1);
    },
  },
  watch: {
    version() {
      this._stale = this._cache;
      this._cache = new Map();
      this._pending = null;
      this.tick++;
      this.$nextTick(() => this.ensureData());
    },
    selection(sel) {
      // Every update of the element sends all the props again. Only a selection set
      // by the server (with a new counter) is applied; others are just echoes of what
      // the browser reported, possibly older than the current selection.
      if (sel && sel.n !== this._selN) this.applySelection(sel);
    },
    colWidths(value) {
      this.localWidths = { ...(value || {}) };
    },
    shape() {
      this.$nextTick(() => this.ensureData());
    },
    dataShape() {
      this.$nextTick(() => this.ensureData());
    },
  },
  created() {
    this._cache = new Map();
    this._stale = null;
    this._pending = null;
    this._emitTimer = null;
    this._drag = null;
    this._selN = null;
  },
  mounted() {
    injectStyle();
    this.applySelection(this.selection);
    this._resizeObserver = new ResizeObserver(() => this.updateViewSize());
    this._resizeObserver.observe(this.$refs.scroller);
    this.updateViewSize();
    this._onWindowMouseDown = (e) => {
      if (this.menuPos && !(this.$refs.menu && this.$refs.menu.contains(e.target))) this.menuPos = null;
    };
    window.addEventListener("mousedown", this._onWindowMouseDown, true);
  },
  unmounted() {
    if (this._resizeObserver) this._resizeObserver.disconnect();
    window.removeEventListener("mousedown", this._onWindowMouseDown, true);
    this.endDrag();
    clearTimeout(this._emitTimer);
  },
  methods: {
    // ------------------------------------------------------------------ geometry
    scale(total, body, view) {
      if (total <= body) return 1;
      return Math.max(total - view, 1) / Math.max(body - view, 1);
    },
    updateViewSize() {
      const sc = this.$refs.scroller;
      if (!sc) return;
      this.viewW = Math.max(sc.clientWidth - this.rowHeaderW, 0);
      this.viewH = Math.max(sc.clientHeight - this.headerH, 0);
      this.ensureData();
    },
    onScroll() {
      const sc = this.$refs.scroller;
      this.scrollTop = sc.scrollTop;
      this.scrollLeft = sc.scrollLeft;
      if (this.menuPos) this.menuPos = null;
      this.ensureData();
    },
    rectStyle(r0, r1, c0, c1) {
      const rh = this.rowHeight;
      return {
        left: this.colX[c0] - this.shiftX + "px",
        top: r0 * rh - this.shiftY + "px",
        width: this.colX[c1] - this.colX[c0] + "px",
        height: (r1 - r0) * rh + "px",
      };
    },
    // cell at the client coordinates (clamped to the grid)
    cellAt(clientX, clientY) {
      const rect = this.$refs.scroller.getBoundingClientRect();
      const x = clientX - rect.left - this.rowHeaderW + this.offsetX;
      const y = clientY - rect.top - this.headerH + this.offsetY;
      const r = clamp(Math.floor(y / this.rowHeight), 0, Math.max(this.nRows - 1, 0));
      const c = this.nCols > 0 ? bisect(this.colX, Math.max(x, 0), this.nCols) : 0;
      return [r, c];
    },
    scrollToCell(r, c) {
      const sc = this.$refs.scroller;
      const rh = this.rowHeight;
      const sy = this.scale(this.totalH, this.bodyH, this.viewH);
      const sx = this.scale(this.totalW, this.bodyW, this.viewW);
      const top = r * rh;
      if (top < this.offsetY) sc.scrollTop = top / sy;
      else if (top + rh > this.offsetY + this.viewH) sc.scrollTop = (top + rh - this.viewH) / sy;
      if (c < this.nCols) {
        const left = this.colX[c];
        const right = this.colX[c + 1];
        if (left < this.offsetX) sc.scrollLeft = left / sx;
        else if (right > this.offsetX + this.viewW) sc.scrollLeft = (right - this.viewW) / sx;
      }
    },
    numberLabel(c) {
      if (this.labelFormat === "alpha") return alphabetLabel(c);
      if (this.labelFormat === "one") return String(c + 1);
      return String(c);
    },
    alignRight(c) {
      const a = this.align;
      if (Array.isArray(a)) return a[c] === "r";
      return a === "right";
    },
    selectedSet(axis) {
      // returns a function that tells if the row (axis=0) or column (axis=2) is selected
      const spans = this.ranges.map((rng) => [rng[axis], rng[axis + 1]]);
      return (i) => spans.some(([a, b]) => a <= i && i < b);
    },
    // ---------------------------------------------------------------------- data
    cellText(r, c) {
      const key = r * KEY_SCALE + c;
      let text = this._cache.get(key);
      if (text === undefined && this._stale) text = this._stale.get(key);
      return text === undefined ? "" : text;
    },
    isCovered(r0, r1, c0, c1) {
      for (let r = r0; r < r1; r++) {
        for (let c = c0; c < c1; c++) {
          if (!this._cache.has(r * KEY_SCALE + c)) return false;
        }
      }
      return true;
    },
    ensureData() {
      if (!this.dataShape) return;
      const [nr, nc] = this.dataShape;
      const { r0, r1, c0, c1 } = this.visible;
      const rr1 = Math.min(r1, nr);
      const cc1 = Math.min(c1, nc);
      if (r0 >= rr1 || c0 >= cc1) return;
      if (this.isCovered(r0, rr1, c0, cc1)) return;
      const p = this._pending;
      if (p && p.v === this.version && p.r0 <= r0 && rr1 <= p.r1 && p.c0 <= c0 && cc1 <= p.c1) {
        if (Date.now() - p.t < 3000) return;
      }
      const req = {
        v: this.version,
        r0: Math.max(r0 - OVERSCAN_ROWS, 0),
        r1: Math.min(rr1 + OVERSCAN_ROWS, nr),
        c0: Math.max(c0 - OVERSCAN_COLUMNS, 0),
        c1: Math.min(cc1 + OVERSCAN_COLUMNS, nc),
      };
      this._pending = { ...req, t: Date.now() };
      this.$emit("fetch", req);
    },
    // called by the server
    setBlock(block) {
      if (block.v !== this.version) return;
      if (this._cache.size > MAX_CACHE_SIZE) this._cache = new Map();
      const { r0, c0, cells } = block;
      for (let i = 0; i < cells.length; i++) {
        const row = cells[i];
        const base = (r0 + i) * KEY_SCALE + c0;
        for (let j = 0; j < row.length; j++) this._cache.set(base + j, row[j]);
      }
      this._stale = null;
      this._pending = null;
      this.tick++;
      this.$nextTick(() => this.ensureData());
    },
    // ----------------------------------------------------------------- selection
    applySelection(sel) {
      if (!sel) return;
      this._selN = sel.n;
      this.ranges = (sel.ranges || []).map((r) => r.slice());
      if (sel.current) {
        this.current = sel.current.slice();
        this.anchor = sel.current.slice();
      }
    },
    emitSelection() {
      clearTimeout(this._emitTimer);
      this._emitTimer = setTimeout(() => {
        this.$emit("selection", { ranges: this.ranges, current: this.current });
      }, 30);
    },
    setSingle(r, c) {
      this.current = [r, c];
      this.anchor = [r, c];
      this.ranges = [[r, r + 1, c, c + 1]];
    },
    extendTo(r, c) {
      this.current = [r, c];
      const rng = rangeOf(this.anchor, this.current);
      if (this.ranges.length === 0) this.ranges.push(rng);
      else this.ranges.splice(this.ranges.length - 1, 1, rng);
    },
    selectAll() {
      if (this.nRows === 0 || this.nCols === 0) return;
      this.focusInput();
      this.ranges = [[0, this.nRows, 0, this.nCols]];
      this.emitSelection();
    },
    move(dr, dc, extend) {
      if (this.nRows === 0 || this.nCols === 0) return;
      const r = clamp(this.current[0] + dr, 0, this.nRows - 1);
      const c = clamp(this.current[1] + dc, 0, this.nCols - 1);
      if (extend) this.extendTo(r, c);
      else this.setSingle(r, c);
      this.scrollToCell(r, c);
      this.emitSelection();
    },
    // --------------------------------------------------------------------- mouse
    onBodyDown(e) {
      if (this.editing) this.commitEdit();
      if (e.button !== 0) return;
      e.preventDefault();
      this.focusInput();
      const [r, c] = this.cellAt(e.clientX, e.clientY);
      if (e.shiftKey) {
        this.extendTo(r, c);
      } else if (e.ctrlKey || e.metaKey) {
        this.current = [r, c];
        this.anchor = [r, c];
        this.ranges.push([r, r + 1, c, c + 1]);
      } else {
        this.setSingle(r, c);
      }
      this.startDrag((ev) => {
        const [r1, c1] = this.cellAt(ev.clientX, ev.clientY);
        if (r1 !== this.current[0] || c1 !== this.current[1]) this.extendTo(r1, c1);
      });
    },
    onHeaderDown(e, axis, i) {
      if (e.button !== 0) return;
      if (this.editing) this.commitEdit();
      this.focusInput();
      const select = (j, extend) => {
        if (axis === "col") {
          const lo = extend ? Math.min(this.anchor[1], j) : j;
          const hi = extend ? Math.max(this.anchor[1], j) : j;
          return [0, this.nRows, lo, hi + 1];
        }
        const lo = extend ? Math.min(this.anchor[0], j) : j;
        const hi = extend ? Math.max(this.anchor[0], j) : j;
        return [lo, hi + 1, 0, this.nCols];
      };
      const toCell = (j) => (axis === "col" ? [this.current[0], j] : [j, this.current[1]]);
      if (e.shiftKey) {
        this.ranges.splice(Math.max(this.ranges.length - 1, 0), 1, select(i, true));
      } else {
        this.anchor = toCell(i);
        if (e.ctrlKey || e.metaKey) this.ranges.push(select(i, false));
        else this.ranges = [select(i, false)];
      }
      this.current = toCell(i);
      this.startDrag((ev) => {
        const [r, c] = this.cellAt(ev.clientX, ev.clientY);
        const j = axis === "col" ? c : r;
        this.ranges.splice(this.ranges.length - 1, 1, select(j, true));
      });
    },
    // Scroll the table by dragging with the middle button (as in the Qt backend).
    startPan(e) {
      if (this.editing) this.commitEdit();
      this.endDrag();
      const sc = this.$refs.scroller;
      const root = this.$refs.root;
      const x0 = e.clientX;
      const y0 = e.clientY;
      const left0 = sc.scrollLeft;
      const top0 = sc.scrollTop;
      const move = (ev) => {
        sc.scrollLeft = left0 - (ev.clientX - x0);
        sc.scrollTop = top0 - (ev.clientY - y0);
      };
      const up = () => {
        root.classList.remove("himena-panning");
        this.endDrag();
      };
      root.classList.add("himena-panning");
      this._drag = { move, up };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    },
    startDrag(onMove) {
      this.endDrag();
      const move = (ev) => {
        this.autoScroll(ev);
        onMove(ev);
      };
      const up = () => {
        this.endDrag();
        this.emitSelection();
      };
      this._drag = { move, up };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    },
    endDrag() {
      if (!this._drag) return;
      window.removeEventListener("mousemove", this._drag.move);
      window.removeEventListener("mouseup", this._drag.up);
      this._drag = null;
    },
    autoScroll(e) {
      const sc = this.$refs.scroller;
      const rect = sc.getBoundingClientRect();
      const left = rect.left + this.rowHeaderW;
      const top = rect.top + this.headerH;
      const right = rect.left + sc.clientWidth;
      const bottom = rect.top + sc.clientHeight;
      if (e.clientX < left) sc.scrollLeft -= (left - e.clientX) / 2;
      else if (e.clientX > right) sc.scrollLeft += (e.clientX - right) / 2;
      if (e.clientY < top) sc.scrollTop -= (top - e.clientY) / 2;
      else if (e.clientY > bottom) sc.scrollTop += (e.clientY - bottom) / 2;
    },
    startResize(e, c) {
      const x0 = e.clientX;
      const w0 = this.colX[c + 1] - this.colX[c];
      const move = (ev) => {
        const w = Math.max(MIN_COLUMN_WIDTH, Math.round(w0 + ev.clientX - x0));
        this.localWidths = { ...this.localWidths, [c]: w };
      };
      const up = () => {
        window.removeEventListener("mousemove", move);
        window.removeEventListener("mouseup", up);
        const w = this.colX[c + 1] - this.colX[c];
        if (w !== w0) this.$emit("resize", [c, w]);
      };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    },
    onBodyDoubleClick(e) {
      const [r, c] = this.cellAt(e.clientX, e.clientY);
      this.setSingle(r, c);
      this.startEdit();
    },
    onContextMenu(e) {
      const [r, c] = this.cellAt(e.clientX, e.clientY);
      const inside = this.ranges.some((rng) => rng[0] <= r && r < rng[1] && rng[2] <= c && c < rng[3]);
      if (!inside) {
        this.setSingle(r, c);
        this.emitSelection();
      }
      this.focusInput();
      if (this.menu && this.menu.length) {
        this.menuPos = [e.clientX, e.clientY];
        this.$nextTick(() => this.fitMenu());
      }
    },
    fitMenu() {
      const el = this.$refs.menu;
      if (!el || !this.menuPos) return;
      const rect = el.getBoundingClientRect();
      let [x, y] = this.menuPos;
      if (x + rect.width > window.innerWidth) x = Math.max(window.innerWidth - rect.width - 2, 0);
      if (y + rect.height > window.innerHeight) y = Math.max(window.innerHeight - rect.height - 2, 0);
      this.menuPos = [x, y];
    },
    onMenuClick(k) {
      this.menuPos = null;
      this.focusInput();
      if (k === "paste") {
        // the browser may ask the user for the permission to read the clipboard
        navigator.clipboard
          .readText()
          .then((text) => {
            if (!text) return;
            this.$emit("selection", { ranges: this.ranges, current: this.current });
            this.$emit("paste", text);
          })
          .catch(() => {});
        return;
      }
      this.sendCommand(k);
    },
    sendCommand(k) {
      // make sure that the server knows the latest selection
      clearTimeout(this._emitTimer);
      this.$emit("selection", { ranges: this.ranges, current: this.current });
      this.$emit("command", k);
    },
    // ------------------------------------------------------------------ keyboard
    focusInput() {
      const input = this.$refs.editor;
      if (input && document.activeElement !== input) input.focus({ preventScroll: true });
    },
    onInputKeyDown(e) {
      if (e.isComposing || e.keyCode === 229) {
        // an IME is converting the text; Enter and arrows are for the IME
        e.stopPropagation();
        return;
      }
      if (this.editing) this.onEditorKeyDown(e);
      else this.onKeyDown(e);
    },
    // keys while not editing
    onKeyDown(e) {
      const ctrl = e.ctrlKey || e.metaKey;
      const handled = () => {
        e.preventDefault();
        e.stopPropagation();
      };
      if (this.menuPos && e.key === "Escape") {
        this.menuPos = null;
        return handled();
      }
      const page = Math.max(Math.floor(this.viewH / this.rowHeight) - 1, 1);
      const [nr, nc] = [this.nRows, this.nCols];
      const arrows = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
      if (e.key in arrows) {
        let [dr, dc] = arrows[e.key];
        if (ctrl) {
          // jump to the edge of the data
          const [dataR, dataC] = this.dataShape || [nr, nc];
          const lastR = Math.max(Math.min(dataR, nr) - 1, 0);
          const lastC = Math.max(Math.min(dataC, nc) - 1, 0);
          if (dr) dr = (dr < 0 ? 0 : lastR) - this.current[0];
          if (dc) dc = (dc < 0 ? 0 : lastC) - this.current[1];
        }
        this.move(dr, dc, e.shiftKey);
        return handled();
      }
      if (e.key === "PageUp" || e.key === "PageDown") {
        this.move(e.key === "PageUp" ? -page : page, 0, e.shiftKey);
        return handled();
      }
      if (e.key === "Home" || e.key === "End") {
        const dc = (e.key === "Home" ? 0 : nc - 1) - this.current[1];
        const dr = ctrl ? (e.key === "Home" ? 0 : nr - 1) - this.current[0] : 0;
        this.move(dr, dc, e.shiftKey);
        return handled();
      }
      if (e.key === "Tab") {
        this.move(0, e.shiftKey ? -1 : 1, false);
        return handled();
      }
      if (e.key === "Enter") {
        this.move(e.shiftKey ? -1 : 1, 0, false);
        return handled();
      }
      if (e.key === "F2") {
        this.startEdit();
        return handled();
      }
      if (ctrl && !e.altKey) {
        const code = keyCode(e);
        if (code === "KeyA") {
          this.selectAll();
          return handled();
        }
        if (code === "KeyC") {
          this.sendCommand(e.shiftKey ? "copy-with-header" : "copy");
          return handled();
        }
        if (code === "KeyX") {
          this.sendCommand("cut");
          return handled();
        }
        if (code === "KeyZ") {
          this.sendCommand(e.shiftKey ? "redo" : "undo");
          return handled();
        }
        if (code === "KeyY") {
          this.sendCommand("redo");
          return handled();
        }
        if (code === "KeyV") {
          // the "paste" event follows; do not let the main window handle the key
          e.stopPropagation();
          return;
        }
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        this.sendCommand("delete");
        return handled();
      }
      if (e.key.length === 1 && !ctrl) {
        // the character goes into the input, which starts editing (see `onInput`)
        e.stopPropagation();
      }
    },
    onPaste(e) {
      if (this.editing) return;
      const text = e.clipboardData ? e.clipboardData.getData("text/plain") : "";
      e.preventDefault();
      if (!text) return;
      clearTimeout(this._emitTimer);
      this.$emit("selection", { ranges: this.ranges, current: this.current });
      this.$emit("paste", text);
    },
    // ------------------------------------------------------------------- editing
    // Start editing the current cell. If `text` is null, the text of the input is kept
    // (an IME is composing it).
    beginEdit(mode, text) {
      if (!this.editable) return false;
      const [r, c] = this.current;
      if (r < 0 || c < 0 || r >= this.nRows || c >= this.nCols) return false;
      this.editing = { r, c, original: this.cellText(r, c), mode };
      if (text !== null) this.inputText = text;
      this.scrollToCell(r, c);
      return true;
    },
    // F2 or double click: edit the text of the cell
    startEdit() {
      const [r, c] = this.current;
      if (!this.beginEdit("edit", this.cellText(r, c))) return;
      this.$nextTick(() => {
        const input = this.$refs.editor;
        if (!input) return;
        this.focusInput();
        input.select();
      });
    },
    onInput(e) {
      if (this.editing) return;
      if (!this.beginEdit("enter", e.target.value)) {
        this.inputText = "";
        e.target.value = "";
      }
    },
    onCompositionStart() {
      if (!this.editing) this.beginEdit("enter", null);
    },
    onInputBlur() {
      if (this.editing) this.commitEdit();
    },
    commitEdit(cancel = false) {
      const ed = this.editing;
      if (!ed) return;
      const input = this.$refs.editor;
      const text = input ? input.value : this.inputText;
      this.editing = null;
      this.inputText = "";
      if (input) input.value = "";
      if (!cancel && text !== ed.original) {
        this._cache.set(ed.r * KEY_SCALE + ed.c, text);
        this.tick++;
        this.$emit("edit", [ed.r, ed.c, text]);
      }
    },
    // keys while editing
    onEditorKeyDown(e) {
      const ctrl = e.ctrlKey || e.metaKey;
      // keys for editing the text are not passed to the main window
      if (!ctrl || ["KeyA", "KeyC", "KeyV", "KeyX", "KeyY", "KeyZ"].includes(keyCode(e))) {
        e.stopPropagation();
      } else if (!["Control", "Meta", "Shift", "Alt"].includes(e.key)) {
        // other shortcuts (such as Ctrl+S) should see the edited value
        this.commitEdit();
        return;
      }
      const ed = this.editing;
      const arrows = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
      // Up/Down always leave the cell. Left/Right leave the cell if the editing was
      // started by typing; after F2 or double click, they move the caret.
      const leave =
        e.key in arrows &&
        !ctrl &&
        !e.altKey &&
        (ed.mode === "enter" || e.key === "ArrowUp" || e.key === "ArrowDown");
      if (e.key === "Enter" || e.key === "Tab" || leave) {
        e.preventDefault();
        this.commitEdit();
        if (e.key === "Enter") this.move(e.shiftKey ? -1 : 1, 0, false);
        else if (e.key === "Tab") this.move(0, e.shiftKey ? -1 : 1, false);
        else this.move(arrows[e.key][0], arrows[e.key][1], e.shiftKey);
      } else if (e.key === "Escape") {
        e.preventDefault();
        this.commitEdit(true);
      } else if (e.key === "F2") {
        // switch between moving the caret and leaving the cell with Left/Right
        e.preventDefault();
        ed.mode = ed.mode === "enter" ? "edit" : "enter";
      }
    },
  },
};
