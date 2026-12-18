<script>
  // History of one model: every print with printer, settings, filaments, time, grams, cost and result.
  // Per print: "Print with these settings" (print setup preset from that slice) and "Exactly the same again"
  // (the same G-code, RepeatPrint) while the slice result is still there. Backend: GET /files/{id}/prints.
  // Phone: sheet from the bottom, desktop: sheet on the right.
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import RepeatPrint from './RepeatPrint.svelte';
  import Troubleshoot from './troubleshoot/Troubleshoot.svelte';
  import { get } from '../lib/api.js';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { duration } from '../lib/printers.svelte.js';
  import { grams, money } from '../lib/spools.svelte.js';

  let { open = $bindable(false), file = null } = $props();

  let items = $state(null);
  let currency = $state('EUR');
  let error = $state(null);
  let noThumb = $state({});
  let repeatOpen = $state(false);
  let repeatJob = $state(null);
  let troubleOpen = $state(false);
  let troubleJob = $state(null);

  const name = $derived(file ? file.name.replace(/\.[^.]+$/, '') : '');

  let seq = 0;
  $effect(() => {
    if (!open || !file) return;
    const my = ++seq;
    items = null;
    error = null;
    get(`/files/${file.id}/prints`)
      .then((r) => {
        if (my !== seq) return;
        items = r.items;
        currency = r.currency || 'EUR';
      })
      .catch((e) => {
        if (my === seq) error = e;
      });
  });

  function settings(s) {
    if (!s) return '';
    const parts = [];
    if (s.process) parts.push(s.process);
    else if (s.quality) parts.push(t(`print.q.${s.quality}`));
    if (s.supports) parts.push(`${t('print.supports')}: ${t(`print.s.${s.supports}`)}`);
    if (s.adhesion) parts.push(`${t('print.adhesion')}: ${t(`print.a.${s.adhesion}`)}`);
    if (s.advanced) parts.push(t('library.history_advanced', { n: s.advanced }));
    if (s.edited) parts.push(t('library.history_edited'));
    return parts.join(' · ');
  }

  function figures(it) {
    const parts = [];
    if (it.seconds) parts.push(duration(it.seconds));
    else if (it.planned_seconds) parts.push(t('library.history_planned', { time: duration(it.planned_seconds) }));
    if (it.grams) parts.push(grams(it.grams));
    if (it.cost) parts.push(money(it.cost, currency) + (it.estimated ? ` (${t('library.history_estimated')})` : ''));
    return parts.join(' · ');
  }

  function again(it) {
    repeatJob = it.id;
    open = false;
    repeatOpen = true;
  }

  function trouble(it) {
    troubleJob = it;
    open = false;
    troubleOpen = true;
  }
</script>

<Sheet bind:open side title={file ? t('library.history_title', { name }) : ''}>
  {#if error}
    <p class="note">{errorText(error)}</p>
  {:else if !items}
    <p class="note">{t('common.loading')}</p>
  {:else if !items.length}
    <p class="note">{t('library.history_empty')}</p>
  {:else}
    <ul class="list">
      {#each items as it (it.id)}
        <li class="item">
          <div class="head">
            <span class="thumb">
              {#if it.thumbnail && !noThumb[it.id]}
                <img src={it.thumbnail} alt="" loading="lazy" onerror={() => (noThumb[it.id] = true)} />
              {:else}
                <Icon name="cube" size={26} stroke={1.4} />
              {/if}
            </span>
            <span class="text">
              <span class="when">{formatDate(it.finished_at || it.started_at, { time: true })}</span>
              <span class="sub">{it.printer || '–'}</span>
              <span class="status {it.status}" class:bad={it.rating === 'bad'}>
                {t(`library.history_status.${it.status}`)}{#if it.status === 'done' && it.rating === 'bad'}
                  · {t('trouble.history_bad')}{/if}
              </span>
            </span>
          </div>
          {#if settings(it.settings)}<p class="line">{settings(it.settings)}</p>{/if}
          {#if it.filaments?.length}
            <p class="line fils">
              {#each it.filaments as f, i (i)}
                <span class="fil">
                  <span class="dot" style:background={f.color || 'var(--fill-2)'}></span>{f.material || '?'}
                </span>
              {/each}
            </p>
          {/if}
          {#if figures(it)}<p class="line">{figures(it)}</p>{/if}
          <div class="acts">
            {#if it.slice_ready}
              <Button kind="secondary" size="sm" full onclick={() => again(it)}>
                <Icon name="refresh" size={15} stroke={2.2} />{t('library.history_again_same')}
              </Button>
            {/if}
            <Button kind="gray" size="sm" full href={`#/print/${file.id}?from=${it.slice_id}`}>
              <Icon name="sliders" size={15} stroke={2.2} />{t('library.history_again_settings')}
            </Button>
            <Button kind="gray" size="sm" full onclick={() => trouble(it)}>
              <Icon name="bulb" size={15} stroke={2.2} />{t('trouble.title')}
            </Button>
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</Sheet>

<RepeatPrint bind:open={repeatOpen} jobId={repeatJob} />
<Troubleshoot bind:open={troubleOpen} job={troubleJob} />

<style>
  .note {
    color: var(--text-2);
    text-align: center;
    padding: 24px 0;
    margin: 0;
  }
  .list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .item {
    background: var(--surface);
    border-radius: var(--r-lg);
    box-shadow: var(--shadow-sm);
    padding: 12px;
    min-width: 0;
  }
  .head {
    display: flex;
    gap: 12px;
    align-items: center;
    min-width: 0;
  }
  .thumb {
    flex: none;
    display: grid;
    place-items: center;
    width: 64px;
    height: 48px;
    border-radius: var(--r);
    background: var(--fill);
    color: var(--text-3);
    overflow: hidden;
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .when {
    font-weight: 600;
  }
  .sub,
  .when {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sub {
    font-size: 13px;
    color: var(--text-2);
  }
  .status {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-2);
  }
  .status.done {
    color: var(--success);
  }
  .status.failed,
  .status.bad {
    color: var(--danger);
  }
  .line {
    margin: 8px 0 0;
    font-size: 13px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .fils {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
  }
  .fil {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .dot {
    flex: none;
    width: 12px;
    height: 12px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 18%, transparent);
  }
  .acts {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 10px;
  }
</style>
