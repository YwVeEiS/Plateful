<script>
  // Print setup: choose the printer, or "Next free printer" (queue across printers).
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Sheet from '../Sheet.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { store, modelLabel } from '../../lib/printers.svelte.js';

  let { draft: d } = $props();
</script>

<Sheet open={d.printerPick} title={t('print.printer')} onclose={() => (d.printerPick = false)}>
  {#if store.printers.length > 1}
    <List>
      <Row
        onclick={() => {
          d.pool = true;
          d.printerPick = false;
        }}
      >
        <span class="prow">
          <span class="pname">{t('pool.next_free')}</span>
          <span class="psub">{t('pool.next_free_sub')}</span>
        </span>
        {#snippet trailing()}
          {#if d.pool}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    </List>
  {/if}
  <List>
    {#each store.printers as p (p.id)}
      <Row
        onclick={() => {
          d.choosePrinter(p.id);
          d.pool = false;
          d.printerPick = false;
        }}
      >
        <span class="prow">
          <span class="pname">{p.name}</span>
          <span class="psub">{modelLabel(p.model)} · {t(`printers.status.${p.state?.status ?? 'offline'}`)}</span>
        </span>
        {#snippet trailing()}
          {#if p.id === d.printerId && !d.pool}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    {/each}
  </List>
</Sheet>

<style>
  .prow {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .pname {
    font-size: 17px;
  }
  .psub {
    font-size: 13px;
    color: var(--text-2);
  }
</style>
