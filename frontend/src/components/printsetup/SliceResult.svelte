<script>
  // Print setup: result of the slice (time, weight, layers, cost, per colour, several plates).
  import Icon from '../Icon.svelte';
  import { t, i18n } from '../../lib/i18n.svelte.js';
  import { duration, grams } from '../../lib/printers.svelte.js';
  import { money } from '../../lib/spools.svelte.js';
  import { sliceTimeText } from '../../lib/slicetime.js';

  let { draft: d } = $props();

  const result = $derived(d.result);
  const cost = $derived(d.cost);
  const end = $derived(d.end);
  // how long slicing took ("Sliced in 4.2 s", "From the cache")
  const sliceTime = $derived(sliceTimeText(result, !!d.slice?.params?.device, i18n.lang));
</script>

<section class="summary" aria-live="polite">
  <div class="stats">
    <div class="stat">
      <Icon name="clock" size={20} />
      <span class="v">{duration(result.seconds)}</span>
      <span class="k">
        {end
          ? end.days > 0
            ? t('printers.done_at_tomorrow', { time: end.time })
            : t('printers.done_at', { time: end.time })
          : t('print.time')}
      </span>
    </div>
    <div class="stat">
      <Icon name="scale" size={20} />
      <span class="v">{grams(result.grams_total)}</span>
      <span class="k">{t('print.weight')}</span>
    </div>
    <div class="stat">
      <Icon name="layers" size={20} />
      <span class="v">
        {result.height ? `${String(Math.round(result.height * 10) / 10).replace('.', ',')} mm` : '–'}
      </span>
      <span class="k">{t('print.layers', { n: result.layers ?? '–' })}</span>
    </div>
  </div>
  {#if cost?.cost && cost.energy_cost}
    <p class="cost">
      {t('print.cost_total', {
        total: money(cost.cost_total, cost.currency),
        filament: money(cost.cost, cost.currency),
        power: money(cost.energy_cost, cost.currency),
      })}
    </p>
  {:else if cost?.cost}
    <p class="cost">{t('print.cost', { cost: money(cost.cost, cost.currency) })}</p>
  {/if}
  {#if sliceTime}
    <p class="cost slicetime">{t(sliceTime.key, sliceTime.vars)}</p>
  {/if}
  {#if (result.grams?.filter((g) => g > 0).length ?? 0) > 1}
    <div class="per-color">
      {#each result.grams as g, i}
        {#if g > 0}
          <span>
            <i style:background={d.toolFor(i)?.color || d.filaments[i]?.color || 'var(--fill)'}></i>{grams(g)}
          </span>
        {/if}
      {/each}
    </div>
  {/if}
  {#if d.groupSlices.length}
    <div class="group">
      {#each d.groupSlices as g, i (i)}
        <div class="gline" class:cur={d.extraEdits.length ? i === 0 : g.plate === d.plate}>
          <span>{t('print.plate_n', { n: g.plate })}</span>
          {#if g.s?.status === 'done'}
            <span>{duration(g.s.result.seconds)} · {grams(g.s.result.grams_total)}</span>
          {:else if g.s?.status === 'failed'}
            <span class="bad">{t('print.slice_failed_short')}</span>
          {:else}
            <span class="spin small"></span>
          {/if}
        </div>
      {/each}
      {#if d.groupTotal}
        <div class="gline total">
          <span>{t('print.plates_total', { n: d.groupSlices.length })}</span><span>
            {duration(d.groupTotal.seconds)} · {grams(d.groupTotal.grams)}
          </span>
        </div>
      {/if}
    </div>
  {/if}
</section>

<style>
  .summary {
    margin-top: 16px;
    padding: 16px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    justify-content: center;
  }
  .stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }
  .stat {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 2px;
    color: var(--text-2);
  }
  .stat .v {
    font-size: 20px;
    font-weight: 700;
    color: var(--text);
    font-variant-numeric: tabular-nums;
  }
  .stat .k {
    font-size: 12px;
  }
  .per-color {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 6px 14px;
    margin-top: 12px;
    font-size: 13px;
    color: var(--text-2);
  }
  .per-color span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .per-color i {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .cost {
    margin: 10px 0 0;
    text-align: center;
    font-size: 13px;
    color: var(--text-2);
  }
  /* how long slicing took: right under the cost as one block, always one line (phones too) */
  .cost + .slicetime {
    margin-top: 2px;
  }
  .slicetime {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .group {
    margin-top: 12px;
    padding-top: 10px;
    border-top: 0.5px solid var(--separator);
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 14px;
  }
  .gline {
    display: flex;
    justify-content: space-between;
    align-items: center;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .gline.cur {
    color: var(--text);
  }
  .gline.total {
    color: var(--text);
    font-weight: 600;
  }
  .gline .bad {
    color: var(--red, #e5484d);
  }
  .spin {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
