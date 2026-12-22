<script>
  // Tools for editing in 3D (below the model view). Commands go through viewer.act(…) to lib/editor.js.
  import { t } from '../lib/i18n.svelte.js';
  import PartsPanel from './PartsPanel.svelte';
  import Icon from './Icon.svelte';

  let {
    start = 'rotate',
    viewer,
    info = {},
    outside = false,
    changed = false,
    plates = 1,
    project = false,
    oncut,
    cutting = false,
    filaments = 1,
    mixes = 0,
    adaptive = null, // () => preview of the adaptive layer height (lib/printsetup-send.js adaptivePreview)
  } = $props();

  let tool = $state(start); // rotate | size | place | copies | cut | parts (start: tab "More …" came from)
  let cutZ = $state(null); // mm above the bottom
  let keepPart = $state('both'); // both | lower | upper
  const cutInfo = $derived(tool === 'cut' && info ? viewer?.act('cutTarget') : null);

  // show the cutting plane while "Cut" is open
  $effect(() => {
    const h = cutInfo?.height;
    if (tool !== 'cut' || !h) {
      viewer?.act('cutPreview', null);
      return;
    }
    if (cutZ == null || cutZ > h) cutZ = Math.round((h / 2) * 10) / 10;
    viewer?.act('cutPreview', cutZ);
  });
  $effect(() => () => viewer?.act('cutPreview', null));
  let flat = $state(false);
  let keep = $state(true); // keep the aspect ratio
  let copies = $state(10);
  let filled = $state(null); // {perPlate, plates: [count per plate]} after "Distribute"
  let nofit = $state(false);

  function fill() {
    const n = num(copies);
    if (!(n >= 1)) return;
    const r = viewer?.act('fill', n);
    filled = r ?? null;
    nofit = !r;
  }

  const sel = $derived(info?.selected >= 0);
  const fmt = (v, d = 1) => (v == null ? '–' : String(Math.round(v * 10 ** d) / 10 ** d).replace('.', ','));

  // automatic orientation (Feature 7): the chosen object or all; the view says what it did
  let orienting = $state(false);
  async function orient() {
    orienting = true;
    try {
      await viewer?.autoOrient();
    } finally {
      orienting = false;
    }
  }

  function act(name, ...args) {
    viewer?.act(name, ...args);
  }

  function toggleFlat() {
    flat = !flat;
    act('setMode', flat ? 'flat' : 'move');
  }

  function num(raw) {
    const n = Number(String(raw).replace(',', '.'));
    return Number.isFinite(n) ? n : null;
  }

  function setScale(raw) {
    const n = num(raw);
    if (n && n > 0) act('scale', n);
  }

  function setSize(axis, raw) {
    const n = num(raw);
    const cur = info?.[axis];
    if (!(n > 0) || !cur) return;
    if (keep) act('scale', (info.scale * n) / cur);
    else act('resize', { w: 'x', d: 'y', h: 'z' }[axis], n);
  }

  function setPos(axis, raw) {
    const n = num(raw);
    if (n == null) return;
    act('moveTo', axis === 'x' ? n : info.x, axis === 'y' ? n : info.y);
  }

  // every change ends "Lay on face" (the editor switches back itself after the tap)
  $effect(() => {
    void info?.x;
    void info?.scale;
    flat = false;
  });
</script>

<div class="panel">
  <!-- what is chosen and what can be done with it: always in view, whatever tool is open -->
  <div class="selbar">
    {#if info?.count > 1}
      <select
        class="pick"
        value={info?.selected ?? -1}
        onchange={(e) => act('select', Number(e.currentTarget.value))}
        aria-label={t('edit.pick')}
      >
        <option value={-1}>{t('edit.all', { n: info.count })}</option>
        {#each info.objects ?? [] as name, i (i)}
          <option value={i}>{i + 1} · {name || t('edit.object_n', { n: i + 1 })}</option>
        {/each}
      </select>
    {:else}
      <span class="pick one">{info?.objects?.[0] || t('edit.object_n', { n: 1 })}</span>
    {/if}
    <button
      type="button"
      class="icon"
      onclick={() => act('undo')}
      disabled={!info?.canUndo}
      aria-label={t('edit.undo')}
      title={t('edit.undo')}
    >
      <Icon name="undo" size={18} stroke={2} />
    </button>
    <button
      type="button"
      class="icon redo"
      onclick={() => act('redo')}
      disabled={!info?.canRedo}
      aria-label={t('edit.redo')}
      title={t('edit.redo')}
    >
      <Icon name="undo" size={18} stroke={2} />
    </button>
  </div>
  <div class="actions">
    <button type="button" class="chip" onclick={() => act('duplicate', 1)} disabled={!sel && info?.count !== 1}>
      <Icon name="copy" size={16} stroke={2} />{t('edit.duplicate')}
    </button>
    <button type="button" class="chip" class:on={flat} onclick={toggleFlat}>
      <Icon name="arrow_down" size={16} stroke={2} />{t('edit.lay_flat')}
    </button>
    <button type="button" class="chip danger" onclick={() => act('remove')} disabled={!sel || info?.count <= 1}>
      <Icon name="trash" size={16} stroke={2} />{t('edit.remove')}
    </button>
    <button type="button" class="chip span" onclick={orient} disabled={orienting || !info?.count}>
      <Icon name="sparkles" size={16} stroke={2} />{orienting ? t('orient.busy') : t('orient.button')}
    </button>
  </div>
  <p class="hint">
    {#if flat}{t('edit.flat_hint')}{:else if info?.count > 1 && !sel}{t('edit.select_hint')}{:else}{t(
        'edit.drag_hint',
      )}{/if}
  </p>

  <div class="tools tabs">
    <button type="button" class:on={tool === 'rotate'} onclick={() => (tool = 'rotate')}>{t('edit.rotate')}</button>
    <button type="button" class:on={tool === 'size'} onclick={() => (tool = 'size')}>{t('edit.size')}</button>
    <button type="button" class:on={tool === 'place'} onclick={() => (tool = 'place')}>{t('edit.place')}</button>
    <button type="button" class:on={tool === 'copies'} onclick={() => (tool = 'copies')}>{t('edit.copies_tab')}</button>
    <button type="button" class:on={tool === 'parts'} onclick={() => (tool = 'parts')}>{t('parts.tool')}</button>
    {#if oncut}<button type="button" class:on={tool === 'cut'} onclick={() => (tool = 'cut')}>
        {t('cut.tool')}
      </button>{/if}
  </div>

  {#if tool === 'rotate'}
    {#if info?.count > 1 && !sel}<p class="hint">{t('edit.rotate_all')}</p>{/if}
    <div class="rot">
      {#each ['z', 'x', 'y'] as ax (ax)}
        <span class="ax">{t(`edit.rot_${ax}`)}</span>
        <div class="steps">
          {#each [-90, -15, 15, 90] as d (d)}
            <button type="button" class="chip" onclick={() => act('rotate', ax, d)}>
              {d > 0 ? '+' : '−'}{Math.abs(d)}°
            </button>
          {/each}
        </div>
      {/each}
    </div>
  {:else if tool === 'size'}
    {#if sel}
      <div class="fields">
        <label>
          {t('edit.scale')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              min="1"
              step="1"
              value={info.uniform === false ? '' : fmt(info.scale, 1).replace(',', '.')}
              placeholder="–"
              onchange={(e) => setScale(e.currentTarget.value)}
            /><small>%</small>
          </span>
        </label>
        <label>
          {t('edit.width')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              step="0.1"
              value={fmt(info.w).replace(',', '.')}
              onchange={(e) => setSize('w', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          {t('edit.depth')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              step="0.1"
              value={fmt(info.d).replace(',', '.')}
              onchange={(e) => setSize('d', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          {t('edit.height')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              step="0.1"
              value={fmt(info.h).replace(',', '.')}
              onchange={(e) => setSize('h', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
      </div>
      <label class="keep"><input type="checkbox" bind:checked={keep} />{t('edit.keep_ratio')}</label>
    {:else}
      <p class="hint">{t('edit.select_hint')}</p>
    {/if}
  {:else if tool === 'parts'}
    <PartsPanel {viewer} {info} {filaments} {mixes} {adaptive} />
  {:else if tool === 'cut'}
    {#if cutInfo && cutZ != null}
      <p class="hint">{t('cut.hint')}</p>
      <div class="cutrow">
        <input
          type="range"
          min="0.2"
          max={Math.max(0.4, cutInfo.height - 0.2)}
          step="0.1"
          bind:value={cutZ}
          aria-label={t('cut.height')}
        />
        <span class="in">
          <input
            type="number"
            inputmode="decimal"
            step="0.1"
            min="0.2"
            max={cutInfo.height}
            value={fmt(cutZ).replace(',', '.')}
            onchange={(e) => {
              const n = num(e.currentTarget.value);
              if (n > 0 && n < cutInfo.height) cutZ = n;
            }}
          /><small>mm</small>
        </span>
      </div>
      <div class="tools">
        <button type="button" class:on={keepPart === 'both'} onclick={() => (keepPart = 'both')}>
          {t('cut.keep_both')}
        </button>
        <button type="button" class:on={keepPart === 'lower'} onclick={() => (keepPart = 'lower')}>
          {t('cut.keep_lower')}
        </button>
        <button type="button" class:on={keepPart === 'upper'} onclick={() => (keepPart = 'upper')}>
          {t('cut.keep_upper')}
        </button>
      </div>
      {#if project}<p class="hint">{t('cut.project_hint')}</p>{/if}
      <button
        type="button"
        class="wide on"
        disabled={cutting}
        onclick={() => oncut?.({ z: Number(cutZ), keep: keepPart })}
      >
        {cutting ? t('cut.working') : t('cut.go')}
      </button>
    {:else}
      <p class="hint">{t('edit.select_hint')}</p>
    {/if}
  {:else if tool === 'copies'}
    <p class="hint">{t('edit.copies_hint')}</p>
    <div class="copies">
      <label>
        {t('edit.copies')}<span class="in">
          <input type="number" inputmode="numeric" min="1" max="5000" step="1" bind:value={copies} />
        </span>
      </label>
      <button type="button" class="chip" onclick={fill} disabled={!info?.count}>{t('edit.fill')}</button>
    </div>
    {#if nofit}
      <p class="warn">{t('edit.fill_nofit')}</p>
    {:else if filled && plates > 1}
      <p class="hint">
        {t('edit.fill_plates', {
          n: filled.plates.reduce((a, b) => a + b, 0),
          p: filled.plates.length,
          per: filled.perPlate,
        })}
      </p>
    {/if}
  {:else}
    {#if sel}
      <div class="fields two">
        <label>
          X<span class="in">
            <input
              type="number"
              inputmode="decimal"
              step="1"
              value={fmt(info.x).replace(',', '.')}
              onchange={(e) => setPos('x', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          Y<span class="in">
            <input
              type="number"
              inputmode="decimal"
              step="1"
              value={fmt(info.y).replace(',', '.')}
              onchange={(e) => setPos('y', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
      </div>
    {/if}
    <div class="row">
      <button type="button" class="chip" onclick={() => act('arrange')}>{t('edit.arrange')}</button>
      <button type="button" class="chip" onclick={() => act('center')}>{t('edit.center')}</button>
    </div>
  {/if}

  <div class="foot">
    <span class="count">{t('edit.count', { n: info?.count ?? 0 })}</span>
    {#if changed}<button type="button" class="link" onclick={() => act('reset')}>{t('edit.reset')}</button>{/if}
  </div>
  {#if outside}<p class="warn">{t('edit.outside')}</p>{/if}
</div>

<style>
  .panel {
    container: editpanel / inline-size;
    margin-top: 10px;
    padding: 12px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .hint {
    margin: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .tools {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(0, 1fr));
    grid-auto-flow: column;
    gap: 4px;
    padding: 3px;
    border-radius: 10px;
    background: var(--fill);
  }
  .tools button {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    border: 0;
    border-radius: 8px;
    padding: 6px 4px;
    background: none;
    font-size: 14px;
    color: var(--text-2);
  }
  .tools button.on {
    background: var(--surface);
    color: var(--text);
    box-shadow: var(--shadow-sm);
  }
  /* six tabs need about 85 px each; on a narrower panel (phone, larger font) two rows of three */
  @container editpanel (max-width: 540px) {
    .tabs {
      grid-template-columns: repeat(3, minmax(0, 1fr));
      grid-auto-flow: row;
    }
  }
  .cutrow {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 110px;
    gap: 10px;
    align-items: center;
  }
  .cutrow input[type='range'] {
    width: 100%;
    accent-color: var(--accent);
  }
  .wide:disabled {
    opacity: 0.6;
  }
  .selbar {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .pick {
    flex: 1;
    min-width: 0;
    height: 36px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    color: var(--text);
    font-size: 15px;
    font-weight: 600;
  }
  .pick.one {
    display: flex;
    align-items: center;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    background: none;
    padding: 0 2px;
  }
  .icon {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    color: var(--text);
  }
  .icon:disabled {
    opacity: 0.35;
  }
  .redo :global(svg) {
    transform: scaleX(-1);
  }
  .actions {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }
  .actions .span {
    grid-column: 1 / -1;
  }
  .actions .chip {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    min-width: 0;
    white-space: nowrap;
  }
  .chip.on {
    background: var(--accent);
    color: #fff;
  }
  .chip.danger:not(:disabled) {
    color: var(--red, #e5484d);
  }
  .rot {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .steps {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 6px;
    margin-bottom: 4px;
  }
  .ax {
    font-size: 13px;
    color: var(--text-2);
  }
  .chip,
  .wide {
    border: 0;
    border-radius: 9px;
    padding: 8px 6px;
    background: var(--fill);
    font-size: 14px;
    font-variant-numeric: tabular-nums;
  }
  .chip:disabled {
    opacity: 0.4;
  }
  .wide.on {
    background: var(--accent);
    color: #fff;
  }
  .row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
  }
  .fields {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 8px 12px;
  }
  .fields label {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 13px;
    color: var(--text-2);
  }
  .copies {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 8px;
    align-items: end;
  }
  .copies label {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 13px;
    color: var(--text-2);
  }
  .copies .chip {
    height: 34px;
    padding: 0 14px;
  }
  .keep {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 14px;
  }
  .keep input {
    width: 18px;
    height: 18px;
    margin: 0;
    accent-color: var(--accent);
  }
  .in {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .in input {
    flex: 1;
    min-width: 0;
    height: 34px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    text-align: right;
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }
  .in small {
    width: 26px;
  }
  .foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 13px;
    color: var(--text-2);
  }
  .link {
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 14px;
    padding: 4px;
  }
  .warn {
    margin: 0;
    font-size: 13px;
    color: var(--red, #e5484d);
  }
</style>
