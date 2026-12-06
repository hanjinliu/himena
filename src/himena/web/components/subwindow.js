// A movable, resizable sub-window in a tab area.
//
// The geometry is owned by the server. While the user is dragging, the frame is moved
// locally and the new geometry is sent to the server when the drag finishes.
//
// The buttons at the top-left open the popup menus of the window, of the model and of
// the action hints. The items of a popup are built by the server ("popup" event, then
// `showPopup`), and the chosen item is sent back with the popup ID ("popupcommand").
//
// The middle button (or Ctrl + left button) on the title bar drags the window to other
// tabs, windows or fields ("dragstart" and "dragdrop" events, see `himena_drag`).

import { MenuList, menuSets } from "himena_menulist";
import { isDragButton, startDrag } from "himena_drag";

const MIN_WIDTH = 120;
const MIN_HEIGHT = 60;

// Buttons at the top-left: [kind, tooltip, viewBox, SVG path] (icons of iconify, as in
// the Qt backend: material-symbols:menu, octicon:ai-model-16, ant-design:bulb-outlined)
const POPUP_BUTTONS = [
  ["window", "Menu for this window", "0 0 24 24", "M3 18v-2h18v2zm0-5v-2h18v2zm0-5V6h18v2z"],
  [
    "model",
    "Menu specific to the model",
    "0 0 16 16",
    "M10.628 7.25a2.25 2.25 0 1 1 0 1.5H8.622a2.25 2.25 0 0 1-2.513 1.466L5.03 12.124a2.25 2.25 0 1 1-1.262-.814l1.035-1.832A2.25 2.25 0 0 1 4.25 8c0-.566.209-1.082.553-1.478L3.768 4.69a2.25 2.25 0 1 1 1.262-.814l1.079 1.908A2.25 2.25 0 0 1 8.622 7.25ZM2.5 2.5a.75.75 0 1 0 1.5 0a.75.75 0 0 0-1.5 0m4 4.75a.75.75 0 1 0 0 1.5a.75.75 0 0 0 0-1.5m6.25 0a.75.75 0 1 0 0 1.5a.75.75 0 0 0 0-1.5m-9.5 5.5a.75.75 0 1 0 0 1.5a.75.75 0 0 0 0-1.5",
  ],
  [
    "hint",
    "Click to see available action hints",
    "0 0 1024 1024",
    "M632 888H392c-4.4 0-8 3.6-8 8v32c0 17.7 14.3 32 32 32h192c17.7 0 32-14.3 32-32v-32c0-4.4-3.6-8-8-8M512 64c-181.1 0-328 146.9-328 328c0 121.4 66 227.4 164 284.1V792c0 17.7 14.3 32 32 32h264c17.7 0 32-14.3 32-32V676.1c98-56.7 164-162.7 164-284.1c0-181.1-146.9-328-328-328m127.9 549.8L604 634.6V752H420V634.6l-35.9-20.8C305.4 568.3 256 484.5 256 392c0-141.4 114.6-256 256-256s256 114.6 256 256c0 92.5-49.4 176.3-128.1 221.8",
  ],
];

export default {
  components: { HimenaMenuList: MenuList },
  props: {
    title: String,
    rect: Array, // [left, top, width, height]
    state: String, // "min" | "max" | "normal" | "full"
    active: Boolean,
    z: Number,
    renamecount: Number,
    titlebar: Boolean,
    preview: Boolean,
    modelmenu: Boolean, // show the buttons of the model menu and the action hints
  },
  emits: [
    "activate",
    "rect",
    "state",
    "close",
    "rename",
    "popup",
    "popupcommand",
    "dragstart",
    "dragdrop",
    "hover",
  ],
  data() {
    return {
      localRect: null,
      renaming: false,
      renameText: "",
      // the popup built by the server: {kind, items, sets, id}
      popup: null,
      // kind of the open popup
      popupOpen: null,
      // whether this window is being dragged to somewhere else
      dragging: false,
    };
  },
  template: `
    <div
      :class="['himena-subwindow', 'himena-state-' + state, {'himena-active': active, 'himena-preview': preview, 'himena-drag-source': dragging}]"
      :style="frameStyle"
      @pointerdown.capture="onPointerDown"
    >
      <div
        v-show="titlebar && state !== 'full'"
        class="himena-subwindow-titlebar"
        @pointerdown="startMove"
        @mousedown.middle.prevent
        @mouseenter="$emit('hover')"
        @dblclick="onTitleDoubleClick"
      >
        <span
          v-if="state !== 'min' && !preview"
          class="himena-subwindow-buttons himena-subwindow-popup-buttons"
          @pointerdown.stop
        >
          <span
            v-for="btn in popupButtons"
            :key="btn[0]"
            :class="['himena-subwindow-button', {'himena-subwindow-button-open': popupOpen === btn[0]}]"
            :title="btn[1]"
            @click.stop="requestPopup(btn[0])"
          >
            <svg :viewBox="btn[2]" class="himena-subwindow-fill-icon">
              <path :d="btn[3]" />
            </svg>
            <q-menu
              no-parent-event
              :model-value="popupOpen === btn[0]"
              @update:model-value="(v) => setPopupOpen(btn[0], v)"
              class="himena-menu"
              transition-show="none"
              transition-hide="none"
            >
              <himena-menu-list
                v-if="popup && popup.kind === btn[0]"
                :items="popup.items"
                :sets="popup.sets"
                @command="onPopupCommand"
              />
            </q-menu>
          </span>
        </span>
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
    popupButtons() {
      return this.modelmenu ? POPUP_BUTTONS : POPUP_BUTTONS.slice(0, 1);
    },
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
      if (this.renaming) return;
      if (isDragButton(e)) {
        this.startWindowDrag(e);
        return;
      }
      if (e.button !== 0) return;
      if (this.state === "max" || this.state === "full") return;
      e.preventDefault();
      this.drag(e, (r0, dx, dy) => {
        this.localRect = [Math.round(r0[0] + dx), Math.max(0, Math.round(r0[1] + dy)), r0[2], r0[3]];
      });
    },
    startWindowDrag(e) {
      startDrag(
        e,
        this.title,
        () => {
          this.dragging = true;
          this.$emit("dragstart");
        },
        (target) => {
          this.dragging = false;
          this.$emit("dragdrop", target);
        },
      );
    },
    // Move the window locally by (dx, dy) from where the panning started (called by the
    // tab area), until `endPan` sends the new geometry to the server.
    panBy(dx, dy) {
      if (this.state !== "normal") return;
      if (!this._panOrigin) this._panOrigin = this.currentRect();
      const r0 = this._panOrigin;
      this.localRect = [r0[0] + dx, r0[1] + dy, r0[2], r0[3]];
    },
    endPan() {
      const r0 = this._panOrigin;
      this._panOrigin = null;
      if (!r0) return;
      const r1 = this.localRect;
      if (r1 && (r1[0] !== r0[0] || r1[1] !== r0[1])) {
        this.$emit("rect", r1);
      } else {
        this.localRect = null;
      }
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
    requestPopup(kind) {
      if (this.renaming) this.finishRename(true);
      this.$emit("popup", kind);
    },
    // Called by the server with the items of the requested popup.
    showPopup(kind, items, state, id) {
      this.popup = { kind, items, sets: menuSets(state), id };
      this.popupOpen = kind;
    },
    setPopupOpen(kind, visible) {
      if (visible) this.popupOpen = kind;
      else if (this.popupOpen === kind) this.popupOpen = null;
    },
    onPopupCommand(k) {
      if (this.popup) this.$emit("popupcommand", [this.popup.id, k]);
    },
  },
};
