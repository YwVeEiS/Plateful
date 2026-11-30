<script>
  // Startseite: je Drucker eine Karte mit Live-Zustand und Warteschlange.
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Button from '../components/Button.svelte';
  import Icon from '../components/Icon.svelte';
  import PrinterCard from '../components/PrinterCard.svelte';
  import AddPrinter from '../components/AddPrinter.svelte';
  import PrinterSettings from '../components/PrinterSettings.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { store, startPrinters, loadPrinters } from '../lib/printers.svelte.js';

  startPrinters();

  let adding = $state(false);
  let editing = $state(null);

  const greeting = $derived.by(() => {
    const h = new Date().getHours();
    const key = h < 11 ? 'greeting_morning' : h < 18 ? 'greeting_day' : 'greeting_evening';
    return t(`printers.${key}`, { name: session.user?.display_name ?? '' });
  });
</script>

<Page title={t('printers.title')} subtitle={greeting} wide>
  {#snippet actions()}
    {#if session.user?.is_admin && store.printers.length}
      <Button kind="plain" size="sm" onclick={() => (adding = true)} aria-label={t('printers.add')}><Icon name="plus" size={22} stroke={2.2} /></Button>
    {/if}
  {/snippet}

  {#if !store.loaded}
    <div class="loading"><span class="spin"></span></div>
  {:else if store.error && !store.printers.length}
    <EmptyState icon="wifi-off" title={errorText(store.error)}>
      <Button kind="secondary" onclick={loadPrinters}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !store.printers.length}
    <EmptyState icon="printer" title={t('printers.empty_title')} text={session.user?.is_admin ? t('printers.empty_text') : t('printers.empty_text_user')}>
      {#if session.user?.is_admin}
        <Button onclick={() => (adding = true)}><Icon name="search" size={18} stroke={2} />{t('printers.add')}</Button>
      {/if}
    </EmptyState>
  {:else}
    <div class="grid">
      {#each store.printers as p (p.id)}
        <PrinterCard printer={p} onsettings={(x) => (editing = x)} />
      {/each}
    </div>
  {/if}
</Page>

{#if session.user?.is_admin}
  <AddPrinter bind:open={adding} />
  <PrinterSettings bind:printer={editing} />
{/if}

<style>
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 16px;
  }
  @media (max-width: 400px) {
    .grid {
      grid-template-columns: 1fr;
    }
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
