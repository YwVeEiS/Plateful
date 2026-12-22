<script>
  // Printer page → "Maintenance" (B6): clean the bed, check nozzle/wiper, rods/belts, hotend swap. Counters come
  // from the prints that ran through Plateful since the last "Done"; a task is due at its interval (rough values,
  // admins change them per printer, 0 = no reminder). Tapping a row explains what to do.
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { get, post, put } from '../lib/api.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';

  let { printerId, busy = false } = $props();

  const ICONS = { bed: 'sparkles', nozzle: 'thermo', motion: 'gear', hotend: 'refresh' };
  const DUE = 'var(--warning)';
  const OK = 'var(--success)';

  let data = $state(null);
  let open = $state(null); // task id of the sheet
  let pending = $state('');
  let interval = $state('');

  async function load(id) {
    try {
      const r = await get(`/printers/${id}/maintenance`);
      if (id === printerId) data = r;
    } catch {
      data = null;
    }
  }
  $effect(() => {
    data = null;
    load(printerId);
  });
  // a print just ended: counters changed
  let wasBusy = false;
  $effect(() => {
    if (wasBusy && !busy) load(printerId);
    wasBusy = busy;
  });

  const task = $derived(data?.tasks.find((x) => x.id === open) ?? null);
  $effect(() => {
    if (task?.unit) interval = String(task.interval);
  });

  function unitText(x, n) {
    return t(`maint.unit_${x.unit}`, { n: x.unit === 'hours' ? Math.round(n) : n });
  }

  function subtitle(x) {
    if (!x.unit) return x.done_at ? t('maint.swapped_at', { date: formatDate(x.done_at) }) : t('maint.never_swapped');
    if (x.reason === 'adhesion') return t('maint.due_adhesion');
    if (!x.interval) return `${unitText(x, x.used)} · ${t('maint.off')}`;
    const count = t('maint.count', { used: unitText(x, x.used), interval: unitText(x, x.interval) });
    return x.due ? `${t('maint.due')} · ${count}` : count;
  }

  async function done(x) {
    pending = `done-${x.id}`;
    try {
      data = await post(`/printers/${printerId}/maintenance/${x.id}/done`, {});
      toast(x.id === 'hotend' && x.tool_offset ? t('maint.hotend_offset_toast') : t('maint.done_toast'), {
        ms: x.tool_offset ? 6000 : 2500,
      });
      open = null;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      pending = '';
    }
  }

  async function saveInterval(value) {
    pending = 'interval';
    try {
      data = await put(`/printers/${printerId}/maintenance/${task.id}`, { interval: value });
      toast(t('common.saved'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      pending = '';
    }
  }
</script>

{#if data}
  <List header={t('maint.title')} footer={t('maint.footer')}>
    {#each data.tasks as x (x.id)}
      <Row icon={ICONS[x.id]} tint={x.due ? DUE : x.unit ? OK : '#8e8e93'}>
        <button type="button" class="open" onclick={() => (open = x.id)}>
          <span class="name">{t(`maint.task_${x.id}`)}</span>
          <span class="sub" class:due={x.due}>{subtitle(x)}</span>
        </button>
        {#snippet trailing()}
          <Button
            kind={x.due ? 'secondary' : 'gray'}
            size="sm"
            busy={pending === `done-${x.id}`}
            onclick={() => done(x)}
          >
            {t(x.unit ? 'maint.mark_done' : 'maint.mark_swapped')}
          </Button>
        {/snippet}
      </Row>
    {/each}
  </List>
{/if}

<Sheet open={!!task} title={task ? t(`maint.task_${task.id}`) : ''} onclose={() => (open = null)}>
  {#if task}
    <p class="text">{t(`maint.how_${task.id}`)}</p>
    {#if task.reason === 'adhesion'}
      <p class="text note">{t('maint.adhesion_hint')}</p>
    {/if}
    {#if task.id === 'hotend' && task.tool_offset}
      <p class="text note">{t('maint.hotend_offset')}</p>
    {/if}
    {#if task.done_at}
      <p class="text muted">
        {t(task.unit ? 'maint.last_done' : 'maint.last_swapped', { date: formatDate(task.done_at) })}
      </p>
    {/if}
    {#if task.unit && session.user?.is_admin}
      <form class="interval" onsubmit={(e) => (e.preventDefault(), saveInterval(Number(interval)))}>
        <label for="maint-interval">{t(`maint.interval_${task.unit}`)}</label>
        <span class="field">
          <input id="maint-interval" type="number" inputmode="numeric" min="0" step="1" bind:value={interval} />
          <Button type="submit" size="sm" kind="secondary" busy={pending === 'interval'}>{t('common.save')}</Button>
        </span>
        <small>{t('maint.interval_hint', { n: unitText(task, task.default) })}</small>
        {#if task.interval !== task.default}
          <Button kind="gray" size="sm" onclick={() => saveInterval(null)}>{t('maint.interval_reset')}</Button>
        {/if}
      </form>
    {/if}
  {/if}
  {#snippet actions()}
    {#if task}
      <Button size="lg" full busy={pending === `done-${task.id}`} onclick={() => done(task)}>
        {t(task.unit ? 'maint.mark_done' : 'maint.mark_swapped')}
      </Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .open {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    min-width: 0;
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .name {
    font-size: 17px;
  }
  .sub {
    font-size: 13px;
    color: var(--text-2);
  }
  .sub.due {
    color: var(--warning);
  }
  .text {
    margin: 0 0 12px;
    line-height: 1.4;
  }
  .note {
    padding: 10px 12px;
    border-radius: 10px;
    background: color-mix(in srgb, var(--warning) 14%, transparent);
  }
  .muted {
    color: var(--text-2);
    font-size: 14px;
  }
  .interval {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
    margin-top: 4px;
  }
  .interval label {
    font-weight: 600;
  }
  .field {
    display: flex;
    gap: 8px;
    align-items: center;
  }
  .field input {
    width: 100px;
    height: 40px;
    padding: 0 12px;
    border-radius: var(--r);
    border: 0;
    box-shadow: inset 0 0 0 1px var(--separator);
    background: var(--surface);
    font-size: 17px;
    font-variant-numeric: tabular-nums;
  }
  .interval small {
    color: var(--text-2);
  }
</style>
