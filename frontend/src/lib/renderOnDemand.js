// Render on demand for the 3D views (ModelView, LayerView): no endless requestAnimationFrame loop, a frame is
// drawn only after invalidate(). OrbitControls report every camera move with 'change' (also while the damping
// runs out: update() in the frame dispatches 'change' as long as the camera still moves), so the frames stop by
// themselves once the view is still. Nothing is drawn while the tab is hidden; the missed frame follows when it
// shows again. render() draws at once (resize, snapshot).
export function renderOnDemand({ renderer, scene, camera, controls }) {
  let frame = 0;
  let stopped = false;
  let missed = false;
  let frames = 0;

  const render = () => {
    renderer.render(scene, camera);
    frames += 1;
  };
  const tick = () => {
    frame = 0;
    if (stopped) return;
    if (document.hidden) {
      missed = true;
      return;
    }
    // with damping, update() moves the camera a bit further and dispatches 'change' → next frame
    controls?.update();
    render();
  };
  const invalidate = () => {
    if (stopped || frame) return;
    frame = requestAnimationFrame(tick);
  };
  const onVisible = () => {
    if (!document.hidden && missed) {
      missed = false;
      invalidate();
    }
  };
  controls?.addEventListener('change', invalidate);
  document.addEventListener('visibilitychange', onVisible);
  invalidate();

  return {
    invalidate,
    render,
    // frames drawn so far (tests: no frames while idle)
    frames: () => frames,
    stop() {
      stopped = true;
      cancelAnimationFrame(frame);
      frame = 0;
      controls?.removeEventListener('change', invalidate);
      document.removeEventListener('visibilitychange', onVisible);
    },
  };
}
