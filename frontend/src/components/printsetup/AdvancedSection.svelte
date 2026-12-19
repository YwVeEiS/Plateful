<script>
  // Print setup: expert settings (single Orca values) for this print.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Switch from '../Switch.svelte';
  import AdvancedSettings from '../AdvancedSettings.svelte';
  import { t } from '../../lib/i18n.svelte.js';

  let { draft: d } = $props();

  const n = $derived(Object.keys(d.advanced).length);
</script>

<List footer={d.advancedOn ? t('adv.hint') : ''}>
  <Row title={t('adv.title')} subtitle={d.advancedOn && n ? t('adv.changed', { n }) : ''}>
    {#snippet trailing()}<Switch
        bind:checked={d.advancedOn}
        onchange={d.toggleAdvanced}
        label={t('adv.title')}
      />{/snippet}
  </Row>
</List>
{#if d.advancedOn}
  <AdvancedSettings
    printerId={d.printerId}
    basic={d.basic}
    plateType={d.plateType}
    tool={d.mapping[0] ?? 0}
    processProfile={d.processProfileId}
    filamentProfile={d.filProfileIds[0]}
    processName={d.processName}
    filamentName={d.filNames[0]}
    bind:values={d.advanced}
  />
{/if}
