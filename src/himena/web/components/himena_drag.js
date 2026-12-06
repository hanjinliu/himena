// Drag of windows and models with the middle button (or Ctrl + left button), as in the
// Qt backend.
//
// Only the visual part is done here: a label follows the cursor and the drop target
// under the cursor is highlighted. What can be dropped where is decided by the server,
// which marks the elements that accept the dragged item with "himena-drop-accept"
// when the drag starts. When the button is released, the target is passed to `onDrop`:
//
// - {kind: "element", id}: an element marked by the server (NiceGUI element ID)
// - {kind: "tab", index}: a tab of the main tab bar
// - {kind: "newtab"}: the main tab bar outside the tabs
// - {kind: "area", x, y}: the area of the current tab (position in the area)
// - {kind: "none"}: anywhere else, or canceled by Escape

const THRESHOLD = 4;

export function isDragButton(e) {
  return e.button === 1 || (e.button === 0 && (e.ctrlKey || e.metaKey));
}

// NiceGUI element ID from the HTML ID ("ng-123" in NiceGUI 4, "c123" before)
function elementId(el) {
  const match = /^(?:ng-|c)(\d+)$/.exec(el.id || "");
  return match ? parseInt(match[1], 10) : null;
}

function findTarget(x, y) {
  const el = document.elementFromPoint(x, y);
  let t;
  if (!el) return [null, { kind: "none" }];
  if ((t = el.closest(".himena-drop-accept")) && elementId(t) !== null) {
    return [t, { kind: "element", id: elementId(t) }];
  }
  if ((t = el.closest("[data-himena-tab]"))) {
    return [t, { kind: "tab", index: parseInt(t.dataset.himenaTab, 10) }];
  }
  if ((t = el.closest(".himena-tabbar"))) return [t, { kind: "newtab" }];
  if ((t = el.closest(".himena-tab-area"))) {
    const r = t.getBoundingClientRect();
    return [null, { kind: "area", x: Math.round(x - r.left), y: Math.round(y - r.top) }];
  }
  return [null, { kind: "none" }];
}

// Start a drag from a pointerdown event. `onStart()` is called when the pointer moved
// enough to start dragging, and `onDrop(target)` when the drag finishes (only after
// `onStart`). A click without moving does nothing.
export function startDrag(e, label, onStart, onDrop) {
  e.preventDefault();
  e.stopPropagation();
  const x0 = e.clientX;
  const y0 = e.clientY;
  let ghost = null;
  let hover = null;
  const setHover = (el) => {
    if (el === hover) return;
    if (hover) hover.classList.remove("himena-drop-hover");
    hover = el;
    if (hover) hover.classList.add("himena-drop-hover");
  };
  const cleanup = () => {
    document.removeEventListener("pointermove", move, true);
    document.removeEventListener("pointerup", up, true);
    document.removeEventListener("pointercancel", cancel, true);
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("contextmenu", block, true);
    setHover(null);
    if (ghost) ghost.remove();
    document.body.classList.remove("himena-model-dragging");
  };
  const move = (ev) => {
    if (!ghost) {
      if (Math.hypot(ev.clientX - x0, ev.clientY - y0) < THRESHOLD) return;
      ghost = document.createElement("div");
      ghost.className = "himena-drag-ghost";
      ghost.textContent = label || "item";
      document.body.appendChild(ghost);
      document.body.classList.add("himena-model-dragging");
      onStart();
    }
    ghost.style.left = ev.clientX + 12 + "px";
    ghost.style.top = ev.clientY + 8 + "px";
    setHover(findTarget(ev.clientX, ev.clientY)[0]);
  };
  const up = (ev) => {
    const started = ghost !== null;
    const target = started ? findTarget(ev.clientX, ev.clientY)[1] : null;
    cleanup();
    if (started) onDrop(target);
  };
  const cancel = () => {
    const started = ghost !== null;
    cleanup();
    if (started) onDrop({ kind: "none" });
  };
  const onKey = (ev) => {
    if (ev.key !== "Escape") return;
    ev.preventDefault();
    ev.stopPropagation();
    cancel();
  };
  // releasing the right button during a drag must not open the context menu
  const block = (ev) => ev.preventDefault();
  document.addEventListener("pointermove", move, true);
  document.addEventListener("pointerup", up, true);
  document.addEventListener("pointercancel", cancel, true);
  document.addEventListener("keydown", onKey, true);
  document.addEventListener("contextmenu", block, true);
}

// For the event handlers of NiceGUI elements (`js_handler` can not import modules).
window.himenaDrag = { isDragButton, startDrag };
