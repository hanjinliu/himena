// Shows a matplotlib figure rendered by the server and sends the mouse events to it.
//
// The messages follow the protocol of the WebAgg backend of matplotlib (mpl.js):
// mouse positions are in device pixels from the top-left corner, and the canvas is
// resized to the size of this element. When the server increments `drawRequest`, a
// "draw" message is sent, and the server answers by calling `setImage`. A new "draw" is
// sent only after the previous image is shown.

const STYLE_ID = "himena-mpl-style";
const DRAW_TIMEOUT_MS = 3000;

const CSS = `
.himena-mpl-canvas {
  position: relative; overflow: hidden; outline: none;
  flex: 1 1 auto; min-width: 0; min-height: 0; width: 100%; height: 100%;
  user-select: none; touch-action: none;
}
.himena-mpl-image { position: absolute; left: 0; top: 0; pointer-events: none; }
.himena-mpl-rubberband {
  position: absolute; pointer-events: none; display: none;
  border: 1px dashed #000; outline: 1px dashed #fff; outline-offset: -2px;
}
.himena-mpl-widget { display: flex; flex-direction: column; width: 100%; height: 100%; }
.himena-mpl-toolbar { display: flex; align-items: center; justify-content: flex-end; gap: 2px; }
.himena-mpl-message {
  font-size: 11px; white-space: pre; overflow: hidden; text-overflow: ellipsis;
  padding: 0 6px; max-width: 360px; line-height: 1.2;
}
.himena-mpl-dims { flex: none; display: flex; flex-direction: column; padding: 2px 8px; }
.himena-mpl-dim-row { display: flex; align-items: center; gap: 8px; font-size: 12px; }
.himena-mpl-dim-row .q-slider { flex: 1 1 auto; }
`;

function injectStyle() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = CSS;
  document.head.appendChild(style);
}

function getModifiers(e) {
  const mods = [];
  if (e.ctrlKey) mods.push("ctrl");
  if (e.altKey) mods.push("alt");
  if (e.shiftKey) mods.push("shift");
  if (e.metaKey) mods.push("meta");
  return mods;
}

export default {
  template: `
    <div ref="root" tabindex="0" :style="{cursor: cursor}"
      @pointerdown="onPointerDown" @pointermove="onPointerMove" @pointerup="onPointerUp"
      @pointercancel="onPointerUp" @dblclick="onDoubleClick" @wheel="onWheel"
      @pointerenter="onEnterLeave($event, 'figure_enter')"
      @pointerleave="onEnterLeave($event, 'figure_leave')"
      @contextmenu.prevent
    >
      <img ref="img" class="himena-mpl-image" draggable="false" alt="" @load="onImageLoad" />
      <div ref="band" class="himena-mpl-rubberband"></div>
    </div>
  `,
  props: {
    cursor: String,
    drawRequest: Number,
  },
  emits: ["mpl"],
  watch: {
    drawRequest() {
      this.requestDraw();
    },
  },
  created() {
    this._waiting = false;
    this._pending = false;
    this._waitTimer = null;
    this._motion = null;
    this._motionFrame = null;
    this._size = [0, 0];
    this._ratio = 1;
  },
  mounted() {
    injectStyle();
    this._ratio = window.devicePixelRatio || 1;
    this.send("set_device_pixel_ratio", { device_pixel_ratio: this._ratio });
    this._resizeObserver = new ResizeObserver(() => this.onResize());
    this._resizeObserver.observe(this.$refs.root);
    this.onResize();
    this.send("refresh", {});
    this.watchRatio();
  },
  unmounted() {
    if (this._resizeObserver) this._resizeObserver.disconnect();
    if (this._ratioQuery) this._ratioQuery.mq.removeEventListener("change", this._ratioQuery.onChange);
    clearTimeout(this._waitTimer);
    if (this._motionFrame) cancelAnimationFrame(this._motionFrame);
  },
  methods: {
    send(type, content) {
      this.$emit("mpl", { ...content, type });
    },
    // ------------------------------------------------------------------ drawing
    requestDraw() {
      // a new pixel ratio resizes the figure, which requests another drawing
      if (this.checkRatio()) return;
      if (this._waiting) {
        this._pending = true;
        return;
      }
      this._waiting = true;
      this._pending = false;
      this.send("draw", {});
      // do not wait forever if the server failed to draw
      clearTimeout(this._waitTimer);
      this._waitTimer = setTimeout(() => this.drawFinished(), DRAW_TIMEOUT_MS);
    },
    drawFinished() {
      clearTimeout(this._waitTimer);
      this._waiting = false;
      if (this._pending) this.requestDraw();
    },
    setImage(url) {
      this.$refs.img.src = url;
    },
    onImageLoad() {
      const img = this.$refs.img;
      // the image is in device pixels
      const ratio = this._ratio;
      img.style.width = img.naturalWidth / ratio + "px";
      img.style.height = img.naturalHeight / ratio + "px";
      this.drawFinished();
    },
    rubberband(box) {
      const band = this.$refs.band;
      const [x0, y0, x1, y1] = box;
      if (x0 < 0 && y0 < 0 && x1 < 0 && y1 < 0) {
        band.style.display = "none";
        return;
      }
      // matplotlib coordinates are from the bottom-left corner in device pixels
      const height = this.$refs.img.naturalHeight || this._size[1] * this._ratio;
      const ratio = this._ratio;
      band.style.left = Math.min(x0, x1) / ratio + "px";
      band.style.top = (height - Math.max(y0, y1)) / ratio + "px";
      band.style.width = Math.abs(x1 - x0) / ratio + "px";
      band.style.height = Math.abs(y1 - y0) / ratio + "px";
      band.style.display = "block";
    },
    onResize() {
      const root = this.$refs.root;
      if (!root) return;
      const w = Math.floor(root.clientWidth);
      const h = Math.floor(root.clientHeight);
      if (w < 2 || h < 2) return;
      if (w === this._size[0] && h === this._size[1]) return;
      this._size = [w, h];
      if (!this.checkRatio()) this.send("resize", { width: w, height: h });
    },
    // The pixel ratio changes with the zoom of the page, moving the window to another
    // monitor, or showing a page that was hidden when loaded.
    checkRatio() {
      const ratio = window.devicePixelRatio || 1;
      if (ratio === this._ratio) return false;
      this._ratio = ratio;
      this.send("set_device_pixel_ratio", { device_pixel_ratio: ratio });
      const [w, h] = this._size;
      if (w > 1 && h > 1) this.send("resize", { width: w, height: h });
      return true;
    },
    watchRatio() {
      const mq = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
      const onChange = () => {
        this.checkRatio();
        this.watchRatio();
      };
      mq.addEventListener("change", onChange, { once: true });
      this._ratioQuery = { mq, onChange };
    },
    // -------------------------------------------------------------------- mouse
    mouseMessage(e, extra) {
      const rect = this.$refs.root.getBoundingClientRect();
      return {
        x: (e.clientX - rect.left) * this._ratio,
        y: (e.clientY - rect.top) * this._ratio,
        button: e.button,
        buttons: e.buttons,
        modifiers: getModifiers(e),
        ...extra,
      };
    },
    onPointerDown(e) {
      this.$refs.root.focus();
      // keep receiving the events while dragging out of the element
      this.$refs.root.setPointerCapture(e.pointerId);
      this.flushMotion();
      this.send("button_press", this.mouseMessage(e));
    },
    onPointerMove(e) {
      // send at most one motion event per frame
      this._motion = this.mouseMessage(e);
      if (!this._motionFrame) {
        this._motionFrame = requestAnimationFrame(() => {
          this._motionFrame = null;
          this.flushMotion();
        });
      }
    },
    flushMotion() {
      if (this._motion) {
        this.send("motion_notify", this._motion);
        this._motion = null;
      }
    },
    onPointerUp(e) {
      const root = this.$refs.root;
      if (root.hasPointerCapture(e.pointerId)) root.releasePointerCapture(e.pointerId);
      this.flushMotion();
      this.send("button_release", this.mouseMessage(e));
    },
    onDoubleClick(e) {
      this.send("dblclick", this.mouseMessage(e));
    },
    onWheel(e) {
      this.send("scroll", this.mouseMessage(e, { step: e.deltaY < 0 ? 1 : -1 }));
    },
    onEnterLeave(e, type) {
      this.send(type, this.mouseMessage(e));
    },
  },
};
