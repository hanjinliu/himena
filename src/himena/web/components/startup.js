// Startup page shown when no tab is opened (the ".welcome" tab of the Qt backend).
//
// Sections format (see `MenuTree.build_startup`):
//   {start: [command], files: [recent], sessions: [recent], recent_others: [command]}
//   command: {k: key, title, tooltip, shortcut (or null)}
//   recent: {k: key, name, dir, tooltip}
// State format: {disabled: [keys], hidden: [keys]}

export default {
  props: {
    title: String,
    subtitle: String,
    sections: Object,
    state: Object,
  },
  emits: ["command"],
  template: `
    <div class="himena-startup">
      <div class="himena-startup-inner">
        <div class="himena-startup-header">
          <div class="himena-startup-title">{{ title }}</div>
          <div v-if="subtitle" class="himena-startup-subtitle">{{ subtitle }}</div>
        </div>
        <div class="himena-startup-columns">
          <section class="himena-startup-section">
            <div class="himena-startup-heading">Start</div>
            <button
              v-for="item in visible('start')"
              :key="item.k"
              type="button"
              class="himena-startup-item"
              :disabled="sets.disabled.has(item.k)"
              :title="item.tooltip"
              @click="$emit('command', item.k)"
            >
              <span class="himena-startup-name">{{ item.title }}</span>
              <span v-if="item.shortcut" class="himena-startup-keys">
                <span v-for="(chord, i) in chords(item.shortcut)" :key="i" class="himena-startup-chord"><kbd v-for="(key, j) in chord" :key="j">{{ key }}</kbd></span>
              </span>
            </button>
          </section>
          <section class="himena-startup-section">
            <div class="himena-startup-heading">Recent Files</div>
            <button
              v-for="item in visible('files')"
              :key="item.k"
              type="button"
              class="himena-startup-item"
              :disabled="sets.disabled.has(item.k)"
              :title="item.tooltip"
              @click="$emit('command', item.k)"
            >
              <span class="himena-startup-name">{{ item.name }}</span>
              <span class="himena-startup-dir">{{ item.dir }}</span>
            </button>
            <div v-if="visible('files').length === 0" class="himena-startup-empty">
              No recent files
            </div>
            <button
              v-for="item in visible('recent_others')"
              :key="item.k"
              type="button"
              class="himena-startup-item himena-startup-more"
              :disabled="sets.disabled.has(item.k)"
              :title="item.tooltip"
              @click="$emit('command', item.k)"
            >
              <span class="himena-startup-name">{{ item.title }}</span>
              <span v-if="item.shortcut" class="himena-startup-keys">
                <span v-for="(chord, i) in chords(item.shortcut)" :key="i" class="himena-startup-chord"><kbd v-for="(key, j) in chord" :key="j">{{ key }}</kbd></span>
              </span>
            </button>
            <div class="himena-startup-heading himena-startup-subsection">Recent Sessions</div>
            <button
              v-for="item in visible('sessions')"
              :key="item.k"
              type="button"
              class="himena-startup-item"
              :disabled="sets.disabled.has(item.k)"
              :title="item.tooltip"
              @click="$emit('command', item.k)"
            >
              <span class="himena-startup-name">{{ item.name }}</span>
              <span class="himena-startup-dir">{{ item.dir }}</span>
            </button>
            <div v-if="visible('sessions').length === 0" class="himena-startup-empty">
              No recent sessions
            </div>
          </section>
        </div>
      </div>
    </div>
  `,
  computed: {
    sets() {
      const s = this.state || {};
      return {
        disabled: new Set(s.disabled || []),
        hidden: new Set(s.hidden || []),
      };
    },
  },
  methods: {
    visible(name) {
      const items = (this.sections || {})[name] || [];
      return items.filter((item) => !this.sets.hidden.has(item.k));
    },
    // "Ctrl+Shift+O" -> [["Ctrl", "Shift", "O"]], "Ctrl+K Ctrl+S" -> [["Ctrl", "K"], ["Ctrl", "S"]]
    // and "Ctrl++" -> [["Ctrl", "+"]]
    chords(shortcut) {
      return shortcut
        .split(" ")
        .filter(Boolean)
        .map((chord) => chord.split(/\+(?=.)/));
    },
  },
};
