<script>
  // Skip objects of a plate: before the start (job in the queue, sent once the printer runs it) or during the
  // print (right away, can't be undone). Tap them on the plate or in the list. Backend: printing.py (objects).
  import Sheet from './Sheet.svelte';
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { get, post, put } from '../lib/api.js';
  import { toast } from '../lib/ui.svelte.js';
  import { upsertJob } from '../lib/printers.svelte.js';

  // printerId: running print; job: job that hasn't started yet
  let { open = $bindable(false), printerId = null, job = null } = $props();

  let data = $state(null);
  let picked = $state([]);
  let confirming = $state(false);
  let saving = $state(false);

  const live = $derived(!job);
  const objs = $derived(data?.objects ?? []);
  const skippedLive = $derived(live ? (data?.skipped ?? []).map((x) => x.toUpperCase()) : []);
  const isSkipped = (o) => skippedLive.includes(o.id.toUpperCase());
  const isPicked = (o) => picked.includes(o.id);
  const left = $derived(objs.filter((o) => !isSkipped(o) && !isPicked(o)).length);
  const newPicks = $derived(picked.filter((id) => !skippedLive.includes(id.toUpperCase())));

  $effect(() => {
    if (!open) {
      data = null;
      confirming = false;
      return;
    }
    const url = job ? `/jobs/${job.id}/objects` : `/printers/${printerId}/objects`;
    get(url)
      .then((r) => {
        data = r;
        picked = live ? [] : [...(r.skipped ?? [])];
      })
      .catch((e) => {
        toast(errorText(e), { kind: 'error' });
        open = false;
      });
  });

  function toggle(o) {
    if (isSkipped(o)) return;
    confirming = false;
    picked = isPicked(o) ? picked.filter((x) => x !== o.id) : [...picked, o.id];
  }

  // drawing area: the bed, or the objects with some room around them
  const view = $derived.by(() => {
    if (data?.bed?.[0] > 0) return [0, 0, data.bed[0], data.bed[1]];
    const pts = objs.flatMap((o) => o.polygon);
    if (!pts.length) return [0, 0, 100, 100];
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const [x0, y0] = [Math.min(...xs) - 10, Math.min(...ys) - 10];
    return [x0, y0, Math.max(...xs) + 10 - x0, Math.max(...ys) + 10 - y0];
  });

  function center(o) {
    const p = o.polygon;
    if (!p.length) return [0, 0];
    return [p.reduce((s, q) => s + q[0], 0) / p.length, p.reduce((s, q) => s + q[1], 0) / p.length];
  }

  async function save() {
    if (live && !confirming) {
      confirming = true;
      return;
    }
    saving = true;
    try {
      if (live) {
        await post(`/printers/${printerId}/objects/skip`, { ids: newPicks });
        toast(t('skip.done', { n: newPicks.length }));
      } else {
        upsertJob(await put(`/jobs/${job.id}/skip`, { ids: picked }));
        toast(t('skip.saved'));
      }
      open = false;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      saving = false;
      confirming = false;
    }
  }
</script>

<Sheet bind:open title={t('skip.title')}>
  {#if !data}
    <p class="sheet-text">{t('common.loading')}</p>
  {:else if objs.length < 2}
    <p class="sheet-text">{t('skip.none')}</p>
  {:else}
    {#if confirming}<p class="sheet-text warn">{t('skip.confirm', { n: newPicks.length })}</p>
    {:else if left === 0}<p class="sheet-text warn">{t('skip.not_all')}</p>
    {:else}<p class="sheet-text">{live ? t('skip.text_live') : t('skip.text_job')}</p>{/if}
    <svg
      class="plate"
      viewBox={`${view[0]} ${-(view[1] + view[3])} ${view[2]} ${view[3]}`}
      role="group"
      aria-label={t('skip.title')}
    >
      <rect x={view[0]} y={-(view[1] + view[3])} width={view[2]} height={view[3]} rx="4" class="bed" />
      {#each objs as o, i (o.id)}
        {@const c = center(o)}
        <g
          class="obj"
          class:skipped={isSkipped(o)}
          class:picked={isPicked(o)}
          class:current={live && data.current && data.current.toUpperCase() === o.id.toUpperCase()}
          role="button"
          tabindex="-1"
          aria-label={o.name}
          onclick={() => toggle(o)}
          onkeydown={(e) => e.key === 'Enter' && toggle(o)}
        >
          <!-- a bigger area to tap for small objects -->
          <circle class="hit" cx={c[0]} cy={-c[1]} r={Math.max(view[2], view[3]) / 28} />
          {#if o.polygon.length >= 3}
            <polygon points={o.polygon.map((p) => `${p[0]},${-p[1]}`).join(' ')} />
          {:else}
            <circle cx={c[0]} cy={-c[1]} r="6" />
          {/if}
          <text
            x={c[0]}
            y={-c[1]}
            text-anchor="middle"
            dominant-baseline="central"
            style:font-size={`${Math.max(view[2], view[3]) / 22}px`}
          >
            {i + 1}
          </text>
        </g>
      {/each}
    </svg>
    <List>
      {#each objs as o, i (o.id)}
        <Row onclick={isSkipped(o) ? undefined : () => toggle(o)} chevron={false} disabled={isSkipped(o)}>
          <span class="mtext">
            <span><b class="num">{i + 1}</b> {o.name}</span>
            {#if isSkipped(o)}<small>{t('skip.skipped')}</small>
            {:else if live && data.current && data.current.toUpperCase() === o.id.toUpperCase()}<small>
                {t('skip.current')}
              </small>{/if}
          </span>
          {#snippet trailing()}
            {#if isPicked(o) || isSkipped(o)}<Icon
                name="close"
                size={18}
                stroke={2.6}
                class={isSkipped(o) ? 'gone' : 'cross'}
              />{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
  {/if}
  {#snippet actions()}
    {#if data && objs.length >= 2}
      {#if live}
        <Button
          kind={confirming ? 'danger' : 'primary'}
          size="lg"
          full
          busy={saving}
          disabled={!newPicks.length || left === 0}
          onclick={save}
        >
          {confirming
            ? t('skip.confirm_yes')
            : newPicks.length
              ? t('skip.skip_n', { n: newPicks.length })
              : t('skip.pick')}
        </Button>
      {:else}
        <Button size="lg" full busy={saving} disabled={left === 0} onclick={save}>{t('skip.save')}</Button>
      {/if}
    {/if}
  {/snippet}
</Sheet>

<style>
  .sheet-text {
    font-size: 15px;
    color: var(--text-2);
    padding: 4px 4px 10px;
  }
  .warn {
    color: var(--danger);
  }
  .plate {
    display: block;
    width: 100%;
    max-height: 46vh;
    margin: 0 0 14px;
  }
  .bed {
    fill: var(--fill);
  }
  .obj {
    cursor: pointer;
  }
  .obj .hit {
    fill: transparent;
    stroke: none;
  }
  .obj polygon,
  .obj circle:not(.hit) {
    fill: var(--accent-soft);
    stroke: var(--accent);
    stroke-width: 1;
    vector-effect: non-scaling-stroke;
  }
  .obj text {
    fill: var(--text);
    font-weight: 700;
    pointer-events: none;
  }
  .obj.current polygon,
  .obj.current circle:not(.hit) {
    stroke-width: 3;
  }
  .obj.picked polygon,
  .obj.picked circle:not(.hit) {
    fill: color-mix(in srgb, var(--danger) 35%, transparent);
    stroke: var(--danger);
  }
  .obj.skipped {
    cursor: default;
  }
  .obj.skipped polygon,
  .obj.skipped circle:not(.hit) {
    fill: transparent;
    stroke: var(--text-3);
    stroke-dasharray: 4 3;
  }
  .obj.skipped text {
    fill: var(--text-3);
  }
  .mtext {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .mtext small {
    color: var(--text-2);
    font-size: 13px;
  }
  .num {
    display: inline-block;
    min-width: 1.4em;
    color: var(--accent);
  }
  :global(.cross) {
    color: var(--danger);
  }
  :global(.gone) {
    color: var(--text-3);
  }
</style>
