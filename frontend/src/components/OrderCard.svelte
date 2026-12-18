<script>
  // One order of the queue across printers: picture, name, status (with the printers that fit or what is missing),
  // wished colours and what can be done now (start, another printer, move, remove).
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { printerById } from '../lib/printers.svelte.js';

  let { order, first = false, last = false, onstart, onrelease, onremove, onmove } = $props();

  let noThumb = $state(false);
  const printer = $derived(order.printer_id ? printerById(order.printer_id) : null);
  const names = (ids) =>
    (ids ?? [])
      .map((id) => printerById(id)?.name)
      .filter(Boolean)
      .join(', ');
  const auto = $derived(!!printer?.settings?.auto_start);
  const progress = $derived(
    order.status === 'printing' && printer?.state?.progress != null ? Math.round(printer.state.progress * 100) : null,
  );

  const line = $derived.by(() => {
    const o = order;
    if (o.status === 'waiting') {
      if (o.fits?.length) return t('queue.waiting_fits', { names: names(o.fits) });
      if (o.missing) {
        const what = [o.missing.type, o.missing.color ? '●' : ''].filter(Boolean).join(' ') || '?';
        return t('queue.waiting_none', { what });
      }
      const why = (o.why ?? []).map((w) => t(`queue.why.${w}`)).join(', ');
      return why ? `${t('queue.waiting_none_plain')} (${why})` : t('queue.waiting_none_plain');
    }
    if (o.status === 'ready') {
      if (o.reason) return t(`queue.reason.${o.reason}`);
      return t(auto ? 'queue.ready_auto' : 'queue.ready_ask', { name: printer?.name ?? '' });
    }
    if (['slicing', 'sending', 'printing'].includes(o.status) && printer) {
      const pct = progress != null ? ` · ${progress} %` : '';
      return `${t(`queue.status.${o.status}`)} ${t('queue.on_printer', { name: printer.name })}${pct}`;
    }
    if (o.status === 'failed' && o.reason) return `${t('queue.status.failed')} · ${errorText({ code: o.reason })}`;
    return t(`queue.status.${o.status}`);
  });
</script>

<li class="card" data-status={order.status}>
  <div class="top">
    <span class="thumb">
      {#if !order.file_id || noThumb}
        <Icon name="cube" size={28} stroke={1.4} />
      {:else}
        <img src={`/api/files/${order.file_id}/thumb.png`} alt="" loading="lazy" onerror={() => (noThumb = true)} />
      {/if}
    </span>
    <span class="text">
      <span class="name"><Name name={order.name} /></span>
      <span class="sub">
        <span class="dots">
          {#each order.wants as w, i (i)}
            <i style:background={w.color || 'var(--fill)'} title={w.type || ''}></i>
          {/each}
        </span>
        <span class="mat">
          {[...new Set(order.wants.map((w) => w.type).filter(Boolean))].join(' · ') || '–'} · {t('queue.mode', {
            mode: t(`pool.mode_${order.color_mode}`),
          })}
        </span>
      </span>
      <span
        class="state"
        class:ok={order.status === 'ready' && !order.reason}
        class:bad={order.status === 'failed' || order.reason}
      >
        {line}
      </span>
    </span>
    {#if order.status === 'waiting' && onmove}
      <span class="move">
        <button type="button" class="mv up" disabled={first} aria-label={t('queue.up')} onclick={() => onmove(-1)}>
          <Icon name="chevron-down" size={18} stroke={2.4} />
        </button>
        <button type="button" class="mv" disabled={last} aria-label={t('queue.down')} onclick={() => onmove(1)}>
          <Icon name="chevron-down" size={18} stroke={2.4} />
        </button>
      </span>
    {/if}
  </div>
  {#if ['waiting', 'slicing', 'ready', 'failed'].includes(order.status)}
    <div class="actions">
      {#if order.status === 'ready'}
        <Button size="sm" onclick={onstart}><Icon name="play" size={16} stroke={2.2} />{t('queue.start')}</Button>
      {/if}
      {#if order.status === 'ready' || order.status === 'slicing'}
        <Button size="sm" kind="secondary" onclick={onrelease}>{t('queue.other')}</Button>
      {/if}
      {#if order.status === 'failed'}
        <Button size="sm" kind="secondary" onclick={onrelease}>
          <Icon name="refresh" size={16} stroke={2.2} />{t('queue.again')}
        </Button>
      {/if}
      <Button size="sm" kind="plain" onclick={onremove} aria-label={t('queue.remove')}>
        <Icon name="trash" size={16} stroke={2} />
      </Button>
    </div>
  {/if}
</li>

<style>
  .card {
    list-style: none;
    background: var(--card);
    border-radius: var(--radius, 14px);
    padding: 12px;
    display: grid;
    gap: 10px;
    min-width: 0;
  }
  .top {
    display: flex;
    gap: 12px;
    align-items: center;
    min-width: 0;
  }
  .thumb {
    flex: none;
    width: 56px;
    height: 56px;
    border-radius: 10px;
    background: var(--fill);
    display: grid;
    place-items: center;
    overflow: hidden;
    color: var(--text-3, var(--text-2));
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .text {
    display: grid;
    gap: 3px;
    min-width: 0;
    flex: 1;
  }
  .name {
    font-weight: 600;
  }
  .sub {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .dots {
    display: flex;
    gap: 3px;
    flex: none;
  }
  .dots i {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 1px solid var(--separator);
  }
  .mat {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .state {
    font-size: 13px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .state.ok {
    color: var(--green, #34c759);
    font-weight: 600;
  }
  .state.bad {
    color: var(--red, #ff3b30);
  }
  .move {
    display: grid;
    gap: 2px;
    flex: none;
  }
  .mv {
    border: none;
    background: var(--fill);
    color: var(--text);
    border-radius: 8px;
    width: 32px;
    height: 26px;
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  .mv.up :global(svg) {
    transform: rotate(180deg);
  }
  .mv:disabled {
    opacity: 0.35;
    cursor: default;
  }
  .actions {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
</style>
