<script>
  // Drawing of the test print with numbered fields to tap (feature 3).
  // Flow: top view of the plate (patches as on the bed, back row at the top).
  // Towers (PA, temperature, retraction, max volumetric speed): from the side, one band per step, from the top
  // down (scrolls on phones).
  // Fit (K2): top view of the tolerance test, the hexagon holes to tap, the clearance below each (as printed).
  import { t } from '../../lib/i18n.svelte.js';
  import { flowView, fitView, towerBands, percent, bandValue, bandHeight, clearance } from '../../lib/calib.js';

  let { calib, choice = null, onpick, disabled = false } = $props();

  const view = $derived(calib.kind === 'flow' ? flowView(calib.layout) : null);
  const fit = $derived(calib.kind === 'fit' ? fitView(calib.layout) : null);
  const bands = $derived(['flow', 'fit'].includes(calib.kind) ? [] : towerBands(calib.layout));
</script>

{#if calib.kind === 'flow'}
  <svg class="plate" viewBox={view.viewBox} role="group" aria-label={t('calib.pick_flow')}>
    {#each view.fields as f (f.n)}
      <g class="field" class:on={choice === f.n} role="button" tabindex={disabled ? -1 : 0}
         aria-label={`${t('calib.field', { n: f.n })} · ${percent(f.offset)}`} aria-pressed={choice === f.n}
         onclick={() => !disabled && onpick?.(f.n)}
         onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && !disabled && (e.preventDefault(), onpick?.(f.n))}>
        <rect x={f.x} y={f.y} width={f.w} height={f.h} rx="2.5" />
        <text class="num" x={f.x + f.w / 2} y={f.y + f.h / 2 + 1}>{f.n}</text>
        <text class="off" x={f.x + f.w / 2} y={f.y + f.h - 4}>{percent(f.offset)}</text>
      </g>
    {/each}
  </svg>
{:else if calib.kind === 'fit'}
  <svg class="plate fit" viewBox={fit.viewBox} role="group" aria-label={t('calib.pick_fit')}>
    <rect class="bar" x={fit.margin} y={fit.margin} width={fit.w} height={fit.h} rx="1" />
    {#each fit.holes as h (h.n)}
      <g class="field hole" class:on={choice === h.n} role="button" tabindex={disabled ? -1 : 0}
         aria-label={`${t('calib.hole', { n: h.n })} · ${clearance(h.clearance)}`} aria-pressed={choice === h.n}
         onclick={() => !disabled && onpick?.(h.n)}
         onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && !disabled && (e.preventDefault(), onpick?.(h.n))}>
        <rect class="hit" x={h.cx - h.r - 0.6} y={fit.margin} width={2 * h.r + 1.2} height={fit.h} />
        <polygon points={h.points} />
        <text class="cl" x={h.cx} y={fit.margin + fit.h - 2.4}>{clearance(h.clearance).replace(' mm', '')}</text>
        {#if h.n === fit.pin}<text class="pin" x={h.cx} y={h.cy + 0.3}>{t('calib.pin')}</text>{/if}
      </g>
    {/each}
  </svg>
{:else}
  <div class="tower" role="group" aria-label={t('calib.pick_band')} class:many={bands.length > 15}>
    {#each bands as b (b.n)}
      <button type="button" class="band" class:on={choice === b.n} {disabled} aria-pressed={choice === b.n}
              onclick={() => onpick?.(b.n)}>
        <span class="mm">{t('calib.band_mm', bandHeight(b))}</span>
        <span class="val">{bandValue(calib.kind, b.value)}</span>
      </button>
    {/each}
  </div>
{/if}

<style>
  .plate {
    display: block;
    width: 100%;
    max-width: 520px;
    margin: 0 auto;
    background: var(--fill);
    border-radius: var(--r-lg);
    padding: 6px;
    box-sizing: border-box;
  }
  .field {
    cursor: pointer;
    outline: none;
  }
  .field rect {
    fill: var(--surface);
    stroke: var(--separator);
    stroke-width: 0.8;
    transition: fill 0.15s var(--ease);
  }
  .field:hover rect,
  .field:focus-visible rect {
    stroke: var(--accent);
    stroke-width: 1.4;
  }
  .field.on rect {
    fill: var(--accent);
    stroke: var(--accent);
  }
  .field text {
    text-anchor: middle;
    dominant-baseline: middle;
    fill: var(--text);
    pointer-events: none;
  }
  .field .num {
    font-size: 11px;
    font-weight: 700;
  }
  .fit .bar {
    fill: var(--surface);
    stroke: var(--separator);
    stroke-width: 0.25;
  }
  .hole .hit,
  .field.hole.on .hit {
    fill: transparent;
    stroke: none;
  }
  .hole polygon {
    fill: var(--fill-2);
    stroke: var(--text-2);
    stroke-width: 0.25;
    transition: fill 0.15s var(--ease);
  }
  .hole:hover polygon,
  .hole:focus-visible polygon {
    stroke: var(--accent);
    stroke-width: 0.5;
  }
  .hole.on polygon {
    fill: var(--accent);
    stroke: var(--accent);
  }
  .hole .cl {
    font-size: 2.6px;
    font-weight: 700;
  }
  .hole.on .cl {
    fill: var(--accent);
  }
  .hole .pin {
    font-size: 1.5px;
    fill: var(--text-2);
  }
  .field .off {
    font-size: 5px;
    fill: var(--text-2);
  }
  .field.on text {
    fill: var(--on-accent);
  }
  .tower {
    display: flex;
    flex-direction: column;
    gap: 3px;
    max-width: 360px;
    margin: 0 auto;
    padding: 8px;
    border-radius: var(--r-lg);
    background: var(--fill);
  }
  .tower.many {
    max-height: min(60vh, 560px);
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .band {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    min-height: 44px;
    padding: 0 14px;
    border: 1px solid var(--separator);
    border-radius: 8px;
    background: var(--surface);
    color: var(--text);
    font: inherit;
    cursor: pointer;
    min-width: 0;
  }
  .tower:not(.many) .band {
    min-height: 52px;
  }
  .band:hover {
    border-color: var(--accent);
  }
  .band.on {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }
  .band .mm {
    font-size: 14px;
    color: inherit;
    opacity: 0.75;
    white-space: nowrap;
  }
  .band .val {
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
</style>
