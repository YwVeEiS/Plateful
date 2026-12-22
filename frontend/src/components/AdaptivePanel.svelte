<script>
  // Adaptive layer height of the chosen object (lib/adaptive.js): switch, quality slider, chart of the layer height
  // over the height. The server computes the profile the way slicing writes it (preview: POST /slices/adaptive).
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { QUALITY, layerCount, uniformCount, span, chartPaths, rangesWithHeight } from '../lib/adaptive.js';

  let { viewer, target, preview = null } = $props();

  const W = 220;
  const H = 120;
  const on = $derived(!!target?.adaptive);
  let quality = $state(QUALITY);
  let result = $state(null); // {objects, limits, shared, skipped} of the last preview
  let busy = $state(false);
  let err = $state(null);
  let seq = 0;

  // slider follows the chosen object
  $effect(() => {
    quality = target?.adaptive?.quality ?? QUALITY;
  });

  function set(value) {
    viewer?.act('setAdaptive', target.src, value);
  }

  // new preview when the object, its height, its ranges or the quality change (debounced)
  const key = $derived(
    on && preview ? JSON.stringify([target.src, target.adaptive, target.ranges, Math.round(target.height * 100)]) : '',
  );
  $effect(() => {
    if (!key) {
      result = null;
      err = null;
      return;
    }
    const n = ++seq;
    busy = true;
    const timer = setTimeout(async () => {
      try {
        const r = await preview();
        if (n === seq) {
          result = r;
          err = null;
        }
      } catch (e) {
        if (n === seq) err = e;
      } finally {
        if (n === seq) busy = false;
      }
    }, 400);
    return () => clearTimeout(timer);
  });

  const obj = $derived(on ? result?.objects?.[String(target.src)] : null);
  const lim = $derived(result?.limits);
  const paths = $derived(obj && lim ? chartPaths(obj.profile, obj.height, lim, W, H) : null);
  const count = $derived(obj ? layerCount(obj.profile, obj.height) : 0);
  const plain = $derived(obj && lim ? uniformCount(obj.height, lim.first, lim.layer) : 0);
  const hs = $derived(obj ? span(obj.profile) : [0, 0]);
  const skipped = $derived(on && (result?.skipped ?? []).includes(target.src));
  const mm = (v) => (Math.round(v * 100) / 100).toLocaleString(undefined, { maximumFractionDigits: 2 });
</script>

<p class="sub">{t('adaptive.title')}</p>
<p class="hint">{t('adaptive.hint')}</p>
{#if !on}
  <button type="button" class="chip" onclick={() => set({ quality })}>{t('adaptive.apply')}</button>
{:else}
  <div class="card">
    <label class="slider">
      <span class="ends"><span>{t('adaptive.quality')}</span><span>{t('adaptive.speed')}</span></span>
      <input
        type="range"
        min="0"
        max="1"
        step="0.05"
        bind:value={quality}
        onchange={() => set({ quality: Number(quality) })}
        aria-label={t('adaptive.slider')}
      />
    </label>
    {#if paths?.line}
      <div class="chart">
        <svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" aria-label={t('adaptive.chart')}>
          <path class="area" d={paths.area} />
          <path class="line" d={paths.line} vector-effect="non-scaling-stroke" />
        </svg>
        <span class="z top">{mm(obj.height)} mm</span>
        <span class="z bottom">0</span>
      </div>
      <div class="axis">
        <span>{mm(lim.min)} mm</span><span>{t('adaptive.axis')}</span><span>{mm(lim.max)} mm</span>
      </div>
      <p class="hint">{t('adaptive.summary', { n: count, m: plain, lo: mm(hs[0]), hi: mm(hs[1]) })}</p>
    {:else if busy}
      <p class="hint">{t('adaptive.busy')}</p>
    {:else if err}
      <p class="hint warn">{errorText(err)}</p>
    {:else if skipped}
      <p class="hint warn">{t('adaptive.copies')}</p>
    {:else if result}
      <p class="hint">{t('adaptive.flat')}</p>
    {/if}
    {#if rangesWithHeight(target.ranges)}<p class="hint">{t('adaptive.ranges')}</p>{/if}
    {#if result?.shared}<p class="hint">{t('adaptive.shared')}</p>{/if}
    <button type="button" class="link" onclick={() => set(null)}>{t('adaptive.reset')}</button>
  </div>
{/if}

<style>
  .hint {
    margin: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .warn {
    color: var(--red, #e5484d);
  }
  .sub {
    margin: 6px 0 0;
    font-weight: 600;
    font-size: 15px;
  }
  .chip {
    border: 0;
    border-radius: 9px;
    padding: 8px 6px;
    background: var(--fill);
    font-size: 14px;
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: 8px;
    border-radius: 12px;
    background: var(--fill);
    padding: 8px 10px 10px;
  }
  .slider {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 12px;
    color: var(--text-2);
  }
  .slider input {
    width: 100%;
    accent-color: var(--accent);
  }
  .ends,
  .axis {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .chart {
    position: relative;
    height: 120px;
    border-radius: 9px;
    background: var(--surface);
    overflow: hidden;
  }
  .chart svg {
    display: block;
    width: 100%;
    height: 100%;
  }
  .area {
    fill: var(--accent);
    opacity: 0.18;
  }
  .line {
    fill: none;
    stroke: var(--accent);
    stroke-width: 2;
  }
  .z {
    position: absolute;
    right: 6px;
    font-size: 11px;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .z.top {
    top: 4px;
  }
  .z.bottom {
    bottom: 4px;
  }
  .link {
    align-self: flex-start;
    border: 0;
    background: none;
    font-size: 14px;
    padding: 2px 0;
    color: var(--red, #e5484d);
  }
</style>
