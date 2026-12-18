<script>
  // Mixed colours (Snapmaker Orca "Color Mixing"): two filaments alternate layer by layer,
  // from outside that looks like a colour of its own. Share = share of filament B in percent.
  // mixes: [{a, b, ratio}] with filament numbers from 1; base: '' or 'm1' … (whole model in this mix)
  import List from './List.svelte';
  import { t } from '../lib/i18n.svelte.js';

  let { mixes = $bindable([]), base = $bindable(''), count = 1, colorOf, onneed } = $props();

  const fils = $derived(Array.from({ length: count }, (_, i) => i + 1));

  function add() {
    if (mixes.length >= 8) return;
    if (count < 2) onneed?.(2); // add a second filament
    mixes = [...mixes, { a: 1, b: 2, ratio: 50 }];
    if (!base) base = `m${mixes.length}`;
  }

  function set(i, patch) {
    mixes = mixes.map((m, k) => (k === i ? { ...m, ...patch } : m));
  }

  function remove(i) {
    mixes = mixes.filter((_, k) => k !== i);
    const n = Number(base.slice(1));
    if (base && n === i + 1) base = '';
    else if (base && n > i + 1) base = `m${n - 1}`;
  }

  function hex(c) {
    const m = /^#?([0-9a-f]{6})/i.exec(c || '');
    const v = m ? parseInt(m[1], 16) : 0xcccccc;
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
  }
  // mixed colour as a preview: mixed linearly (light adds up roughly linearly)
  function blend(m) {
    const lin = (x) => (x / 255) ** 2.2;
    const a = hex(colorOf(m.a)).map(lin);
    const b = hex(colorOf(m.b)).map(lin);
    const r = m.ratio / 100;
    const c = a.map((x, k) => Math.round((x * (1 - r) + b[k] * r) ** (1 / 2.2) * 255));
    return `rgb(${c.join(' ')})`;
  }
</script>

<List header={t('mix.title')} footer={mixes.length ? t('mix.hint') : t('mix.intro')}>
  {#each mixes as m, i (i)}
    <div class="mix">
      <div class="top">
        <span class="sw" style:background={blend(m)}></span>
        <strong>{t('mix.name', { n: i + 1 })}</strong>
        <button type="button" class="link danger" onclick={() => remove(i)}>{t('mix.remove')}</button>
      </div>
      <div class="pair">
        <label>
          <span class="dot" style:background={colorOf(m.a) || 'var(--fill)'}></span>
          <select onchange={(e) => set(i, { a: Number(e.currentTarget.value) })}>
            {#each fils as f (f)}<option value={f} selected={m.a === f} disabled={f === m.b}>
                {t('print.color_n', { n: f })}
              </option>{/each}
          </select>
        </label>
        <span class="pct">{100 - m.ratio} : {m.ratio}</span>
        <label>
          <span class="dot" style:background={colorOf(m.b) || 'var(--fill)'}></span>
          <select onchange={(e) => set(i, { b: Number(e.currentTarget.value) })}>
            {#each fils as f (f)}<option value={f} selected={m.b === f} disabled={f === m.a}>
                {t('print.color_n', { n: f })}
              </option>{/each}
          </select>
        </label>
      </div>
      <input
        type="range"
        min="5"
        max="95"
        step="5"
        value={m.ratio}
        aria-label={t('mix.ratio')}
        oninput={(e) => set(i, { ratio: Number(e.currentTarget.value) })}
      />
      <label class="base">
        <input
          type="checkbox"
          checked={base === `m${i + 1}`}
          onchange={(e) => (base = e.currentTarget.checked ? `m${i + 1}` : '')}
        />
        {t('mix.whole')}
      </label>
    </div>
  {/each}
  <div class="add">
    <button type="button" class="chip" disabled={mixes.length >= 8} onclick={add}>{t('mix.add')}</button>
  </div>
</List>

<style>
  .mix {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 16px;
    border-bottom: 0.5px solid var(--sep);
  }
  .top {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .top strong {
    flex: 1;
    font-size: 15px;
  }
  .sw {
    width: 28px;
    height: 28px;
    border-radius: 8px;
    box-shadow: inset 0 0 0 0.5px rgb(0 0 0 / 20%);
  }
  .pair {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    gap: 8px;
    align-items: center;
  }
  .pair label {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .dot {
    flex: none;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 0.5px rgb(0 0 0 / 25%);
  }
  select {
    flex: 1;
    min-width: 0;
    height: 32px;
    border: 0;
    border-radius: 8px;
    padding: 0 8px;
    background: var(--fill);
    color: var(--text);
    font-size: 14px;
  }
  .pct {
    font-variant-numeric: tabular-nums;
    font-size: 13px;
    color: var(--text-2);
  }
  input[type='range'] {
    width: 100%;
    accent-color: var(--accent);
  }
  .base {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 14px;
  }
  .base input {
    width: 18px;
    height: 18px;
    margin: 0;
    accent-color: var(--accent);
  }
  .add {
    padding: 10px 16px;
  }
  .chip {
    border: 0;
    border-radius: 9px;
    padding: 8px 12px;
    background: var(--fill);
    font-size: 14px;
    color: var(--accent);
  }
  .chip:disabled {
    opacity: 0.4;
  }
  .link {
    border: 0;
    background: none;
    font-size: 14px;
    padding: 2px 0;
  }
  .danger {
    color: var(--red, #e5484d);
  }
</style>
