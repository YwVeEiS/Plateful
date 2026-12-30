<script>
  // Print setup: question before sending — is the plate clear.
  import Button from '../Button.svelte';
  import Sheet from '../Sheet.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { act } from '../../lib/printsetup-send.js';

  let { draft: d } = $props();
</script>

<Sheet open={!!d.plateAsk} title={t('print.plate_title')} onclose={() => (d.plateAsk = null)}>
  <p class="sheet-text">{t('print.plate_text', { name: d.printer?.name ?? '', job: d.finishedJob || '…' })}</p>
  {#snippet actions()}
    <Button size="lg" full busy={!!d.sending} onclick={() => act(d, d.plateAsk, true)}>{t('print.plate_yes')}</Button>
  {/snippet}
</Sheet>

<style>
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
  }
</style>
