<script>
  // Print setup: start options the printer offers (capabilities): bed levelling, flow dynamics (X1), timelapse.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Switch from '../Switch.svelte';
  import { t } from '../../lib/i18n.svelte.js';

  let { draft: d } = $props();
</script>

<List header={t('print.options')}>
  {#if d.caps.bed_level_option}
    <Row title={t('print.bed_level')}>
      {#snippet trailing()}<Switch bind:checked={d.options.bed_level} label={t('print.bed_level')} />{/snippet}
    </Row>
  {/if}
  {#if d.autoFlow}
    <Row title={t('print.flow_cali')} subtitle={t(d.usesPa ? 'print.flow_cali_pa' : 'print.flow_cali_sub')}>
      {#snippet trailing()}<Switch bind:checked={d.options.flow_cali} label={t('print.flow_cali')} />{/snippet}
    </Row>
  {/if}
  {#if d.caps.timelapse_option}
    <Row title={t('print.timelapse')}>
      {#snippet trailing()}<Switch bind:checked={d.options.timelapse} label={t('print.timelapse')} />{/snippet}
    </Row>
  {/if}
</List>
