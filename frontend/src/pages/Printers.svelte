<script>
  // Home page: one card per printer with live state and queue.
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Button from '../components/Button.svelte';
  import Icon from '../components/Icon.svelte';
  import PrinterCard from '../components/PrinterCard.svelte';
  import AddPrinter from '../components/AddPrinter.svelte';
  import PrinterSettings from '../components/PrinterSettings.svelte';
  import LearnCard from '../components/LearnCard.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { store, startPrinters, loadPrinters, modelLabel } from '../lib/printers.svelte.js';
  import { orderStore, startOrders, orderCounts } from '../lib/orders.svelte.js';

  startPrinters();
  startOrders();
  // queue across printers: "3 orders waiting" above the printers
  const orders = $derived(orderCounts(orderStore.orders));

  let adding = $state(false);
  let editing = $state(null);

  // printers that can't be reached go below the others as one compact list
  const isOffline = (p) => (p.state?.status ?? 'offline') === 'offline';
  const online = $derived(store.printers.filter((p) => !isOffline(p)));
  const offline = $derived(store.printers.filter(isOffline));

  const greeting = $derived.by(() => {
    const h = new Date().getHours();
    const key = h < 11 ? 'greeting_morning' : h < 18 ? 'greeting_day' : 'greeting_evening';
    return t(`printers.${key}`, { name: session.user?.display_name ?? '' });
  });
</script>

<Page title={t('printers.title')} subtitle={greeting} wide>
  {#snippet actions()}
    {#if session.user?.is_admin && store.printers.length}
      <Button kind="plain" size="sm" onclick={() => (adding = true)} aria-label={t('printers.add')}>
        <Icon name="plus" size={22} stroke={2.2} />
      </Button>
    {/if}
  {/snippet}

  {#if !store.loaded}
    <div class="loading"><span class="spin"></span></div>
  {:else if store.error && !store.printers.length}
    <EmptyState icon="wifi-off" title={errorText(store.error)}>
      <Button kind="secondary" onclick={loadPrinters}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !store.printers.length}
    <EmptyState
      icon="printer"
      title={t('printers.empty_title')}
      text={session.user?.is_admin ? t('printers.empty_text') : t('printers.empty_text_user')}
    >
      {#if session.user?.is_admin}
        <Button href="#/setup"><Icon name="sparkles" size={18} stroke={2} />{t('printers.start_onboarding')}</Button>
        <Button kind="plain" onclick={() => (adding = true)}>
          <Icon name="search" size={18} stroke={2} />{t('printers.add')}
        </Button>
      {/if}
    </EmptyState>
  {:else}
    <LearnCard />
    {#if orders.waiting || orders.ready}
      <a class="orders" href="#/queue">
        <Icon name="layers" size={18} stroke={2} />
        <span>
          {[
            orders.waiting
              ? orders.waiting === 1
                ? t('printers.orders_waiting_one')
                : t('printers.orders_waiting', { n: orders.waiting })
              : '',
            orders.ready ? t('printers.orders_ready', { n: orders.ready }) : '',
          ]
            .filter(Boolean)
            .join(' · ')}
        </span>
        <Icon name="chevron-right" size={16} stroke={2.2} />
      </a>
    {/if}
    {#if online.length}
      <div class="grid">
        {#each online as p (p.id)}
          <PrinterCard printer={p} onsettings={(x) => (editing = x)} />
        {/each}
      </div>
    {/if}
    {#if offline.length}
      <h3 class="off-title" class:first={!online.length}>{t('printers.offline_title', { n: offline.length })}</h3>
      <ul class="off">
        {#each offline as p (p.id)}
          <li>
            <a href={`#/printer/${p.id}`}>
              <span class="dot"></span>
              <span class="nm">{p.name}</span>
              <span class="md">{modelLabel(p.model)}</span>
            </a>
            {#if session.user?.is_admin}
              <button type="button" class="gear" aria-label={t('printers.settings')} onclick={() => (editing = p)}>
                <Icon name="gear" size={18} />
              </button>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
</Page>

{#if session.user?.is_admin}
  <AddPrinter bind:open={adding} />
  <PrinterSettings bind:printer={editing} />
{/if}

<style>
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(320px, 100%), 1fr));
    gap: 16px;
  }
  @media (max-width: 400px) {
    .grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }
  .off-title {
    font-size: 13px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-2);
    margin: 28px 4px 8px;
  }
  .off-title.first {
    margin-top: 0;
  }
  .off {
    list-style: none;
    margin: 0;
    padding: 0;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    overflow: hidden;
  }
  .off li {
    display: flex;
    align-items: center;
  }
  .off li + li {
    border-top: 1px solid var(--separator);
  }
  .off a {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 12px 16px;
    color: inherit;
    text-decoration: none;
  }
  .off .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--text-3);
    flex: none;
  }
  .off .nm {
    flex: 0 1 auto;
    min-width: 0;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .off .md {
    flex: 1 1 0;
    min-width: 0;
    color: var(--text-2);
    font-size: 14px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .gear {
    border: 0;
    background: none;
    color: var(--text-2);
    padding: 12px 16px;
    cursor: pointer;
  }
  .orders {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    margin: 0 0 12px;
    padding: 12px 14px;
    border-radius: 12px;
    background: var(--card);
    color: var(--text);
    text-decoration: none;
    font-weight: 600;
  }
  .orders span {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .loading {
    display: grid;
    place-items: center;
    padding: 64px;
  }
  .spin {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 3px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
