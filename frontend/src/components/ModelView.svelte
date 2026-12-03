<script>
  // 3D-Vorschau eines Modells auf der Druckplatte (Three.js, erst bei Bedarf geladen).
  // Drehen mit Finger/Maus, zoomen mit zwei Fingern/Rad. snapshot() liefert ein Vorschaubild für den Drucker.
  import { onMount } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { bedFront } from '../lib/bedFront.js';

  // sceneUrl: Objekte der Platte (GET /api/files/{id}/scene); editing: Bearbeiten in 3D (lib/editor.js),
  // edit: Bearbeitung, die beim Laden wiederhergestellt wird; onedit({edit, outside, info}) meldet Änderungen.
  // painting: Malen (lib/painter.js), paint: Malerei zum Wiederherstellen, onpaint({paint, version, colors, canUndo}).
  let {
    url, ext, bed = 256, colors = [], fallback = '', sceneUrl = '', editing = false, edit = null,
    painting = false, paint = null, onready, onfail, onedit, onpaint,
  } = $props();

  let box = $state();
  let failed = $state(false);
  let loading = $state(true);
  let api = null;

  export function snapshot(size = 300) {
    return api?.snapshot(size) ?? null;
  }

  // Befehl an den Editor: rotate(axis, deg), scale(%), moveTo(x, y), arrange(), duplicate(n), remove(), reset(), setMode(m)
  export function act(name, ...args) {
    return api?.editor?.[name]?.(...args);
  }

  export function canEdit() {
    return !!api?.editor;
  }

  // Befehl an den Mal-Kern: setLayer, setTool, setState, setRadius, undo, clear
  export function paintAct(name, ...args) {
    return api?.painter?.[name]?.(...args);
  }

  export function canPaint() {
    return !!api?.painter?.available;
  }

  /** Schneiden: gewähltes Objekt bei Höhe z (mm über seiner Unterseite) teilen → {lower, upper, rings, open} */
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
  $effect(() => {
    const list = colors;
    if (ready) api?.painter?.setPalette(list);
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
        const object = await parse(THREE, buf, ext, colors);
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

  async function parse(THREE, buf, ext, colors) {
    const material = (hex) =>
      new THREE.MeshStandardMaterial({ color: new THREE.Color(hex || '#c9ccd1'), roughness: 0.62, metalness: 0.02 });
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
    // Zuerst der eigene Leser: kennt Bambu-/Orca-Projekte (Netze in 3D/Objects, Filament je Objekt)
    // und liefert die Netze so, dass man darauf malen kann. Sonst der Three.js-Loader (z. B. Farbgruppen).
    try {
      const { parse3mf } = await import('../lib/threemf.js');
      return parse3mf(THREE, buf, (ext) => material(colors[ext - 1] ?? colors[0]));
    } catch (e) {
      console.info('3MF über den Three.js-Loader', e?.message);
    }
    const { ThreeMFLoader } = await import('three/examples/jsm/loaders/3MFLoader.js');
    const obj = new ThreeMFLoader().parse(buf);
    // Ohne eigene Farben im 3MF: Farbe 1 des Projekts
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

  // Vorlagen je Quelle (ohne eigene Lage) und Startlage in Bettkoordinaten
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
    // Projekt für ein anderes Bett (X1 auf dem U1): relativ zur Bettmitte gleich legen, wie beim Slicen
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
      sources.push({ src: it.index, object: t });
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
    // Druckdateien sind Z-oben, Three.js ist Y-oben; root = Bettkoordinaten (0/0 vorne links)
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
        onchange: (e) => onedit?.(e),
      });
      if (edit?.length) editor.restore(edit);
      // Malen: STL/OBJ und 3MF über den eigenen Leser (Netz und Dreiecksreihenfolge wie in der Datei)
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
      // unbekannte Struktur: nur anzeigen, mittig aufs Bett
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

    // Druckplatte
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

    let wasEditing = false;
    let wasPainting = false;
    api = {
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
        // feste Ansicht ohne Platte, transparenter Hintergrund
        const keep = { pos: camera.position.clone(), aspect: camera.aspect, w: box.clientWidth, h: box.clientHeight };
        plate.visible = false;
        grid.visible = false;
        front.visible = false;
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

<div class="view" bind:this={box}>
  {#if failed}
    {#if fallback}<img src={fallback} alt="" />{/if}
  {:else if loading}
    {#if fallback}<img src={fallback} alt="" class="dim" />{/if}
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
    opacity: 0.5;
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
