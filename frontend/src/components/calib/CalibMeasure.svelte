<script>
  // Shrinkage test (K2): the measuring cross from the top with the three sizes to measure, and the fields for what
  // the caliper says. "Calculate" sends them (POST /calibrations/{id}/measure); the page shows old → new.
  import Button from '../Button.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { measureBody } from '../../lib/calib.js';

  let { calib, onmeasure, busy = false, disabled = false } = $props();

  const nominal = $derived(calib.layout?.measure ?? { x: 100, y: 100, z: 10 });
  // svelte-ignore state_referenced_locally
  let values = $state({ x: calib.measured?.x ?? '', y: calib.measured?.y ?? '', z: calib.measured?.z ?? '' });
  let invalid = $state('');

  function send() {
    const b = measureBody(values);
    if (b.x == null || b.y == null) {
      invalid = t('errors.measure_missing');
      return;
    }
    if ([b.x, b.y, b.z].some((v) => Number.isNaN(v))) {
      invalid = t('calib.measure_number');
      return;
    }
    invalid = '';
    onmeasure?.(b);
  }

  const fmt = (v) => String(v).replace('.', t('calib.decimal'));
</script>

<div class="measure">
  <svg class="cross" viewBox="-68 -70 136 136" role="img" aria-label={t('calib.measure_drawing')}>
    <path
      d="M50,-5 L50,-1.5 L48.5,0 L50,1.5 L50,5 L5,5 L5,50 L-5,50 L-5,5 L-50,5 L-50,-5 L-5,-5 L-5,-50 L5,-50 L5,-5 Z"
    />
    <g class="dim">
      <line x1="-50" y1="-57" x2="50" y2="-57" />
      <line x1="-50" y1="-60" x2="-50" y2="-54" />
      <line x1="50" y1="-60" x2="50" y2="-54" />
      <text x="0" y="-60">X · {fmt(nominal.x)} mm</text>
      <line x1="-57" y1="-50" x2="-57" y2="50" />
      <line x1="-60" y1="-50" x2="-54" y2="-50" />
      <line x1="-60" y1="50" x2="-54" y2="50" />
      <text x="-60" y="0" transform="rotate(-90 -60 0)">Y · {fmt(nominal.y)} mm</text>
    </g>
    <text class="notch" x="44" y="16">X</text>
  </svg>
  <p class="hint">{t('calib.measure_hint')}</p>
  <div class="fields">
    {#each ['x', 'y', 'z'] as k (k)}
      <label class="line">
        <span>
          <span>{t(`calib.measure_${k}`)}</span>
          <small>
            {t('calib.measure_nominal', { v: fmt(nominal[k]) })}{k === 'z' ? ` · ${t('calib.optional')}` : ''}
          </small>
        </span>
        <span class="numwrap">
          <input
            class="num"
            type="text"
            inputmode="decimal"
            autocomplete="off"
            {disabled}
            placeholder={fmt(nominal[k])}
            bind:value={values[k]}
            onkeydown={(e) => e.key === 'Enter' && send()}
          />
          <small class="unit">mm</small>
        </span>
      </label>
    {/each}
  </div>
  {#if invalid}<p class="error" role="alert">{invalid}</p>{/if}
  <Button kind="secondary" full {busy} {disabled} onclick={send}>{t('calib.measure_calc')}</Button>
</div>

<style>
  .measure {
    display: grid;
    gap: 12px;
    max-width: 520px;
    margin: 0 auto;
    min-width: 0;
  }
  .cross {
    display: block;
    width: 100%;
    max-width: 260px;
    margin: 0 auto;
    background: var(--fill);
    border-radius: var(--r-lg);
  }
  .cross path {
    fill: var(--surface);
    stroke: var(--text-2);
    stroke-width: 0.8;
  }
  .dim line {
    stroke: var(--accent);
    stroke-width: 0.8;
  }
  .dim text,
  .notch {
    font-size: 7px;
    fill: var(--text);
    text-anchor: middle;
  }
  .notch {
    font-weight: 700;
    fill: var(--accent);
  }
  .hint {
    margin: 0;
    color: var(--text-2);
    font-size: 15px;
  }
  .fields {
    display: grid;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: inset 0 0 0 1px var(--separator);
    min-width: 0;
  }
  .line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 14px;
    min-width: 0;
  }
  .line + .line {
    border-top: 1px solid var(--separator);
  }
  .line > span:first-child {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .line small {
    color: var(--text-2);
    font-size: 13px;
  }
  .numwrap {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex: none;
  }
  .num {
    width: 88px;
    padding: 8px 10px;
    border: 1px solid var(--separator);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
    font: inherit;
    font-variant-numeric: tabular-nums;
    text-align: right;
  }
  .error {
    margin: 0;
    color: var(--danger);
  }
</style>
