<script>
  // 3D preview of a model on the build plate (Three.js, loaded only when needed).
  // Rotate with finger/mouse, zoom with two fingers/wheel. snapshot() returns a preview image for the printer.
  import { onMount } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { bedFront } from '../lib/bedFront.js';
  import QuickEdit from './QuickEdit.svelte';

  // sceneUrl: objects of the plate (GET /api/files/{id}/scene); editing: edit in 3D (lib/editor.js),
  // edit: edit restored when loading; onedit({edit, outside, info}) reports changes.
  // painting: paint (lib/painter.js), paint: painting to restore, onpaint({paint, version, colors, canUndo}).
  // quick: show the quick bar (components/QuickEdit.svelte) and the keyboard shortcuts; it switches `editing`
  // on itself. editFull: start tab of the full EditPanel ('' = closed, shown by the page), set by "More …".
  // multiPlate: project with several plates (only this one is printed after editing).
  let {
    url, ext, bed = 256, colors = [], fallback = '', placeholder = '', sceneUrl = '', editing = $bindable(false), edit = null,
    painting = false, paint = null, onready, onfail, onedit, onpaint, quick = false, editFull = $bindable(''), multiPlate = false,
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

  /** Smart settings (lib/detect.js) for what the view shows now; marks overhangs red. null without a model. */
  export async function detect() {
    if (!api) return null;
    const THREE = await import('three');
    const { trianglesOf } = await import('../lib/cut.js');
    const { analyze, markTriangles } = await import('../lib/detect.js');
    if (!api) return null;
    api.setOverhangs([]); // the marks themselves must not count
    const parts = (api.editor ? api.editor.objects() : [api.root]).map((o) => trianglesOf(THREE, o, api.root));
    const pos = new Float32Array(parts.reduce((a, x) => a + x.length, 0));
    let o = 0;
    for (const x of parts) {
      pos.set(x, o);
      o += x.length;
    }
    const res = analyze(pos);
    api.setOverhangs(res ? markTriangles(pos, res) : [], pos);
    if (!res) return null;
    const { supports, adhesion, overhang, footprint, height, regions } = res;
    return { supports, adhesion, overhang, footprint, height, regions };
  }

  /** Best orientation (STL/OBJ with one object): turn it onto the face with the fewest overhangs.
   *  Returns {overhang, before} when it turned, otherwise null. */
  export async function orientBest() {
    const objs = api?.editor?.objects() ?? [];
    if (objs.length !== 1) return null;
    const THREE = await import('three');
    const { trianglesOf } = await import('../lib/cut.js');
    const { bestOrientation } = await import('../lib/detect.js');
    const { toM12 } = await import('../lib/editor.js');
    if (!api) return null;
    const obj = objs[0];
    const pos = trianglesOf(THREE, obj, api.root);
    const b = bestOrientation(pos);
    if (!b || !api) return null;
    const r = b.rotation;
    let cx = 0, cy = 0, cz = 0;
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < pos.length; i += 3) {
      for (let k = 0; k < 3; k++) {
        lo[k] = Math.min(lo[k], pos[i + k]);
        hi[k] = Math.max(hi[k], pos[i + k]);
      }
    }
    [cx, cy, cz] = [0, 1, 2].map((k) => (lo[k] + hi[k]) / 2);
    let minZ = Infinity;
    for (let i = 0; i < pos.length; i += 3) {
      const z = r[6] * (pos[i] - cx) + r[7] * (pos[i + 1] - cy) + r[8] * (pos[i + 2] - cz);
      if (z < minZ) minZ = z;
    }
    const R = new THREE.Matrix4().set(r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, 0, 0, 0, 1);
    const m = new THREE.Matrix4().makeTranslation(cx, cy, -minZ)
      .multiply(R)
      .multiply(new THREE.Matrix4().makeTranslation(-cx, -cy, -cz))
      .multiply(obj.matrix);
    api.editor.restore([{ src: obj.userData.src, m: toM12(m) }]);
    return { overhang: b.overhang, before: b.before };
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
    for (const { mat, n } of filamentMats) if (!mat.vertexColors) mat.color.set(list[n - 1] || list[0] || DEFAULT_COLOR);
  }
  $effect(() => {
    const list = colors;
    if (!ready) return;
    paintMaterials(list);
    api?.painter?.setPalette(list);
  });

  onMount(() => {
    let disposed = false;
    let cleanup = () => {};
    (async () => {
      try {
        const THREE = await import('three');
        const { OrbitControls } = await import('three/examples/jsm/controls/OrbitControls.js');
        const res = await fetch(url, { headers: { 'X-Plateful': '1' }, credentials: 'same-origin' });
        if (!res.ok) throw new Error(`http ${res.status}`);
        const buf = await res.arrayBuffer();
        let sceneInfo = null;
        if (sceneUrl) {
          const r2 = await fetch(sceneUrl, { headers: { 'X-Plateful': '1' }, credentials: 'same-origin' });
          if (r2.ok) sceneInfo = await r2.json();
        }
        if (disposed) return;
        const object = await parse(THREE, buf, ext, colors, sceneInfo);
        if (disposed) return;
        const { createEditor, fromM12 } = await import('../lib/editor.js');
        const { createPainter } = await import('../lib/painter.js');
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
      const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(hex || DEFAULT_COLOR), roughness: 0.62, metalness: 0.02 });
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
      const plain = mats.every((x) => !x || (x.color && x.color.getHexString() === 'ffffff' && !m.geometry.attributes.color));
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
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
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
        root, bed, camera, dom: renderer.domElement, controls, ...placed,
        accent: css0.getPropertyValue('--accent').trim(),
        onchange: editorEvent,
      });
      if (edit?.length) editor.restore(edit);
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
          sources: placed.sources, objects: () => editor.objects(), camera, dom: renderer.domElement, controls, root,
          palette: colors, accent: css0.getPropertyValue('--accent').trim(),
          onchange: (e) => onpaint?.(e),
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
    const front = bedFront(THREE, { bed, accent: css.getPropertyValue('--accent').trim(), text: t('layers.front'), textColor: css.getPropertyValue('--text-2').trim() });
    scene.add(front);

    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f99, 1.6));
    const key = new THREE.DirectionalLight(0xffffff, 1.9);
    key.position.set(1, 1.6, 1.2).multiplyScalar(radius * 4);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xffffff, 0.7);
    rim.position.set(-1.2, 0.8, -1).multiplyScalar(radius * 4);
    scene.add(rim);

    const home = () => {
      const d = radius / Math.tan((camera.fov * Math.PI) / 360) * 1.25;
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

    let frame = 0;
    let running = true;
    const render = () => renderer.render(scene, camera);
    const loop = () => {
      if (!running) return;
      controls.update();
      render();
      frame = requestAnimationFrame(loop);
    };
    const resize = () => {
      const w = box.clientWidth;
      const h = box.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(box);
    resize();
    loop();

    // overhangs: red marks, drawn through the model so they show from above too
    const overhangMat = new THREE.MeshBasicMaterial({
      color: 0xff3b30, transparent: true, opacity: 0.55, depthTest: false, side: THREE.DoubleSide,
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
      },
      overhangVisible(on) {
        overhangOn = on;
        if (overhangs) overhangs.visible = on;
      },
      editor,
      painter,
      root,
      setPainting(on) {
        if (!painter || on === wasPainting) return;
        wasPainting = on;
        painter.setEnabled(on);
      },
      setEditing(on) {
        if (!editor || on === wasEditing) return;
        wasEditing = on;
        editor.setEnabled(on);
        controls.enablePan = on;
        frameAll(on);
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
      running = false;
      cancelAnimationFrame(frame);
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
  <QuickEdit bind:this={quickBar} act={(name, ...args) => api?.editor?.[name]?.(...args)} mode={() => api?.editor?.mode ?? 'move'}
             info={quickInfo} outside={quickOutside} size={quickSize} changed={quickChanged} {bed} {multiPlate}
             bind:editing bind:full={editFull} bind:tool={quickTool} />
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
