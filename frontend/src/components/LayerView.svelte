<script>
  // Layer preview of the finished slice result (format: backend/app/engine/layers.py).
  // All segments are in one buffer; the slider only shows the layers up to the chosen one.
  import { onMount } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { bedFront } from '../lib/bedFront.js';
  import { api } from '../lib/api.js';
  import Segmented from './Segmented.svelte';
  import { renderOnDemand } from '../lib/renderOnDemand.js';
  import {
    toolColors,
    usedTools,
    filamentLegend,
    pickMode,
    rememberMode,
    loadModes,
    saveModes,
  } from '../lib/layerColors.js';

  // filaments: per filament { color, type, slot } of the slot it was mapped to (lib/layerColors.js). The G-code only
  // knows Orca's default colour (single-colour STL) or the colours saved in the 3MF, not what is loaded in the printer.
  let { sliceId, bed = 256, filaments = [] } = $props();

  // colours per feature as in Orca (order = TYPES in the backend)
  const TYPE_COLORS = [
    '#ff7d38',
    '#ffe7a0',
    '#2b5ce6',
    '#b03029',
    '#9654cc',
    '#f04040',
    '#66b8ff',
    '#4d80ba',
    '#e6e6e6',
    '#ff9f80',
    '#3fbf5f',
    '#00876e',
    '#b3e3ab',
    '#8a8a8a',
  ];
  const TYPE_KEYS = [
    'outer_wall',
    'inner_wall',
    'overhang',
    'sparse_infill',
    'solid_infill',
    'top',
    'bottom',
    'bridge',
    'gap',
    'ironing',
    'support',
    'skirt',
    'prime_tower',
    'other',
  ];

  let box = $state();
  let loading = $state(true);
  let failed = $state(false);
  let total = $state(0);
  let layer = $state(0);
  let mode = $state('type');
  let multi = $state(false); // more than one filament in the G-code
  let used = $state([]); // tools that occur
  let gcodeColors = $state([]);
  const legend = $derived(filamentLegend(filaments, gcodeColors, used));
  let zs = $state([]);
  let present = $state([]); // which features occur
  let ctl = null;
  let ready = $state(false); // view built: effects run again after that

  onMount(() => {
    let disposed = false;
    let cleanup = () => {};
    (async () => {
      try {
        // code and layers at the same time (no waterfall: import, then controls, then download)
        const [THREE, { OrbitControls }, buf] = await Promise.all([
          import('three'),
          import('three/examples/jsm/controls/OrbitControls.js'),
          api(`/slices/${sliceId}/layers.bin`, { raw: true }).then((res) => {
            if (!res.ok) throw new Error(`http ${res.status}`);
            return res.arrayBuffer();
          }),
        ]);
        if (disposed) return;
        const data = decode(buf);
        cleanup = mount(THREE, OrbitControls, data);
        loading = false;
      } catch (e) {
        console.warn('Layer preview', e);
        failed = true;
        loading = false;
      }
    })();
    return () => {
      disposed = true;
      cleanup();
    };
  });

  function decode(buf) {
    const dv = new DataView(buf);
    const magic = String.fromCharCode(...new Uint8Array(buf, 0, 4));
    if (magic !== 'PLL2') throw new Error('format');
    const L = dv.getUint32(4, true);
    const N = dv.getUint32(8, true);
    const lz = new Float32Array(L);
    const start = new Uint32Array(L + 1);
    for (let i = 0; i < L; i++) {
      lz[i] = dv.getFloat32(12 + 8 * i, true);
      start[i] = dv.getUint32(16 + 8 * i, true);
    }
    start[L] = N;
    const off = 12 + 8 * L;
    const co = new Int16Array(buf, off, 4 * N);
    const kinds = new Uint8Array(buf, off + 8 * N, N);
    const tools = new Uint8Array(buf, off + 9 * N, N);
    // colours per tool, as the slicer wrote them
    const c = off + 10 * N;
    const colors = [];
    for (let i = 0; i < dv.getUint8(c); i++) {
      colors.push(
        '#' +
          [0, 1, 2]
            .map((k) =>
              dv
                .getUint8(c + 1 + 3 * i + k)
                .toString(16)
                .padStart(2, '0'),
            )
            .join(''),
      );
    }
    return { L, N, lz, start, co, kinds, tools, colors };
  }

  function mount(THREE, OrbitControls, d) {
    const { L, N, lz, start, co, kinds, tools, colors } = d;
    let frames = null;
    total = L;
    layer = L - 1;
    zs = Array.from(lz);
    present = TYPE_KEYS.map((_, i) => kinds.includes(i));
    used = usedTools(tools);
    gcodeColors = colors;
    multi = used.length > 1;
    mode = pickMode(loadModes(), multi);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    box.appendChild(renderer.domElement);
    const scene = new THREE.Scene();

    // G-code: X/Y on the bed, Z up → Three.js: Y up, bed centre at the origin
    const h = bed / 2;
    const pos = new Float32Array(N * 6);
    const layerOf = new Uint32Array(N);
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;
    for (let l = 0; l < L; l++) {
      const z = lz[l];
      for (let i = start[l]; i < start[l + 1]; i++) {
        layerOf[i] = l;
        const x0 = co[4 * i] / 100,
          y0 = co[4 * i + 1] / 100,
          x1 = co[4 * i + 2] / 100,
          y1 = co[4 * i + 3] / 100;
        const p = 6 * i;
        pos[p] = x0 - h;
        pos[p + 1] = z;
        pos[p + 2] = h - y0;
        pos[p + 3] = x1 - h;
        pos[p + 4] = z;
        pos[p + 5] = h - y1;
        minX = Math.min(minX, x0, x1);
        maxX = Math.max(maxX, x0, x1);
        minY = Math.min(minY, y0, y1);
        maxY = Math.max(maxY, y0, y1);
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const col = new Float32Array(N * 6);
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3));

    const palette = (list) => list.map((c) => new THREE.Color(c || '#c9ccd1'));
    const typeCols = palette(TYPE_COLORS);
    function paint() {
      // read the spool colours each time: they can change while the preview is open (spool swapped, Spoolman)
      const toolCols = palette(toolColors(filaments, colors));
      for (let i = 0; i < N; i++) {
        const c = mode === 'type' ? (typeCols[kinds[i]] ?? typeCols[13]) : (toolCols[tools[i]] ?? toolCols[0]);
        // alternately a bit lighter/darker so the layers can be told apart
        const f = layerOf[i] % 2 ? 0.86 : 1;
        const p = 6 * i;
        col[p] = col[p + 3] = c.r * f;
        col[p + 1] = col[p + 4] = c.g * f;
        col[p + 2] = col[p + 5] = c.b * f;
      }
      geo.attributes.color.needsUpdate = true;
      frames?.invalidate();
    }
    paint();

    const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ vertexColors: true }));
    scene.add(lines);
    // current layer bright on top
    const top = new THREE.LineSegments(undefined, new THREE.LineBasicMaterial({ color: 0xffffff }));
    top.renderOrder = 1;
    scene.add(top);

    // build plate
    const css = getComputedStyle(box);
    const plate = new THREE.Mesh(
      new THREE.BoxGeometry(bed, 1.2, bed),
      new THREE.MeshStandardMaterial({ color: css.getPropertyValue('--plate').trim() || '#3a3d42', roughness: 0.9 }),
    );
    plate.position.y = -0.61;
    scene.add(plate);
    const lineColor = css.getPropertyValue('--plate-line').trim() || '#565a61';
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

    const height = L ? lz[L - 1] : 10;
    const cx = (minX + maxX) / 2 - h;
    const cz = h - (minY + maxY) / 2;
    const radius = Math.max(maxX - minX, maxY - minY, height, 20) * 0.75;
    const camera = new THREE.PerspectiveCamera(35, 1, 0.5, 5000);
    const target = new THREE.Vector3(cx, height / 2, cz);
    const d0 = (radius / Math.tan((camera.fov * Math.PI) / 360)) * 0.95;
    camera.position.set(cx + d0 * 0.62, height / 2 + d0 * 0.55, cz + d0 * 0.75);
    camera.lookAt(target);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(target);
    controls.enableDamping = true;
    controls.screenSpacePanning = true;
    controls.minDistance = 10;
    controls.maxDistance = Math.max(bed * 2.2, radius * 6);

    // bright line for the current layer: own geometry with a shared position buffer
    const topGeo = new THREE.BufferGeometry();
    topGeo.setAttribute('position', geo.attributes.position);
    top.geometry = topGeo;
    function show(l) {
      geo.setDrawRange(0, start[l + 1] * 2);
      topGeo.setDrawRange(start[l] * 2, (start[l + 1] - start[l]) * 2);
      top.visible = l < L - 1;
      frames.invalidate();
    }

    // render on demand: camera moves (controls 'change', also while the damping runs out), resize, layer, colours
    frames = renderOnDemand({ renderer, scene, camera, controls });
    if (import.meta.env.DEV) renderer.domElement.__frames = frames.frames;
    const resize = () => {
      const w = box.clientWidth;
      const hh = box.clientHeight;
      if (!w || !hh) return;
      renderer.setSize(w, hh, false);
      camera.aspect = w / hh;
      camera.updateProjectionMatrix();
      frames.render(); // setSize clears the canvas: draw at once, not a frame later
    };
    const ro = new ResizeObserver(resize);
    ro.observe(box);
    resize();

    ctl = {
      layer: show,
      repaint: paint,
    };
    ctl.layer(L - 1);
    ready = true;

    return () => {
      frames.stop();
      ro.disconnect();
      controls.dispose();
      front.dispose();
      geo.dispose();
      topGeo.dispose();
      lines.material.dispose();
      top.material.dispose();
      plate.geometry.dispose();
      plate.material.dispose();
      grid.geometry.dispose();
      grid.material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      ctl = null;
      ready = false;
    };
  }

  // read layer first: with ctl?.layer(layer) JS doesn't evaluate the argument while ctl is null (while loading),
  // then the effect would have no dependency and never run again
  $effect(() => {
    const l = Number(layer);
    if (ready) ctl?.layer(l);
  });
  $effect(() => {
    void mode;
    void filaments;
    if (ready) ctl?.repaint();
  });

  function chooseMode(v) {
    saveModes(rememberMode(loadModes(), multi, v));
  }

  const slotText = (s) => (s === 'ext' ? t('layers.external') : t('layers.slot', { slot: s }));

  const fmtZ = (z) => (z == null ? '–' : String(Math.round(z * 100) / 100).replace('.', ','));

  function step(n) {
    layer = Math.max(0, Math.min(total - 1, layer + n));
  }

  function onKey(e) {
    if (e.key === 'ArrowUp' || e.key === 'ArrowRight') step(1);
    else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') step(-1);
    else return;
    e.preventDefault();
  }
</script>

<div class="wrap">
  <div class="view" bind:this={box}>
    {#if loading}<span class="spinner" aria-hidden="true"></span>{/if}
    {#if failed}<p class="fail">{t('layers.failed')}</p>{/if}
    {#if !loading && !failed}
      <!-- on the view itself, so it is seen at once (also on a phone, where the page below is long) -->
      <div class="modes">
        <Segmented
          options={[
            { value: 'type', label: t('layers.by_type') },
            { value: 'tool', label: t('layers.by_filament') },
          ]}
          bind:value={mode}
          onchange={chooseMode}
          label={t('layers.color_by')}
        />
      </div>
    {/if}
  </div>
  {#if !loading && !failed}
    <div class="bar">
      <button type="button" class="step" onclick={() => step(-1)} aria-label={t('layers.down')}>−</button>
      <input
        type="range"
        min="0"
        max={total - 1}
        bind:value={layer}
        onkeydown={onKey}
        aria-label={t('layers.slider')}
      />
      <button type="button" class="step" onclick={() => step(1)} aria-label={t('layers.up')}>+</button>
      <span class="info">{t('layers.of', { n: layer + 1, total })}<small>{fmtZ(zs[layer])} mm</small></span>
    </div>
    {#if mode === 'type'}
      <div class="legend">
        {#each TYPE_KEYS as k, i (k)}
          {#if present[i]}<span><i style:background={TYPE_COLORS[i]}></i>{t(`layers.types.${k}`)}</span>{/if}
        {/each}
      </div>
    {:else if legend.length > 1}
      <div class="legend fil" aria-label={t('layers.filaments')}>
        {#each legend as e (e.tool)}
          <span data-tool={e.tool}>
            <i style:background={e.color}></i>{e.type || t('print.color_n', { n: e.tool + 1 })}{#if e.slot}<small>
                {slotText(e.slot)}
              </small>{/if}
          </span>
        {/each}
      </div>
    {/if}
  {/if}
</div>

<style>
  .wrap {
    --plate: #3b3e44;
    --plate-line: #5c6068;
  }
  .view {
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
  .bar {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 10px;
  }
  .bar input {
    flex: 1;
    min-width: 0;
    accent-color: var(--accent);
  }
  .step {
    width: 36px;
    height: 36px;
    flex: none;
    border: 0;
    border-radius: 10px;
    background: var(--fill);
    font-size: 20px;
    line-height: 1;
  }
  .info {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    min-width: 86px;
    font-variant-numeric: tabular-nums;
    font-size: 14px;
    font-weight: 600;
  }
  .info small {
    font-weight: 400;
    color: var(--text-2);
    font-size: 12px;
  }
  .modes {
    position: absolute;
    top: 8px;
    left: 8px;
    width: min(240px, calc(100% - 16px));
    border-radius: 12px;
    background: color-mix(in srgb, var(--surface) 80%, transparent);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.12);
    touch-action: manipulation;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    margin-top: 8px;
    font-size: 12px;
    color: var(--text-2);
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .legend i {
    width: 10px;
    height: 10px;
    border-radius: 3px;
  }
  .legend.fil {
    gap: 6px 14px;
    font-size: 13px;
    color: var(--text);
  }
  .legend.fil i {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px rgba(127, 127, 127, 0.45);
  }
  .legend small {
    margin-left: 2px;
    color: var(--text-2);
    font-size: 12px;
  }
  .fail {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--text-2);
    font-size: 14px;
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
