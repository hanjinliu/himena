// A container that reports its size to the server.
//
// Emits "resized" with [width, height] (debounced). Zero sizes (e.g. while hidden) are
// not reported.

export default {
  props: { tag: { type: String, default: "div" } },
  emits: ["resized"],
  template: `<component :is="tag"><slot></slot></component>`,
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
};
