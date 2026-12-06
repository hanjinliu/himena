// The area of a tab, where the sub-windows are placed.
//
// Reports its size to the server ("resized" with [width, height], debounced; zero sizes
// while hidden are not reported), and pans all the sub-windows by dragging the empty
// space with the middle button, as in the Qt backend.

export default {
  emits: ["resized"],
  template: `<div @pointerdown="onPointerDown" @mousedown.middle="onMiddleDown"><slot></slot></div>`,
  mounted() {
    this._size = null;
    this._observer = new ResizeObserver((entries) => {
      const rect = entries[0].contentRect;
      const w = Math.round(rect.width);
      const h = Math.round(rect.height);
      if (w <= 0 || h <= 0) return;
      if (this._size && this._size[0] === w && this._size[1] === h) return;
      this._size = [w, h];
      clearTimeout(this._timer);
      this._timer = setTimeout(() => this.$emit("resized", this._size), 60);
    });
    this._observer.observe(this.$el);
  },
  unmounted() {
    clearTimeout(this._timer);
    if (this._observer) this._observer.disconnect();
  },
  methods: {
    windows() {
      // the sub-window frames are the direct children of this element
      return Array.from(this.$el.children)
        .filter((el) => el.classList.contains("himena-subwindow"))
        .map((el) => getElement(el))
        .filter((comp) => comp && typeof comp.panBy === "function");
    },
    isBackground(e) {
      return !e.target.closest(".himena-subwindow");
    },
    onMiddleDown(e) {
      // no auto-scrolling of the browser
      if (this.isBackground(e)) e.preventDefault();
    },
    onPointerDown(e) {
      if (e.button !== 1 || !this.isBackground(e)) return;
      e.preventDefault();
      const target = e.currentTarget;
      const x0 = e.clientX;
      const y0 = e.clientY;
      const windows = this.windows();
      try {
        target.setPointerCapture(e.pointerId);
      } catch (err) {
        // the pointer is no longer active; the events still come while over the area
      }
      target.classList.add("himena-panning");
      const move = (ev) => {
        const dx = Math.round(ev.clientX - x0);
        const dy = Math.round(ev.clientY - y0);
        windows.forEach((w) => w.panBy(dx, dy));
      };
      const up = () => {
        target.removeEventListener("pointermove", move);
        target.removeEventListener("pointerup", up);
        target.removeEventListener("pointercancel", up);
        target.classList.remove("himena-panning");
        windows.forEach((w) => w.endPan());
      };
      target.addEventListener("pointermove", move);
      target.addEventListener("pointerup", up);
      target.addEventListener("pointercancel", up);
    },
  },
};
