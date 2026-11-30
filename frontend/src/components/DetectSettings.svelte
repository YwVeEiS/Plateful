<script>
  // Fehlererkennung je Drucker (backend/app/detect.py): an/aus, nur melden oder pausieren, Empfindlichkeit, Status.
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Switch from './Switch.svelte';
  import Segmented from './Segmented.svelte';
  import { get, put } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';

  let { printerId } = $props();
  let d = $state(null);
  let busy = $state(false);

  async function load() {
    try {
      d = await get(`/printers/${printerId}/detect`);
    } catch {
      /* egal, nächster Versuch */
    }
  }

  $effect(() => {
    load();
    const iv = setInterval(load, 20000);
    return () => clearInterval(iv);
  });

  async function save(patch) {
    busy = true;
    try {
      d = await put(`/printers/${printerId}/detect`, { on: d.on, action: d.action, sensitivity: d.sensitivity, ...patch });
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  const status = $derived.by(() => {
    if (!d) return '';
    if (!d.configured) return t('detect.not_configured');
    if (!d.on) return t('detect.off_hint');
    if (!d.active) return t('detect.waiting');
    if (d.error) return t(`detect.err_${d.error}`);
    return t(`detect.level_${d.level}`);
  });
</script>

{#if d}
  <List header={t('detect.title')} footer={status}>
    <Row icon="shield" tint="#5856d6" title={t('detect.watch')}>
      {#snippet trailing()}
        <Switch checked={d.on} disabled={busy || !d.configured} onchange={(v) => save({ on: v })} label={t('detect.watch')} />
      {/snippet}
    </Row>
    {#if d.on}
      <div class="pad">
        <span class="lbl">{t('detect.action')}</span>
        <Segmented value={d.action} label={t('detect.action')} onchange={(v) => save({ action: v })}
          options={[{ value: 'notify', label: t('detect.notify') }, { value: 'pause', label: t('detect.pause') }]} />
        <span class="lbl">{t('detect.sensitivity')}</span>
        <Segmented value={d.sensitivity} label={t('detect.sensitivity')} onchange={(v) => save({ sensitivity: v })}
          options={[{ value: 'low', label: t('detect.low') }, { value: 'normal', label: t('detect.normal') }, { value: 'high', label: t('detect.high') }]} />
      </div>
    {/if}
  </List>
{/if}

<style>
  .pad {
    padding: 10px 16px 14px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .lbl {
    font-size: 13px;
    color: var(--text-2);
    margin-top: 4px;
  }
</style>
