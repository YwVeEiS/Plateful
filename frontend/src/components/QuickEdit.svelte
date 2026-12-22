<script>
  // Quick bar above the 3D view: the most common edits without searching. Size, rotate, lay flat and copies
  // open a small panel (lay flat: tap a face); center and "Orient automatically" (Feature 7) act at once, one
  // undo step each. "More …" opens the full EditPanel (full = its start tab). Narrow: two rows of three.
  // Commands go through act(name, …) to lib/editor.js, like EditPanel; mode() = the editor's mode (move | flat).
  import { t } from '../lib/i18n.svelte.js';
  import Icon from './Icon.svelte';
  import { toast } from '../lib/ui.svelte.js';

  let {
    act,
    mode = () => 'move',
    info = {},
    outside = false,
    size = null,
    changed = false,
    bed = 256,
    multiPlate = false,
    editing = $bindable(false),
    full = $bindable(''),
    tool = $bindable(null),
    onorient = null,
    orienting = false,
  } = $props();

  const PRESETS = [50, 75, 100, 150, 200];
  let lock = $state(true);
  let copies = $state(4);
  let filled = $state(null); // {perPlate, plates} after "Arrange"
  let nofit = $state(false);
  let fitted = $state(null); // factor of the last "Fit to bed"
  let flatOn = $state(false);

  const sel = $derived(info?.selected >= 0);
  const canSize = $derived(sel || info?.count === 1);
  const big = $derived(!!size && (size.w > bed + 0.01 || size.d > bed + 0.01 || size.h > bed + 0.01));
  const fmt = (v, d = 1) => (v == null ? '–' : String(Math.round(v * 10 ** d) / 10 ** d).replace('.', ','));
  const num = (raw) => {
    const n = Number(String(raw).replace(',', '.'));
    return Number.isFinite(n) ? n : null;
  };

  export function open(name) {
    if (tool === name) {
      close();
      return;
    }
    tool = name;
    full = '';
    if (!editing) editing = true;
    filled = null;
    nofit = false;
    fitted = null;
    setFlat(name === 'flat');
  }

  export function close() {
    tool = null;
    setFlat(false);
    if (!outside) editing = false;
  }

  // all objects to the middle of the bed together (lib/editor.js center)
  export function center() {
    if (!info?.count) return;
    if (act('center') === false) toast(t('quick.centered'));
  }

  function setFlat(on) {
    flatOn = on;
    act('setMode', on ? 'flat' : 'move');
  }

  function more() {
    const start = { size: 'size', rotate: 'rotate', copies: 'copies' }[tool] ?? 'rotate';
    setFlat(false);
    tool = null;
    editing = true;
    full = start;
  }

  function fit() {
    const f = act('fitToBed');
    fitted = f != null && f < 1 ? f : null;
  }

  function setSize(axis, raw) {
    const n = num(raw);
    const cur = info?.[axis];
    if (!(n > 0) || !cur) return;
    if (lock) act('scale', (info.scale * n) / cur);
    else act('resize', { w: 'x', d: 'y', h: 'z' }[axis], n);
  }

  function arrange() {
    const n = Math.floor(num(copies));
    if (!(n >= 1)) return;
    const r = act('fill', n);
    filled = r ?? null;
    nofit = !r;
  }

  // lay flat: the editor switches back to moving itself after the tap (and reports new info)
  $effect(() => {
    void info;
    flatOn = mode() === 'flat';
  });
  // editing ended from outside ("Done" above the view): close the panel
  $effect(() => {
    if (!editing && tool) {
      tool = null;
      flatOn = false;
    }
  });
</script>

<div class="quick">
  <div class="bar" role="toolbar" aria-label={t('quick.bar')}>
    <button type="button" class:on={tool === 'size'} aria-pressed={tool === 'size'} onclick={() => open('size')}>
      <svg
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M4 9V4h5 M20 15v5h-5 M4 4l6 6 M20 20l-6-6" />
      </svg>
      <span>{t('quick.size')}</span>
    </button>
    <button type="button" class:on={tool === 'rotate'} aria-pressed={tool === 'rotate'} onclick={() => open('rotate')}>
      <Icon name="refresh" size={20} stroke={2} /><span>{t('quick.rotate')}</span>
    </button>
    <button type="button" class:on={tool === 'flat'} aria-pressed={tool === 'flat'} onclick={() => open('flat')}>
      <Icon name="arrow_down" size={20} stroke={2} /><span>{t('quick.flat')}</span>
    </button>
    <button type="button" class:on={tool === 'copies'} aria-pressed={tool === 'copies'} onclick={() => open('copies')}>
      <Icon name="copy" size={20} stroke={2} /><span>{t('quick.copies')}</span>
    </button>
    <button type="button" class="now" onclick={center} disabled={!info?.count} title={t('quick.center_hint')}>
      <svg
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <rect x="3" y="3" width="18" height="18" rx="3" /><rect x="9" y="9" width="6" height="6" rx="1" /><path
          d="M12 3v3 M12 18v3 M3 12h3 M18 12h3"
        />
      </svg>
      <span>{t('quick.center')}</span>
    </button>
    {#if onorient}
      <button
        type="button"
        class="now"
        class:busy={orienting}
        onclick={onorient}
        disabled={orienting || !info?.count}
        aria-busy={orienting}
        aria-label={orienting ? t('orient.busy') : t('orient.button')}
        title={t('orient.hint')}
      >
        <Icon name="sparkles" size={20} stroke={2} /><span>{t('quick.orient')}</span>
      </button>
    {/if}
  </div>

  {#if outside}
    <div class="fitbox" role="status">
      <span>{big ? t('quick.too_big', { bed }) : t('edit.outside')}</span>
      <button type="button" class="accent" onclick={fit}>{t('quick.fit')}</button>
    </div>
  {:else if fitted}
    <p class="hint ok">{t('quick.fitted', { p: fmt(fitted * 100) })}</p>
  {/if}

  {#if tool}
    <div class="panel">
      {#if multiPlate && !changed}<p class="hint">{t('quick.multi_plate')}</p>{/if}

      {#if tool === 'size'}
        {#if canSize}
          <div class="presets">
            {#each PRESETS as p (p)}
              <button
                type="button"
                class="chip"
                class:on={info?.uniform !== false && Math.abs((info?.scale ?? 0) - p) < 0.05}
                onclick={() => act('scale', p)}
              >
                {p} %
              </button>
            {/each}
          </div>
          {#if sel}
            <div class="dims">
              {#each [['w', 'edit.width'], ['d', 'edit.depth'], ['h', 'edit.height']] as [k, label] (k)}
                <label>
                  {t(label)}<span class="in">
                    <input
                      type="number"
                      inputmode="decimal"
                      step="0.1"
                      min="0.1"
                      value={fmt(info[k]).replace(',', '.')}
                      onchange={(e) => setSize(k, e.currentTarget.value)}
                    /><small>mm</small>
                  </span>
                </label>
              {/each}
              <button
                type="button"
                class="lock"
                class:on={lock}
                aria-pressed={lock}
                onclick={() => (lock = !lock)}
                title={lock ? t('quick.lock') : t('quick.unlock')}
                aria-label={lock ? t('quick.lock') : t('quick.unlock')}
              >
                <Icon name="lock" size={18} stroke={2} />
              </button>
            </div>
          {/if}
        {:else}
          <p class="hint">{t('quick.select')}</p>
        {/if}
      {:else if tool === 'rotate'}
        {#if info?.count > 1 && !sel}<p class="hint">{t('edit.rotate_all')}</p>{/if}
        <div class="rot">
          {#each ['z', 'x', 'y'] as ax (ax)}
            <span class="ax">{t(`quick.rot_${ax}`)}</span>
            <button type="button" class="chip" onclick={() => act('rotate', ax, -90)}>−90°</button>
            <button type="button" class="chip" onclick={() => act('rotate', ax, 90)}>+90°</button>
          {/each}
        </div>
      {:else if tool === 'flat'}
        {#if flatOn}
          <p class="hint tap"><span class="finger" aria-hidden="true"></span>{t('quick.flat_hint')}</p>
        {:else}
          <button type="button" class="chip wide" onclick={() => setFlat(true)}>{t('quick.flat_again')}</button>
        {/if}
      {:else if tool === 'copies'}
        <div class="copies">
          <label>
            {t('quick.copies_hint')}<span class="in">
              <input type="number" inputmode="numeric" min="1" max="5000" step="1" bind:value={copies} />
            </span>
          </label>
          <button type="button" class="chip accent" onclick={arrange} disabled={!info?.count}>
            {t('quick.arrange')}
          </button>
        </div>
        {#if nofit}
          <p class="warn">{t('edit.fill_nofit')}</p>
        {:else if filled && filled.plates.length > 1}
          <p class="hint">
            {t('quick.copies_plates', {
              n: filled.plates.reduce((a, b) => a + b, 0),
              p: filled.plates.length,
              per: filled.perPlate,
            })}
          </p>
        {:else if filled}
          <p class="hint">{t('quick.copies_one', { n: filled.plates[0] })}</p>
        {/if}
      {/if}

      <div class="foot">
        {#if tool !== 'flat'}<button type="button" class="link" onclick={more}>{t('quick.more')}</button>{:else}<span
          ></span>{/if}
        <button type="button" class="link" onclick={close}>{t('quick.close')}</button>
      </div>
      <p class="keys">{t('quick.keys')}</p>
    </div>
  {/if}
</div>

<style>
  .quick {
    container-type: inline-size;
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 8px;
    min-width: 0;
  }
  .bar {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }
  /* room for all in one row */
  @container (min-width: 480px) {
    .bar {
      grid-template-columns: repeat(6, minmax(0, 1fr));
    }
  }
  .bar button {
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    padding: 8px 4px;
    border: 0;
    border-radius: 12px;
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    color: var(--text);
    font-size: 13px;
    font-weight: 600;
  }
  .bar button span {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .bar button.on {
    background: var(--accent);
    color: #fff;
  }
  /* one tap, no panel */
  .bar button.now {
    color: var(--accent);
  }
  .bar button:disabled {
    opacity: 0.45;
  }
  .bar button.busy {
    opacity: 1;
    animation: pulse 1s ease-in-out infinite alternate;
  }
  @keyframes pulse {
    to {
      opacity: 0.5;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .bar button.busy {
      animation: none;
    }
  }
  .panel {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
  }
  .fitbox {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 10px 12px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    font-size: 14px;
    color: var(--red, #e5484d);
  }
  .fitbox span {
    min-width: 0;
    flex: 1 1 160px;
    overflow-wrap: anywhere;
  }
  .hint {
    margin: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .hint.ok {
    color: var(--green, #34c759);
  }
  .warn {
    margin: 0;
    font-size: 13px;
    color: var(--red, #e5484d);
  }
  .presets {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 6px;
  }
  .chip {
    min-width: 0;
    border: 0;
    border-radius: 9px;
    padding: 9px 4px;
    background: var(--fill);
    color: var(--text);
    font-size: 14px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .chip.on,
  .accent {
    background: var(--accent);
    color: #fff;
  }
  .accent {
    border: 0;
    border-radius: 9px;
    padding: 8px 14px;
    font-size: 14px;
    font-weight: 600;
  }
  .chip:disabled {
    opacity: 0.4;
  }
  .wide {
    width: 100%;
  }
  .chip.wide {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    white-space: normal;
  }
  .dims {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
    gap: 8px;
    align-items: end;
  }
  .dims label,
  .copies label {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 13px;
    color: var(--text-2);
  }
  .lock {
    display: grid;
    place-items: center;
    width: 36px;
    height: 34px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    color: var(--text-2);
  }
  .lock.on {
    color: var(--accent);
  }
  .in {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .in input {
    flex: 1;
    min-width: 0;
    height: 34px;
    padding: 0 8px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    text-align: right;
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }
  .in small {
    flex: none;
  }
  .rot {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 64px 64px;
    gap: 6px;
    align-items: center;
  }
  .ax {
    min-width: 0;
    font-size: 14px;
    overflow-wrap: anywhere;
  }
  .copies {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 8px;
    align-items: end;
  }
  .copies .accent {
    height: 34px;
  }
  .tap {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  /* hint animation: a finger tap that ripples */
  .finger {
    position: relative;
    flex: none;
    width: 14px;
    height: 14px;
    margin: 0 4px;
    border-radius: 50%;
    background: var(--accent);
  }
  .finger::after {
    content: '';
    position: absolute;
    inset: -2px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    animation: ripple 1.4s ease-out infinite;
  }
  @keyframes ripple {
    from {
      transform: scale(1);
      opacity: 0.9;
    }
    to {
      transform: scale(2.4);
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .finger::after {
      animation: none;
    }
  }
  .foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .link {
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 14px;
    padding: 4px;
  }
  .keys {
    display: none;
    margin: 0;
    font-size: 12px;
    color: var(--text-2);
  }
  @media (hover: hover) and (pointer: fine) {
    .keys {
      display: block;
    }
  }
</style>
