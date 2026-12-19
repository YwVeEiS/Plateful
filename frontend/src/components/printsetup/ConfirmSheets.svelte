<script>
  // Print setup: questions before sending — is the plate clear, print although a spool runs short.
  import Button from '../Button.svelte';
  import Icon from '../Icon.svelte';
  import Sheet from '../Sheet.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { shortText } from '../../lib/printsetup.svelte.js';
  import { act, send } from '../../lib/printsetup-send.js';

  let { draft: d } = $props();
</script>

<Sheet open={!!d.plateAsk} title={t('print.plate_title')} onclose={() => (d.plateAsk = null)}>
  <p class="sheet-text">{t('print.plate_text', { name: d.printer?.name ?? '', job: d.finishedJob || '…' })}</p>
  {#snippet actions()}
    <Button size="lg" full busy={!!d.sending} onclick={() => act(d, d.plateAsk, true)}>{t('print.plate_yes')}</Button>
  {/snippet}
</Sheet>

<Sheet open={!!d.shortAsk} title={t('print.short_title')} onclose={() => (d.shortAsk = null)}>
  {#each d.short as f (f.spool_id)}
    <p class="sheet-text short-line"><Icon name="warning" size={18} stroke={2} />{shortText(f)}</p>
  {/each}
  <p class="sheet-text">{t('print.short_text')}</p>
  {#snippet actions()}
    <Button
      size="lg"
      full
      busy={!!d.sending}
      onclick={() => d.shortAsk && send(d, d.shortAsk.action, d.shortAsk.plateConfirmed, true)}
    >
      {t(d.shortAsk?.action === 'queue' ? 'print.short_queue' : 'print.short_go')}
    </Button>
  {/snippet}
</Sheet>

<style>
  .sheet-text.short-line {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    color: var(--warning, #ff9500);
    font-weight: 600;
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
  }
</style>
