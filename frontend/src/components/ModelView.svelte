<script>
  // 3D preview of a model on the build plate (Three.js, loaded only when needed).
  // Rotate with finger/mouse, zoom with two fingers/wheel. snapshot() returns a preview image for the printer.
  import { onMount } from 'svelte';
  import { t, i18n } from '../lib/i18n.svelte.js';
  import { bedFront } from '../lib/bedFront.js';
  import QuickEdit from './QuickEdit.svelte';
  import { toast } from '../lib/ui.svelte.js';
  import { renderOnDemand } from '../lib/renderOnDemand.js';

  // sceneUrl: objects of the plate (GET /api/files/{id}/scene); editing: edit in 3D (lib/editor.js),
  // edit: edit restored when loading; onedit({edit, outside, info}) reports changes.
  // painting: paint (lib/painter.js), paint: painting to restore, onpaint({paint, version, colors, canUndo}).
  // quick: show the quick bar (components/QuickEdit.svelte) and the keyboard shortcuts; it switches `editing`
  // on itself. editFull: start tab of the full EditPanel ('' = closed, shown by the page), set by "More …".
  // multiPlate: project with several plates (only this one is printed after editing).
  let {
    url,
    ext,
    bed = 256,
    colors = [],
    fallback = '',
    placeholder = '',
    sceneUrl = '',
    editing = $bindable(false),
    edit = null,
    painting = false,
    paint = null,
    onready,
    onfail,
    onedit,
    onpaint,
    quick = false,
    editFull = $bindable(''),
    multiPlate = false,
  } = $props();

  // state of the editor for the quick bar (the page gets the same events through onedit)
  let hasEditor = $state(false);
  let quickInfo = $state({});
  let quickOutside = $state(false);
  let quickSize = $state(null);
  let quickChanged = $state(false);
  let quickTool = $state(null);
  let quickBar = $state();
  const showQuick = $derived(quick && hasEditor && !painting && !(editing && editFull));
  $effect(() => {
    if (!editing) editFull = '';
  });
  function editorEvent(e) {
    if (e.info) quickInfo = e.info;
    if ('outside' in e) quickOutside = e.outside;
    if ('edit' in e) quickChanged = !!e.edit;
    const b = api?.editor?.bounds();
    if (b && !b.isEmpty()) quickSize = { w: b.max.x - b.min.x, d: b.max.y - b.min.y, h: b.max.z - b.min.z };
    onedit?.(e);
  }

  // keyboard (desktop): R rotate 90° on the plate, S size, L lay flat, Ctrl/Cmd+D copy, Del remove, Ctrl/Cmd+Z/Y
  function onKey(e) {
    if (!showQuick || e.altKey || e.defaultPrevented || !box?.offsetParent) return;
    const el = e.target;
    if (el?.closest?.('input, textarea, select, [contenteditable=""], [contenteditable="true"]')) return;
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    const ed = api?.editor;
    if (!ed) return;
    let done = true;
    if (mod && k === 'z') e.shiftKey ? ed.redo() : ed.undo();
    else if (mod && k === 'y') ed.redo();
    else if (mod && k === 'd') ed.duplicate(1);
    else if (mod) done = false;
    else if (k === 'r') ed.rotate('z', e.shiftKey ? -90 : 90);
    else if (k === 's') quickTool !== 'size' && quickBar?.open('size');
    else if (k === 'l') quickTool !== 'flat' && quickBar?.open('flat');
    else if (k === 'c') quickBar?.center();
    else if (k === 'o') autoOrient();
    else if ((k === 'delete' || k === 'backspace') && editing) ed.remove();
    else done = false;
    if (done) e.preventDefault();
  }

  let box = $state();
  let failed = $state(false);
  let loading = $state(true);
  let noPlaceholder = $state(false);
  // shown while the 3D view loads (plate image of the 3MF, otherwise e.g. the image of the last slice)
  const waitImage = $derived(placeholder && !noPlaceholder ? placeholder : fallback);
  let api = null;
  // draws the next frame (render on demand); every change of the scene must call it
  let invalidate = () => {};
  const DEFAULT_COLOR = '#c9ccd1';

  export function snapshot(size = 300) {
    return api?.snapshot(size) ?? null;
  }

  // command to the editor: rotate(axis, deg), scale(%), moveTo(x, y), arrange(), duplicate(n), remove(), reset(), setMode(m),
  // undo(), redo(), select(i)
  export function act(name, ...args) {
    return api?.editor?.[name]?.(...args);
  }

  export function canEdit() {
    return !!api?.editor;
  }

  // command to the paint core: setLayer, setTool, setState, setRadius, undo, clear
  export function paintAct(name, ...args) {
    return api?.painter?.[name]?.(...args);
  }

  export function canPaint() {
    return !!api?.painter?.available;
  }

  /** Cut: split the chosen object at height z (mm above its bottom) → {lower, upper, rings, open} */
  export async function cut(z) {
    const obj = api?.editor?.cutObject();
    if (!obj) return null;
    const THREE = await import('three');
    const { trianglesOf, cutMesh } = await import('../lib/cut.js');
    const pos = trianglesOf(THREE, obj, api.root);
    let min = Infinity;
    for (let i = 2; i < pos.length; i += 3) min = Math.min(min, pos[i]);
    return cutMesh(THREE, pos, min + z);
  }

  /** Smart settings (lib/detect.js) for what the view shows now; marks overhangs red. null without a model.
   *  limits: the printer's measured overhang and bridge limits for the material ({overhang_angle, bridge_length},
   *  calibration K3), otherwise the fixed ones. */
  export async function detect(limits = null) {
    if (!api) return null;
    const THREE = await import('three');
    const { trianglesOf } = await import('../lib/cut.js');
    const { analyze, markTriangles, smartLimits } = await import('../lib/detect.js');
    if (!api) return null;
    api.setOverhangs([]); // the marks themselves must not count
    const parts = (api.editor ? api.editor.objects() : [api.root]).map((o) => trianglesOf(THREE, o, api.root));
    const pos = new Float32Array(parts.reduce((a, x) => a + x.length, 0));
    let o = 0;
    for (const x of parts) {
      pos.set(x, o);
      o += x.length;
    }
    const { angle, bridge } = smartLimits(limits);
    const res = analyze(pos, { angle, bridge });
    api.setOverhangs(res ? markTriangles(pos, res) : [], pos);
    if (!res) return null;
    const { supports, adhesion, overhang, footprint, height, regions } = res;
    return { supports, adhesion, overhang, footprint, height, regions };
  }

  /** Automatic orientation (Feature 7, lib/orient.js in a worker): lay each object on its own so it needs as
   *  little support as possible and stands safely. all: every object (opening a file), otherwise the chosen
   *  one or all. strict: only when clearly better (opening a file). limits: as for detect(). One undo step.
   *  Returns {turned, overhang, before, steadier} (overhang in mm² of the objects worked on), null without objects. */
  export async function orientBest({ all = true, strict = true, limits = null } = {}) {
    const ed = api?.editor;
    if (!ed) return null;
    const idx = all ? ed.objects().map((_, i) => i) : ed.targetIndices();
    if (!idx.length) return null;
    const THREE = await import('three');
    const { trianglesOf } = await import('../lib/cut.js');
    const { orient } = await import('../lib/orient.js');
    const { smartLimits } = await import('../lib/detect.js');
    if (!api) return null;
    const objs = ed.objects();
    const list = idx.map((i) => trianglesOf(THREE, objs[i], api.root));
    const { angle, bridge } = smartLimits(limits);
    const res = await orient(list, { strict, angle, bridge });
    if (!api || api.editor !== ed || ed.objects()[idx[0]] !== objs[idx[0]]) return null; // changed meanwhile
    const turn = idx.map((index, k) => ({ index, r: res[k]?.rotation })).filter((x) => x.r);
    if (turn.length) ed.turn(turn);
    const sum = (f) => res.reduce((a, x) => a + (x ? f(x) : 0), 0);
    return {
      turned: turn.length,
      overhang: sum((x) => x.overhang),
      before: sum((x) => x.before),
      steadier: res.some((x) => x?.steadier),
    };
  }

  // the button ("Automatisch ausrichten"): turns and says what it did
  let orienting = $state(false);
  export async function autoOrient() {
    if (orienting) return null;
    orienting = true;
    try {
      const r = await orientBest({ all: false, strict: false });
      if (!r) return null;
      const cm = (mm2) => (Math.round(mm2 / 10) / 10).toLocaleString(i18n.lang);
      if (!r.turned) toast(t('orient.already'));
      else if (r.before > r.overhang)
        toast(t('orient.done', { before: cm(r.before), after: cm(r.overhang) }), { ms: 4000 });
      else toast(t('orient.steadier'), { ms: 4000 });
      return r;
    } catch (e) {
      console.warn('orient', e);
      toast(t('orient.failed'), { kind: 'error' });
      return null;
    } finally {
      orienting = false;
    }
  }

  /** "Löcher verstärken" (lib/holes.js): find the bores of the chosen object and put a ring modifier around
   *  each that has none yet. Says what it did; returns {found, added, known, full} or null. */
  export async function reinforceHoles() {
    const ed = api?.editor;
    const obj = ed?.partsObject();
    if (!obj) return null;
    try {
      const THREE = await import('three');
      const { trianglesOf } = await import('../lib/cut.js');
      const { findHoles } = await import('../lib/holes.js');
      await new Promise((r) => setTimeout(r, 0)); // let the button show that it works
      if (!api || api.editor !== ed || ed.partsObject() !== obj) return null; // changed meanwhile
      const holes = findHoles(trianglesOf(THREE, obj, api.root));
      const fmt = (v) => v.toLocaleString(i18n.lang, { maximumFractionDigits: 1 });
      const r = ed.addHoleRings(holes, (h) => t('holes.name', { d: fmt(h.d) }));
      if (!r.found) toast(t('holes.none'));
      else if (!r.added && !r.full) toast(t('holes.all_known', { n: r.found }));
      else if (r.full) toast(t('holes.full', { n: r.added, left: r.full }), { ms: 5000 });
      else toast(t('holes.added', { n: r.added }));
      return r;
    } catch (e) {
      console.warn('holes', e);
      toast(t('holes.failed'), { kind: 'error' });
      return null;
    }
  }

  /** Show or hide the red overhang marks. */
  export function showOverhangs(on) {
    api?.overhangVisible(on);
  }

  export function currentEdit() {
    return api?.editor?.current() ?? null;
  }

  let ready = $state(false);
  $effect(() => {
    const on = editing;
    if (ready) api?.setEditing?.(on);
  });
  $effect(() => {
    const on = painting;
    if (ready) api?.setPainting?.(on);
  });
  // materials of the model per filament (1-based), so a changed colour (other spool, printer state arriving
  // later) shows without reloading the model
  const filamentMats = [];
  function paintMaterials(list) {
    // painted meshes show vertex colours on a white material (lib/painter.js), the palette covers those
    for (const { mat, n } of filamentMats)
      if (!mat.vertexColors) mat.color.set(list[n - 1] || list[0] || DEFAULT_COLOR);
  }
  $effect(() => {
    const list = colors;
    if (!ready) return;
    paintMaterials(list);
    api?.painter?.setPalette(list);
    invalidate();
  });

  onMount(() => {
    let disposed = false;
    let cleanup = () => {};
    (async () => {
      try {
        // code and model at the same time (no waterfall: import, then controls, then download)
        const get = (u) => fetch(u, { headers: { 'X-Plateful': '1' }, credentials: 'same-origin' });
        const [THREE, { OrbitControls }, buf, sceneInfo, { createEditor, fromM12 }, { createPainter }] =
          await Promise.all([
            import('three'),
            import('three/examples/jsm/controls/OrbitControls.js'),
            get(url).then((res) => {
              if (!res.ok) throw new Error(`http ${res.status}`);
              return res.arrayBuffer();
            }),
            sceneUrl ? get(sceneUrl).then((r2) => (r2.ok ? r2.json() : null)) : null,
            import('../lib/editor.js'),
            import('../lib/painter.js'),
          ]);
        if (disposed) return;
        const object = await parse(THREE, buf, ext, colors, sceneInfo);
        if (disposed) return;
        cleanup = mount(THREE, OrbitControls, object, sceneInfo, createEditor, fromM12, createPainter);
        ready = true;
        loading = false;
        onready?.();
      } catch (e) {
        console.warn('Vorschau', e);
        failed = true;
        loading = false;
        onfail?.(e);
      }
    })();
    return () => {
      disposed = true;
      cleanup();
    };
  });

  async function parse(THREE, buf, ext, colors, sceneInfo) {
    const material = (hex, n = 1) => {
      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(hex || DEFAULT_COLOR),
        roughness: 0.62,
        metalness: 0.02,
      });
      filamentMats.push({ mat, n });
      return mat;
    };
    if (ext === '.stl') {
      const { STLLoader } = await import('three/examples/jsm/loaders/STLLoader.js');
      const geo = new STLLoader().parse(buf);
      return new THREE.Mesh(geo, material(colors[0]));
    }
    if (ext === '.obj') {
      const { OBJLoader } = await import('three/examples/jsm/loaders/OBJLoader.js');
      const obj = new OBJLoader().parse(new TextDecoder().decode(buf));
      obj.traverse((m) => m.isMesh && (m.material = material(colors[0])));
      return obj;
    }
    // our own reader first: knows Bambu/Orca projects (meshes in 3D/Objects, filament per object)
    // and returns the meshes so they can be painted on. Otherwise the Three.js loader (e.g. colour groups).
    // Only the objects of the plate shown are read (the others stay empty), in a worker.
    try {
      const { load3mf } = await import('../lib/threemf.js');
      const items = sceneInfo?.items?.length ? sceneInfo.items.map((it) => it.index) : null;
      return await load3mf(THREE, buf, (ext) => material(colors[ext - 1] ?? colors[0], ext), { items });
    } catch (e) {
      console.info('3MF through the Three.js loader', e?.message);
    }
    const { ThreeMFLoader } = await import('three/examples/jsm/loaders/3MFLoader.js');
    const obj = new ThreeMFLoader().parse(buf);
    // without own colours in the 3MF: colour 1 of the project
    let n = 0;
    obj.traverse((m) => {
      if (!m.isMesh) return;
      n += 1;
      const mats = Array.isArray(m.material) ? m.material : [m.material];
      const plain = mats.every(
        (x) => !x || (x.color && x.color.getHexString() === 'ffffff' && !m.geometry.attributes.color),
      );
      if (plain) m.material = material(colors[0]);
      else
        for (const x of mats) {
          if (x && 'roughness' in x) x.roughness = 0.62;
        }
    });
    if (!n) throw new Error('leer');
    return obj;
  }

  // templates per source (without own placement) and start placement in bed coordinates
  function sourcesFor(THREE, object, sceneInfo, fromM12) {
    if (ext !== '.3mf') {
      const b = new THREE.Box3().setFromObject(object, true);
      const m = new THREE.Matrix4().makeTranslation(
        bed / 2 - (b.min.x + b.max.x) / 2,
        bed / 2 - (b.min.y + b.max.y) / 2,
        -b.min.z,
      );
      return { sources: [{ src: 0, object }], initial: [{ src: 0, m }] };
    }
    const kids = object.children;
    if (!sceneInfo?.items?.length || kids.length !== sceneInfo.item_count) return null;
    const sources = [];
    const initial = [];
    // project for another bed (X1 on the U1): place it the same relative to the bed centre, as when slicing
    // (engine/scene.py rebase_project)
    const [bw, bd] = sceneInfo.bed_known && sceneInfo.bed ? sceneInfo.bed : [bed, bed];
    const dx = (bed - bw) / 2;
    const dy = (bed - bd) / 2;
    for (const it of sceneInfo.items) {
      const t = kids[it.index].clone();
      t.position.set(0, 0, 0);
      t.quaternion.identity();
      t.scale.set(1, 1, 1);
      t.updateMatrix();
      sources.push({ src: it.index, object: t, name: it.name || '' });
      const m = [...it.m];
      m[9] += dx;
      m[10] += dy;
      initial.push({ src: it.index, m: fromM12(THREE, m) });
    }
    return { sources, initial };
  }

  function mount(THREE, OrbitControls, object, sceneInfo, createEditor, fromM12, createPainter) {
    // no preserveDrawingBuffer: snapshot() reads the canvas right after render(), in the same task
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    box.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    // print files are Z-up, Three.js is Y-up; root = bed coordinates (0/0 front left)
    const root = new THREE.Group();
    root.rotation.x = -Math.PI / 2;
    scene.add(root);

    const camera = new THREE.PerspectiveCamera(35, 1, 0.5, 5000);
    const controls = new OrbitControls(camera, renderer.domElement);
    const css0 = getComputedStyle(box);
    const placed = sourcesFor(THREE, object, sceneInfo, fromM12);
    let editor = null;
    let painter = null;
    if (placed) {
      root.position.set(-bed / 2, 0, bed / 2);
      root.updateMatrixWorld(true);
      editor = createEditor(THREE, {
        root,
        bed,
        camera,
        dom: renderer.domElement,
        controls,
        ...placed,
        accent: css0.getPropertyValue('--accent').trim(),
        onchange: (e) => {
          invalidate();
          editorEvent(e);
        },
        onredraw: () => invalidate(),
      });
      if (edit?.length) editor.restore(edit);
      // a single object (e.g. a 3MF placed off-centre) starts in the middle of the bed; not over a restored edit
      // and not in a project with several plates (editing there prints only this plate)
      else if (!multiPlate) editor.centerSingle();
      {
        // too big when opened: the quick bar suggests "Fit to bed"
        const st = editor.state();
        quickInfo = st.info;
        quickOutside = st.outside;
        const b = editor.bounds();
        quickSize = { w: b.max.x - b.min.x, d: b.max.y - b.min.y, h: b.max.z - b.min.z };
        hasEditor = true;
      }
      // painting: STL/OBJ and 3MF through our own reader (mesh and triangle order as in the file)
      {
        painter = createPainter(THREE, {
          sources: placed.sources,
          objects: () => editor.objects(),
          camera,
          dom: renderer.domElement,
          controls,
          root,
          palette: colors,
          accent: css0.getPropertyValue('--accent').trim(),
          onchange: (e) => {
            invalidate();
            onpaint?.(e);
          },
        });
        if (!painter.available) {
          painter.dispose();
          painter = null;
        } else if (paint?.length) painter.restore(paint);
      }
    } else {
      // unknown structure: only display it, centred on the bed
      root.add(object);
      root.updateMatrixWorld(true);
      const bb0 = new THREE.Box3().setFromObject(root);
      const c0 = bb0.getCenter(new THREE.Vector3());
      root.position.x -= c0.x;
      root.position.z -= c0.z;
      root.position.y -= bb0.min.y;
    }
    root.updateMatrixWorld(true);

    const worldBounds = () =>
      editor ? editor.bounds().applyMatrix4(root.matrixWorld) : new THREE.Box3().setFromObject(root);
    let bb = worldBounds();
    let size = bb.getSize(new THREE.Vector3());
    let radius = Math.max(size.x, size.y, size.z, 20) * 0.75;
    const target = bb.getCenter(new THREE.Vector3());

    // build plate
    const css = getComputedStyle(box);
    const plateColor = css.getPropertyValue('--plate').trim() || '#3a3d42';
    const lineColor = css.getPropertyValue('--plate-line').trim() || '#565a61';
    const plate = new THREE.Mesh(
      new THREE.BoxGeometry(bed, 1.2, bed),
      new THREE.MeshStandardMaterial({ color: plateColor, roughness: 0.9 }),
    );
    plate.position.y = -0.61;
    scene.add(plate);
    const grid = new THREE.GridHelper(bed, Math.round(bed / 20), lineColor, lineColor);
    grid.position.y = 0.02;
    grid.material.transparent = true;
    grid.material.opacity = 0.45;
    scene.add(grid);
    const front = bedFront(THREE, {
      bed,
      accent: css.getPropertyValue('--accent').trim(),
      text: t('layers.front'),
      textColor: css.getPropertyValue('--text-2').trim(),
    });
    scene.add(front);

    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f99, 1.6));
    const key = new THREE.DirectionalLight(0xffffff, 1.9);
    key.position.set(1, 1.6, 1.2).multiplyScalar(radius * 4);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xffffff, 0.7);
    rim.position.set(-1.2, 0.8, -1).multiplyScalar(radius * 4);
    scene.add(rim);

    const home = () => {
      const d = (radius / Math.tan((camera.fov * Math.PI) / 360)) * 1.25;
      camera.position.set(target.x + d * 0.62, target.y + d * 0.55, target.z + d * 0.75);
      camera.lookAt(target);
      controls.target.copy(target);
    };
    const frameAll = (whole) => {
      bb = worldBounds();
      size = bb.getSize(new THREE.Vector3());
      if (whole) {
        target.set(0, Math.min(size.y, bed) / 4, 0);
        radius = bed * 0.4;
      } else {
        bb.getCenter(target);
        radius = Math.max(size.x, size.y, size.z, 20) * 0.75;
      }
      controls.minDistance = Math.min(radius * 0.8, 40);
      home();
    };
    frameAll(false);

    controls.enableDamping = true;
    controls.enablePan = false;
    controls.maxDistance = Math.max(bed * 2.2, radius * 6);
    controls.maxPolarAngle = Math.PI * 0.49;

    // render on demand: camera moves (controls 'change', also while the damping runs out), pointer on the canvas
    // (hover marks and brush of editor/painter), resize and every command to editor/painter (proxies below)
    const frames = renderOnDemand({ renderer, scene, camera, controls });
    invalidate = frames.invalidate;
    const render = frames.render;
    const dom = renderer.domElement;
    const POINTER = ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'pointerleave', 'wheel'];
    const onPointer = frames.invalidate;
    for (const ev of POINTER) dom.addEventListener(ev, onPointer, { passive: true });
    if (import.meta.env.DEV) dom.__frames = frames.frames;
    const resize = () => {
      const w = box.clientWidth;
      const h = box.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      render(); // setSize clears the canvas: draw at once, not a frame later
    };
    const ro = new ResizeObserver(resize);
    ro.observe(box);
    resize();
    // every command to editor/painter may change the scene (page, quick bar, keyboard, panels): redraw after it,
    // and once more when an async command has finished
    const redrawAfter = (target) =>
      new Proxy(target, {
        get(obj, key) {
          const v = obj[key];
          if (typeof v !== 'function') return v;
          return (...args) => {
            const out = v.apply(obj, args);
            invalidate();
            if (out && typeof out.then === 'function') out.then(invalidate, invalidate);
            return out;
          };
        },
      });

    // overhangs: red marks, drawn through the model so they show from above too
    const overhangMat = new THREE.MeshBasicMaterial({
      color: 0xff3b30,
      transparent: true,
      opacity: 0.55,
      depthTest: false,
      side: THREE.DoubleSide,
    });
    let overhangs = null;
    let overhangOn = true;

    let wasEditing = false;
    let wasPainting = false;
    api = {
      setOverhangs(tris, pos) {
        if (overhangs) {
          root.remove(overhangs);
          overhangs.geometry.dispose();
          overhangs = null;
          invalidate();
        }
        if (!tris.length) return;
        const arr = new Float32Array(tris.length * 9);
        tris.forEach((t, i) => arr.set(pos.subarray(t * 9, t * 9 + 9), i * 9));
        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.BufferAttribute(arr, 3));
        overhangs = new THREE.Mesh(geo, overhangMat);
        overhangs.renderOrder = 10;
        overhangs.visible = overhangOn;
        root.add(overhangs);
        invalidate();
      },
      overhangVisible(on) {
        overhangOn = on;
        if (overhangs) overhangs.visible = on;
        invalidate();
      },
      editor: editor && redrawAfter(editor),
      painter: painter && redrawAfter(painter),
      root,
      setPainting(on) {
        if (!painter || on === wasPainting) return;
        wasPainting = on;
        painter.setEnabled(on);
        invalidate();
      },
      setEditing(on) {
        if (!editor || on === wasEditing) return;
        wasEditing = on;
        editor.setEnabled(on);
        controls.enablePan = on;
        frameAll(on);
        invalidate();
      },
      snapshot(px) {
        // fixed view without a plate, transparent background
        const keep = { pos: camera.position.clone(), aspect: camera.aspect, w: box.clientWidth, h: box.clientHeight };
        plate.visible = false;
        grid.visible = false;
        front.visible = false;
        if (overhangs) overhangs.visible = false;
        renderer.setPixelRatio(1);
        renderer.setSize(px, px, false);
        camera.aspect = 1;
        camera.updateProjectionMatrix();
        const sb = worldBounds();
        const sc = sb.getCenter(new THREE.Vector3());
        const ss = sb.getSize(new THREE.Vector3());
        const sr = Math.max(ss.x, ss.y, ss.z, 20) * 0.75;
        const d = (sr / Math.tan((camera.fov * Math.PI) / 360)) * 1.05;
        camera.position.set(sc.x + d * 0.6, sc.y + d * 0.5, sc.z + d * 0.7);
        camera.lookAt(sc);
        render();
        const data = renderer.domElement.toDataURL('image/png');
        plate.visible = true;
        grid.visible = true;
        front.visible = true;
        if (overhangs) overhangs.visible = overhangOn;
        renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
        camera.position.copy(keep.pos);
        camera.lookAt(controls.target);
        resize();
        render();
        return data;
      },
    };

    return () => {
      frames.stop();
      invalidate = () => {};
      for (const ev of POINTER) dom.removeEventListener(ev, onPointer);
      ro.disconnect();
      painter?.dispose();
      editor?.dispose();
      overhangMat.dispose();
      controls.dispose();
      renderer.dispose();
      scene.traverse((o) => {
        o.geometry?.dispose();
        const m = o.material;
        (Array.isArray(m) ? m : m ? [m] : []).forEach((x) => x.dispose());
      });
      renderer.domElement.remove();
      api = null;
    };
  }
</script>

<svelte:window onkeydown={onKey} />

{#if showQuick}
  <QuickEdit
    bind:this={quickBar}
    act={(name, ...args) => api?.editor?.[name]?.(...args)}
    mode={() => api?.editor?.mode ?? 'move'}
    info={quickInfo}
    outside={quickOutside}
    size={quickSize}
    changed={quickChanged}
    {bed}
    {multiPlate}
    bind:editing
    bind:full={editFull}
    bind:tool={quickTool}
    onorient={autoOrient}
    {orienting}
  />
{/if}

<div class="view" bind:this={box}>
  {#if failed}
    {#if fallback}<img src={fallback} alt="" />{/if}
  {:else if loading}
    {#if waitImage}<img src={waitImage} alt="" class="dim" onerror={() => (noPlaceholder = true)} />{/if}
    <span class="spinner" aria-hidden="true"></span>
  {:else}
    <span class="bedsize">{bed} × {bed} mm</span>
  {/if}
</div>

<style>
  .view {
    --plate: #3b3e44;
    --plate-line: #5c6068;
    position: relative;
    width: 100%;
    aspect-ratio: 4 / 3;
    max-height: 56dvh;
    border-radius: var(--r-lg);
    overflow: hidden;
    background: radial-gradient(120% 90% at 50% 20%, var(--surface) 0%, var(--fill) 100%);
    touch-action: none;
  }
  .view :global(canvas) {
    display: block;
    width: 100% !important;
    height: 100% !important;
  }
  img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: contain;
    padding: 12%;
  }
  .dim {
    opacity: 0.8;
  }
  .bedsize {
    position: absolute;
    left: 10px;
    bottom: 8px;
    font-size: 12px;
    color: var(--text-2, var(--muted));
    pointer-events: none;
  }
  .spinner {
    position: absolute;
    left: 50%;
    top: 50%;
    width: 28px;
    height: 28px;
    margin: -14px;
    border-radius: 50%;
    border: 3px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
