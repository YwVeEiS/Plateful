<script>
  // Failure detection per printer (backend/app/detect.py): on/off, only notify or pause, sensitivity, status,
  // recent hits (frame, time, score, feedback).
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Switch from './Switch.svelte';
  import Segmented from './Segmented.svelte';
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import DetectFrame from './DetectFrame.svelte';
  import { get, post, put } from '../lib/api.js';
  import { t, errorText, formatDate, i18n } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { every } from '../lib/every.js';

  let { printerId } = $props();
  let d = $state(null);
  let busy = $state(false);

  async function load() {
    try {
      d = await get(`/printers/${printerId}/detect`);
    } catch {
      /* never mind, next try */
    }
  }

  // level and score change with every check of the backend: poll, but not while the page is hidden
  $effect(() => every(load, 20000));

  async function save(patch) {
    busy = true;
    try {
      d = await put(`/printers/${printerId}/detect`, {
        on: d.on,
        action: d.action,
        sensitivity: d.sensitivity,
        ...patch,
      });
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  const status = $derived.by(() => {
    if (!d) return '';
    if (!d.configured) return t('detect.not_configured');
    if (!d.on) return t('detect.off_hint');
    const local = session.local ? ` ${t('detect.local_hint')}` : '';
    if (!d.active) return t('detect.waiting') + local;
    if (d.error) return t(`detect.err_${d.error}`);
    const relaxed = d.relaxed ? ` ${t('detect.relaxed', { n: d.relaxed })}` : '';
    return t(`detect.level_${d.level}`) + relaxed + local;
  });

  // recent hits
  let showHits = $state(false);
  let hits = $state(null);
  let big = $state(null); // hit shown large
  async function openHits() {
    showHits = true;
    try {
      hits = (await get(`/printers/${printerId}/detections`)).detections;
    } catch (e) {
      hits = [];
      toast(errorText(e), { kind: 'error' });
    }
  }
  async function feedback(h, value) {
    try {
      const r = await post(`/detections/${h.id}/feedback`, { feedback: value });
      hits = hits.map((x) => (x.id === h.id ? r : x));
      load();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
  const score = (v) => v.toLocaleString(i18n.lang, { maximumFractionDigits: 2 });
</script>

{#if d}
  <List header={t('detect.title')} footer={status}>
    <Row icon="shield" tint="#5856d6" title={t('detect.watch')}>
      {#snippet trailing()}
        <Switch
          checked={d.on}
          disabled={busy || !d.configured}
          onchange={(v) => save({ on: v })}
          label={t('detect.watch')}
        />
      {/snippet}
    </Row>
    {#if d.on}
      <div class="pad">
        <span class="lbl">{t('detect.action')}</span>
        <Segmented
          value={d.action}
          label={t('detect.action')}
          onchange={(v) => save({ action: v })}
          options={[
            { value: 'notify', label: t('detect.notify') },
            { value: 'pause', label: t('detect.pause') },
          ]}
        />
        <span class="lbl">{t('detect.sensitivity')}</span>
        <Segmented
          value={d.sensitivity}
          label={t('detect.sensitivity')}
          onchange={(v) => save({ sensitivity: v })}
          options={[
            { value: 'low', label: t('detect.low') },
            { value: 'normal', label: t('detect.normal') },
            { value: 'high', label: t('detect.high') },
          ]}
        />
      </div>
    {/if}
    <Row icon="camera" tint="#ff9500" title={t('detect.hits')} onclick={openHits} chevron />
  </List>
{/if}

<Sheet bind:open={showHits} title={t('detect.hits')}>
  {#if hits === null}
    <p class="none">{t('common.loading')}</p>
  {:else if !hits.length}
    <p class="none">{t('detect.hits_none')}</p>
  {:else}
    <div class="hits">
      {#each hits as h (h.id)}
        <div class="hit" class:big={big === h.id}>
          {#if h.image_url}
            <button
              type="button"
              class="thumb"
              aria-label={t('detect.picture')}
              aria-expanded={big === h.id}
              onclick={() => (big = big === h.id ? null : h.id)}
            >
              <DetectFrame src={h.image_url} boxes={h.boxes} alt={t('detect.picture')} />
            </button>
          {/if}
          <div class="meta">
            <span class="sub">
              {t('detect.hit_sub', {
                time: formatDate(h.created_at, { time: true }),
                score: score(h.score),
                action: t(`detect.hit_${h.action}`),
              })}
            </span>
            <div class="fb" role="group" aria-label={t('detect.hits')}>
              {#each [['real', t('detect.fb_real')], ['false', t('detect.fb_false')]] as [v, label] (v)}
                <Button
                  size="sm"
                  kind={h.feedback === v ? 'primary' : 'gray'}
                  aria-pressed={h.feedback === v}
                  onclick={() => h.feedback !== v && feedback(h, v)}
                >
                  {label}
                </Button>
              {/each}
            </div>
          </div>
        </div>
      {/each}
    </div>
  {/if}
</Sheet>

<style>
  .pad {
    padding: 10px 16px 14px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .hits {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .hit {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
    gap: 12px;
    align-items: start;
    min-width: 0;
  }
  .hit.big {
    grid-template-columns: minmax(0, 1fr);
  }
  .thumb {
    padding: 0;
    border: 0;
    background: none;
    border-radius: var(--r-sm);
    overflow: hidden;
    cursor: zoom-in;
    min-width: 0;
  }
  .big .thumb {
    cursor: zoom-out;
  }
  .meta {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }
  .fb {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .sub,
  .none {
    font-size: 13px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .lbl {
    font-size: 13px;
    color: var(--text-2);
    margin-top: 4px;
  }
</style>
