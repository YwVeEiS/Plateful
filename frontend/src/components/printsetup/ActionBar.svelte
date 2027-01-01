<script>
  // Print setup: status line and buttons at the bottom (Preview, Print/Queue, ⋯ with queue and only upload).
  import Button from '../Button.svelte';
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Sheet from '../Sheet.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { duration, grams } from '../../lib/printers.svelte.js';
  import { act, preview, enqueue, cancelChain, sliceErrorText, heldText } from '../../lib/printsetup-send.js';

  let { draft: d } = $props();

  const slice = $derived(d.slice);
  const fresh = $derived(d.result && !d.stale);
  const errText = $derived(sliceErrorText(d));
  const end = $derived(d.end);
  const n = $derived(d.checksShown);

  function toChecks() {
    document.getElementById('precheck')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
</script>

<div class="go" class:hidden={d.editing || d.painting}>
  <p class="status" aria-live="polite">
    {#if d.chaining}
      <span class="spin small"></span>
      <span>
        {slice?.status === 'done'
          ? t('print.chain_starting')
          : slice?.status === 'device'
            ? t('print.chain_device')
            : t(`print.chain_${d.chain.action}`)}
      </span>
    {:else if d.slicing}
      <span class="spin small"></span>
      <span>
        {slice?.status === 'queued'
          ? t('print.slice_queued')
          : slice?.status === 'device'
            ? t('print.slicing_device')
            : t('print.slicing')}
      </span>
    {:else if errText && !d.stale}
      <span class="bad"><Icon name="warning" size={16} stroke={2} />{errText}</span>
    {:else if d.held}
      <span class="warn">
        <Icon name="warning" size={16} stroke={2} />{t('print.held', {
          reason: heldText(d.held, d.chain?.reason_data),
        })}
      </span>
    {:else if d.pool && !fresh}
      <span>{t('pool.ready_text')}</span>
    {:else if d.printerOffline}
      <span>{t('print.offline')}</span>
    {:else if fresh}
      <span class="sum">
        {duration(d.groupTotal?.seconds ?? d.result.seconds)} · {grams(
          d.groupTotal?.grams ?? d.result.grams_total,
        )}{end && !d.groupTotal
          ? ` · ${end.days > 0 ? t('printers.done_at_tomorrow', { time: end.time }) : t('printers.done_at', { time: end.time })}`
          : ''}
      </span>
    {:else if d.stale}
      <span>{t('print.slice_stale')}</span>
    {:else}
      <span>{t(d.primary === 'queue' ? 'print.ready_queue' : 'print.ready')}</span>
    {/if}
    {#if n && !d.chaining && !d.slicing}
      <button
        type="button"
        class="checkchip"
        onclick={toChecks}
        aria-label={`${t('precheck.title')}: ${n === 1 ? t('precheck.count_one') : t('precheck.count', { n })}`}
      >
        <Icon name="warning" size={14} stroke={2.2} />{n}
      </button>
    {/if}
  </p>
  <div class="go-row" class:two={d.chaining || d.pool}>
    {#if d.chaining}
      <Button kind="secondary" onclick={() => cancelChain(d)}>{t('common.cancel')}</Button>
      <Button full disabled>{t(`print.chain_btn_${d.chain.action}`)}</Button>
    {:else}
      <Button
        kind="secondary"
        disabled={!fresh && (!d.canSlice || d.slicing)}
        busy={d.slicing && d.afterSlice === 'preview'}
        onclick={() => preview(d)}
      >
        <Icon name="eye" size={18} stroke={2} />{t('print.preview')}
      </Button>
      {#if d.pool}
        <Button full disabled={!d.canSlice || d.enqueuing} busy={d.enqueuing} onclick={() => enqueue(d)}>
          <Icon name="layers" size={18} stroke={2.2} />{t('pool.enqueue')}
        </Button>
      {:else}
        <Button
          full
          disabled={!d.canGo || d.printerOffline}
          busy={d.sending === d.primary}
          onclick={() => act(d, d.primary)}
        >
          <Icon name="play" size={18} stroke={2.2} />{t(d.primary === 'queue' ? 'print.queue' : 'print.go')}
        </Button>
        <Button kind="secondary" aria-label={t('print.more_actions')} onclick={() => (d.actionsOpen = true)}>
          <Icon name="more" size={20} stroke={2.6} />
        </Button>
      {/if}
    {/if}
  </div>
</div>

<Sheet open={d.actionsOpen} title={t('print.more_actions')} onclose={() => (d.actionsOpen = false)}>
  <List footer={t('print.actions_hint')}>
    {#if d.primary !== 'queue'}
      <Row
        title={t('print.queue')}
        subtitle={t('print.queue_text')}
        disabled={!d.canGo}
        onclick={() => act(d, 'queue')}
      />
    {/if}
    <Row
      title={t('print.upload')}
      subtitle={t('print.upload_text')}
      disabled={!d.canGo || d.printerOffline}
      onclick={() => act(d, 'upload')}
    />
  </List>
</Sheet>

<style>
  .go.hidden {
    display: none;
  }
  .go {
    position: sticky;
    bottom: calc(var(--tabbar-h) + var(--safe-bottom) + 8px);
    z-index: 5;
    margin-top: 8px;
    padding: 12px;
    border-radius: var(--r-lg);
    background: var(--bar);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    backdrop-filter: saturate(180%) blur(20px);
    box-shadow: var(--shadow);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  @media (min-width: 768px) {
    .go {
      bottom: 16px;
    }
  }
  /* two columns in a window that is tall enough: the page doesn't scroll, the bar sits below the columns */
  @media (min-width: 900px) and (min-height: 520px) {
    .go.go {
      position: static;
    }
  }
  /* ultrawide: print buttons below the settings instead of across the whole width */
  @media (min-width: 1900px) {
    .go.go {
      max-width: 940px;
      margin-left: auto;
    }
  }
  @media (min-width: 2800px) {
    .go.go {
      max-width: 1420px;
    }
  }
  .go-row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) 44px;
    gap: 8px;
  }
  .go-row.two {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .go-row > :global(.btn:nth-child(3)) {
    padding: 0;
  }
  .go-row > :global(.btn) {
    min-width: 0;
    overflow: hidden;
  }
  /* very narrow phones (320 px): without icons and with less padding both buttons fit */
  @media (max-width: 359px) {
    .go-row > :global(.btn:not(:nth-child(3))) {
      padding: 0 10px;
      font-size: 15px;
    }
    .go-row > :global(.btn:not(:nth-child(3)) svg) {
      display: none;
    }
  }
  .status {
    margin: 0;
    min-height: 18px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    text-align: center;
    font-size: 13px;
    line-height: 1.3;
    color: var(--text-2);
  }
  .status span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .status .sum {
    color: var(--text);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .status .bad {
    color: var(--danger);
  }
  .status .warn {
    color: var(--warning, #ff9500);
  }
  /* pre-print check: how many notes, tap scrolls to the card */
  .checkchip {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border: 0;
    border-radius: 999px;
    background: color-mix(in srgb, var(--warning, #ff9500) 18%, transparent);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
  }
  .checkchip :global(svg) {
    color: var(--warning, #ff9500);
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
