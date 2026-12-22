<script>
  // Advanced: the most common Orca values. Shows what the profile takes without changes;
  // `values` only holds the changed values (sent like that to /api/slices).
  import FieldList from './FieldList.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { get } from '../lib/api.js';

  let {
    printerId,
    basic = {},
    plateType = null,
    tool = 0,
    processProfile = null,
    filamentProfile = null,
    processName = null,
    filamentName = null,
    values = $bindable({}),
  } = $props();

  const GROUPS = ['quality', 'strength', 'speed', 'support', 'filament', 'other'];
  let fields = $state([]);
  let defaults = $state({});
  let filament = $state('');
  let error = $state(null);

  // default values depend on printer, quality or own profile, plate and filament
  $effect(() => {
    if (!printerId) return;
    const q = new URLSearchParams({
      printer_id: printerId,
      quality: basic.quality ?? 'standard',
      supports: basic.supports ?? 'off',
      adhesion: basic.adhesion ?? 'auto',
      strength: basic.strength ?? 'normal',
      tool: String(tool ?? 0),
    });
    if (basic.finish) q.set('finish', basic.finish);
    if (plateType) q.set('plate_type', plateType);
    if (processProfile) q.set('process_profile', String(processProfile));
    if (filamentProfile) q.set('filament_profile', String(filamentProfile));
    if (processName) q.set('process_name', processName);
    if (filamentName) q.set('filament_name', filamentName);
    let gone = false;
    error = null;
    get(`/advanced?${q}`)
      .then((r) => {
        if (gone) return;
        fields = r.fields;
        defaults = r.defaults;
        filament = r.filament;
      })
      .catch((e) => !gone && (error = e));
    return () => (gone = true);
  });

  const changed = $derived(Object.keys(values).length);
</script>

{#if error}
  <p class="err">{t('adv.unavailable')}</p>
{:else}
  <FieldList
    groups={GROUPS}
    {fields}
    {defaults}
    bind:values
    footer={(g) => (g === 'filament' && filament ? t('adv.filament_from', { name: filament }) : '')}
  />
  {#if changed}
    <button class="reset-all" type="button" onclick={() => (values = {})}>{t('adv.reset_all', { n: changed })}</button>
  {/if}
{/if}

<style>
  .err {
    color: var(--text-2);
    font-size: 14px;
    padding: 0 16px;
  }
  .reset-all {
    align-self: center;
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 15px;
    padding: 8px;
  }
</style>
