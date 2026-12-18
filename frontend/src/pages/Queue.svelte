<script>
  // Queue across printers (feature 8): orders wait for the next free printer that fits. Ready ones are started
  // here after "Plate clear?" (#/queue?start=<id> from the notification opens that question right away).
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Button from '../components/Button.svelte';
  import Sheet from '../components/Sheet.svelte';
  import List from '../components/List.svelte';
  import OrderCard from '../components/OrderCard.svelte';
  import { api, post } from '../lib/api.js';
  import { shortName } from '../lib/names.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { route } from '../lib/router.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { startPrinters, printerById } from '../lib/printers.svelte.js';
  import { orderStore, startOrders, loadOrders, upsertOrder, sortedOrders } from '../lib/orders.svelte.js';
  import { isLocalMode } from '../lib/nativeapp.js';

  startPrinters();
  startOrders();
  loadOrders();

  const lists = $derived(sortedOrders(orderStore.orders));
  let asking = $state(null); // order waiting for "Plate clear?"
  let busy = $state(false);

  // from the notification: ask right away
  let askedFor = null;
  $effect(() => {
    const id = Number(route.query.start) || null;
    if (!id || askedFor === id || !orderStore.loaded) return;
    askedFor = id;
    const o = orderStore.orders.find((x) => x.id === id && x.status === 'ready');
    if (o) start(o);
  });

  function needsPlate(o) {
    const p = printerById(o.printer_id);
    return p?.state?.status === 'finished' && !p.plate_clear;
  }

  async function start(o, plateConfirmed = false) {
    if (!plateConfirmed && needsPlate(o)) {
      asking = o;
      return;
    }
    busy = true;
    try {
      const r = await post(`/orders/${o.id}/start`, { plate_confirmed: plateConfirmed });
      upsertOrder(r);
      asking = null;
      toast(t('queue.started', { name: shortName(o.name), printer: shortName(printerById(o.printer_id)?.name ?? '') }));
    } catch (e) {
      if (e.code === 'plate_not_clear') asking = o;
      else toast(errorText(e), { kind: 'error', ms: 4500 });
    } finally {
      busy = false;
    }
  }

  async function release(o) {
    try {
      upsertOrder(await post(`/orders/${o.id}/release`, {}));
      if (o.status !== 'failed') toast(t('queue.released'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  async function remove(o) {
    try {
      await api(`/orders/${o.id}`, { method: 'DELETE' });
      upsertOrder({ ...o, status: 'cancelled' });
      toast(t('queue.removed'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  async function move(o, idx, dir) {
    try {
      upsertOrder(await api(`/orders/${o.id}`, { method: 'PATCH', body: { position: idx + 1 + dir } }));
      await loadOrders();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  const local = isLocalMode();
</script>

<Page title={t('queue.title')} subtitle={t('queue.subtitle')} narrow>
  {#if !orderStore.loaded}
    <div class="loading"><span class="spin"></span></div>
  {:else if orderStore.error && !orderStore.orders.length}
    <EmptyState icon="wifi-off" title={errorText(orderStore.error)}>
      <Button kind="secondary" onclick={loadOrders}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !lists.open.length && !lists.ended.length}
    <EmptyState icon="layers" title={t('queue.empty_title')} text={t('queue.empty_text')}>
      <Button href="#/print">{t('nav.print')}</Button>
    </EmptyState>
  {:else}
    {#if lists.open.length}
      <h2 class="group">{t('queue.group_open')}</h2>
      <ul class="list">
        {#each lists.open as o, i (o.id)}
          <OrderCard
            order={o}
            first={i === 0}
            last={i === lists.open.length - 1}
            onstart={() => start(o)}
            onrelease={() => release(o)}
            onremove={() => remove(o)}
            onmove={(dir) => move(o, i, dir)}
          />
        {/each}
      </ul>
    {/if}
    {#if lists.ended.length}
      <h2 class="group">{t('queue.group_ended')}</h2>
      <ul class="list">
        {#each lists.ended as o (o.id)}
          <OrderCard order={o} />
        {/each}
      </ul>
    {/if}
    {#if local}<p class="note">{t('pool.local')}</p>{/if}
  {/if}
</Page>

<Sheet open={!!asking} title={t('queue.plate_title')} onclose={() => (asking = null)}>
  <List footer={t('queue.plate_text', { name: printerById(asking?.printer_id)?.name ?? '' })}>
    <div class="pad">
      <Button full {busy} onclick={() => start(asking, true)}>{t('queue.plate_yes')}</Button>
    </div>
  </List>
</Sheet>

<style>
  .group {
    font-size: 13px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    color: var(--text-2);
    margin: 18px 4px 8px;
  }
  .list {
    display: grid;
    gap: 10px;
    padding: 0;
    margin: 0;
  }
  .note {
    font-size: 13px;
    color: var(--text-2);
    margin: 16px 4px;
  }
  .pad {
    padding: 12px;
  }
  .loading {
    display: grid;
    place-items: center;
    padding: 60px;
  }
</style>
