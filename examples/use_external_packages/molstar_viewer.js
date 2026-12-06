// Vue component of the Mol* viewer defined in molstar_viewer.py.
// Mol* is loaded from a CDN when the first viewer is mounted.

const MOLSTAR_URL = "https://cdn.jsdelivr.net/npm/molstar@5.13.1/build/viewer";

let molstarPromise = null;

function loadMolstar() {
  if (!molstarPromise) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = `${MOLSTAR_URL}/molstar.css`;
    document.head.appendChild(link);
    molstarPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `${MOLSTAR_URL}/molstar.js`;
      script.onload = () => resolve(window.molstar);
      script.onerror = reject;
      document.head.appendChild(script);
    });
  }
  return molstarPromise;
}

export default {
  template: `
    <div style="position: relative; width: 100%; height: 100%;">
      <div ref="viewer" style="position: absolute; inset: 0;"></div>
    </div>
  `,
  props: {
    data: String,
  },
  watch: {
    data() {
      this.load();
    },
  },
  async mounted() {
    const molstar = await loadMolstar();
    this.viewer = await molstar.Viewer.create(this.$refs.viewer, {
      layoutIsExpanded: false,
      layoutShowControls: false,
    });
    this.load();
  },
  unmounted() {
    this.viewer?.dispose();
  },
  methods: {
    async load() {
      if (!this.viewer) return;
      await this.viewer.plugin.clear();
      if (this.data) {
        await this.viewer.loadStructureFromData(this.data, "pdb");
      }
    },
  },
};
