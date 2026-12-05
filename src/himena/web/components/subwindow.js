// A movable, resizable sub-window in a tab area.
//
// The geometry is owned by the server. While the user is dragging, the frame is moved
// locally and the new geometry is sent to the server when the drag finishes.

const MIN_WIDTH = 120;
const MIN_HEIGHT = 60;

export default {
  props: {
    title: String,
    rect: Array, // [left, top, width, height]
    state: String, // "min" | "max" | "normal" | "full"
    active: Boolean,
    z: Number,
    renamecount: Number,
    titlebar: Boolean,
    preview: Boolean,
  },
  emits: ["activate", "rect", "state", "close", "rename"],
  data() {
    return { localRect: null, renaming: false, renameText: "" };
  },
  template: `
    <div
      :class="['himena-subwindow', 'himena-state-' + state, {'himena-active': active, 'himena-preview': preview}]"
      :style="frameStyle"
      @pointerdown.capture="onPointerDown"
    >
      <div
        v-show="titlebar && state !== 'full'"
        class="himena-subwindow-titlebar"
        @pointerdown="startMove"
        @dblclick="onTitleDoubleClick"
      >
        <input
          v-if="renaming"
          ref="renameInput"
          v-model="renameText"
          class="himena-subwindow-rename"
          @pointerdown.stop
          @keydown.enter.prevent="finishRename(true)"
          @keydown.esc.prevent="finishRename(false)"
          @blur="finishRename(true)"
        />
        <span v-else class="himena-subwindow-title" :title="title">{{ title }}</span>
        <span class="himena-subwindow-buttons" @pointerdown.stop>
          <!-- SVG icons: text glyphs have font-dependent sizes -->
          <span
            v-if="state !== 'min'"
            class="himena-subwindow-button"
            title="Minimize"
            @click.stop="$emit('state', 'min')"
          >
            <svg viewBox="0 0 10 10" class="himena-subwindow-icon">
              <path d="M1.5 5.5h7" />
            </svg>
          </span>
          <span
            class="himena-subwindow-button"
            :title="state === 'normal' ? 'Maximize' : 'Restore'"
            @click.stop="$emit('state', state === 'normal' ? 'max' : 'normal')"
          >
            <svg v-if="state === 'normal'" viewBox="0 0 10 10" class="himena-subwindow-icon">
              <rect x="1.5" y="1.5" width="7" height="7" />
            </svg>
            <svg v-else viewBox="0 0 10 10" class="himena-subwindow-icon">
              <rect x="1.5" y="3.5" width="5" height="5" />
              <path d="M3.5 3.5v-2h5v5h-2" />
            </svg>
          </span>
          <span
            class="himena-subwindow-button himena-subwindow-close"
            title="Close"
            @click.stop="$emit('close')"
          >
            <svg viewBox="0 0 10 10" class="himena-subwindow-icon">
              <path d="M2 2l6 6M8 2l-6 6" />
            </svg>
          </span>
        </span>
      </div>
      <div v-show="state !== 'min'" class="himena-subwindow-body">
        <slot></slot>
      </div>
      <template v-if="state === 'normal'">
        <div class="himena-resizer himena-resizer-r" @pointerdown.stop="startResize($event, true, false)"></div>
        <div class="himena-resizer himena-resizer-b" @pointerdown.stop="startResize($event, false, true)"></div>
        <div class="himena-resizer himena-resizer-rb" @pointerdown.stop="startResize($event, true, true)"></div>
      </template>
    </div>
  `,
  computed: {
    frameStyle() {
      const r = this.localRect || this.rect || [0, 0, 400, 300];
      const style = {
        left: r[0] + "px",
        top: r[1] + "px",
        width: r[2] + "px",
        zIndex: this.z || 0,
      };
      if (this.state !== "min") style.height = r[3] + "px";
      return style;
    },
  },
  watch: {
    rect() {
      this.localRect = null;
    },
    renamecount() {
      this.startRename();
    },
  },
  methods: {
    onPointerDown() {
      if (!this.active) this.$emit("activate");
    },
    currentRect() {
      return (this.localRect || this.rect || [0, 0, 400, 300]).slice();
    },
    drag(e, onMove) {
      const target = e.currentTarget;
      const x0 = e.clientX;
      const y0 = e.clientY;
      const r0 = this.currentRect();
      target.setPointerCapture(e.pointerId);
      const move = (ev) => onMove(r0, ev.clientX - x0, ev.clientY - y0);
      const up = () => {
        target.removeEventListener("pointermove", move);
        target.removeEventListener("pointerup", up);
        target.removeEventListener("pointercancel", up);
        const r1 = this.localRect;
        if (r1 && r1.some((v, i) => v !== r0[i])) {
          this.$emit("rect", r1);
        } else {
          this.localRect = null;
        }
      };
      target.addEventListener("pointermove", move);
      target.addEventListener("pointerup", up);
      target.addEventListener("pointercancel", up);
    },
    startMove(e) {
      if (e.button !== 0 || this.renaming) return;
      if (this.state === "max" || this.state === "full") return;
      e.preventDefault();
      this.drag(e, (r0, dx, dy) => {
        this.localRect = [Math.round(r0[0] + dx), Math.max(0, Math.round(r0[1] + dy)), r0[2], r0[3]];
      });
    },
    startResize(e, horizontal, vertical) {
      if (e.button !== 0) return;
      e.preventDefault();
      if (!this.active) this.$emit("activate");
      this.drag(e, (r0, dx, dy) => {
        const w = horizontal ? Math.max(MIN_WIDTH, Math.round(r0[2] + dx)) : r0[2];
        const h = vertical ? Math.max(MIN_HEIGHT, Math.round(r0[3] + dy)) : r0[3];
        this.localRect = [r0[0], r0[1], w, h];
      });
    },
    onTitleDoubleClick(e) {
      if (this.renaming || e.target.closest(".himena-subwindow-buttons")) return;
      this.$emit("state", this.state === "normal" ? "max" : "normal");
    },
    startRename() {
      this.renaming = true;
      this.renameText = this.title;
      this.$nextTick(() => {
        const el = this.$refs.renameInput;
        if (el) {
          el.focus();
          el.select();
        }
      });
    },
    finishRename(accept) {
      if (!this.renaming) return;
      this.renaming = false;
      const text = this.renameText.trim();
      if (accept && text && text !== this.title) this.$emit("rename", text);
    },
  },
};
