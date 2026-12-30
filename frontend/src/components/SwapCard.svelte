<script>
  // Printer page: a spool swap of the running print to act on (backend swapwatch.py, lib/swaps.js): which slot,
  // which colour, and "Swapped" when it can be confirmed (AMS slot that is free now, or the printer waits in the
  // pause). The state comes with the jobs (live message "swaps").
  import Button from './Button.svelte';
  import { post } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { store, printerById } from '../lib/printers.svelte.js';
  import { openSwaps, canConfirm, withSwaps } from '../lib/swaps.js';

  let { printerId } = $props();
  let busy = $state(0);

  const job = $derived(store.jobs.find((j) => j.printer_id === printerId && j.status === 'printing'));
  const open = $derived(openSwaps(job));
  const printer = $derived(printerById(printerId));
  const toolchanger = $derived(printer?.capabilities?.filament_system === 'toolchanger');
  const slotOf = (tool) =>
    t(toolchanger ? 'swap.tool' : 'swap.slot', {
      slot: (printer?.state?.tools ?? []).find((x) => x.index === tool)?.label ?? String(tool + 1),
    });

  async function done(s) {
    busy = s.n;
    try {
      const r = await post(`/jobs/${job.id}/swaps/${s.n}/done`, {});
      const swaps = (job.options?.swaps ?? []).map((x) => (x.n === s.n ? r.swap : x));
      const i = store.jobs.findIndex((j) => j.id === job.id);
      if (i >= 0) store.jobs[i] = withSwaps(job, swaps);
      toast(t(r.swap.state === 'done' ? 'swap.done_toast' : 'swap.done_toast_later'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = 0;
    }
  }
</script>

{#each open as s (s.n)}
  <section class="card" aria-live="polite">
    <span class="sw" style:background={s.to_color || 'var(--fill)'}></span>
    <div class="txt">
      <strong>{t('swap.card_title')}</strong>
      <span>
        {s.state === 'waiting'
          ? t(s.live ? 'swap.waiting' : 'swap.waiting_unload', { slot: slotOf(s.tool) })
          : s.live
            ? t('swap.now_live', { slot: slotOf(s.tool) })
            : t('swap.coming', { slot: slotOf(s.tool), layer: s.pause })}
      </span>
    </div>
    {#if canConfirm(s)}
      <Button size="sm" disabled={busy === s.n} onclick={() => done(s)}>{t('swap.done_btn')}</Button>
    {/if}
  </section>
{/each}

<style>
  .card {
    display: flex;
    align-items: center;
    gap: 12px;
    margin: 0 0 16px;
    padding: 12px 14px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
  }
  .txt {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 14px;
    color: var(--text-2);
  }
  .txt strong {
    color: var(--text);
  }
  .sw {
    width: 28px;
    height: 28px;
    flex: none;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
</style>
