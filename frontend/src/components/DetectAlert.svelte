<script>
  // Banner on the printer page after a hit of the failure detection (backend/app/detect.py): camera frame with the
  // boxes the ML API saw, "false alarm – resume" (raises the threshold for this print) and "cancel".
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import DetectFrame from './DetectFrame.svelte';
  import { get, post } from '../lib/api.js';
  import { t, errorText, formatDate, i18n } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { every } from '../lib/every.js';
  import { live, onLive } from '../lib/live.svelte.js';

  let { printerId, status = '' } = $props();
  let hit = $state(null);
  let busy = $state('');
  let sure = $state(false); // second tap on "cancel"

  async function load() {
    try {
      const d = await get(`/printers/${printerId}/detect`);
      if (d.hit?.id !== hit?.id) sure = false;
      hit = d.hit ?? null;
    } catch {
      /* next try */
    }
  }

  // a hit comes and goes with a "detection" live event (and the print's status); polling only without the live channel
  $effect(() => {
    status;
    load();
  });
  $effect(() =>
    onLive((msg) => {
      if ((msg.type === 'detection' && msg.printer_id === printerId) || msg.type === 'hello') load();
    }),
  );
  $effect(() => {
    if (!live.connected) return every(load, 10000, { immediate: false });
  });

  const paused = $derived(status === 'paused');

  async function answer(body, key, thanks) {
    busy = key;
    try {
      await post(`/detections/${hit.id}/feedback`, body);
      hit = null;
      toast(thanks);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
      sure = false;
    }
  }

  function falseAlarm() {
    answer({ feedback: 'false', ...(paused ? { then: 'resume' } : {}) }, 'false', t('detect.thanks_false'));
  }
  function cancel() {
    if (!sure) {
      sure = true;
      return;
    }
    answer({ feedback: 'real', then: 'cancel' }, 'cancel', t('detect.thanks'));
  }
</script>

{#if hit}
  <section class="alert" role="alert">
    {#if hit.image_url}
      <DetectFrame src={hit.image_url} boxes={hit.boxes} alt={t('detect.picture')} />
    {/if}
    <div class="txt">
      <strong>
        <Icon name="shield" size={16} stroke={2.2} />
        {hit.action === 'pause' || paused ? t('detect.alert_paused') : t('detect.alert_warn')}
      </strong>
      <span>
        {t('detect.alert_hint', {
          time: formatDate(hit.created_at, { time: true }),
          score: hit.score.toLocaleString(i18n.lang, { maximumFractionDigits: 2 }),
        })}
      </span>
    </div>
    <div class="btns">
      <Button kind="secondary" size="sm" busy={busy === 'false'} disabled={!!busy} onclick={falseAlarm}>
        {paused ? t('detect.false_resume') : t('detect.false_alarm')}
      </Button>
      {#if !paused && status === 'printing'}
        <Button
          kind="secondary"
          size="sm"
          busy={busy === 'pause'}
          disabled={!!busy}
          onclick={() => answer({ then: 'pause' }, 'pause', t('detect.thanks'))}
        >
          {t('detect.pause_now')}
        </Button>
      {/if}
      {#if paused || status === 'printing'}
        <Button kind="danger" size="sm" busy={busy === 'cancel'} disabled={!!busy} onclick={cancel}>
          {sure ? t('detect.cancel_confirm') : t('detect.cancel')}
        </Button>
      {:else}
        <Button
          kind="secondary"
          size="sm"
          busy={busy === 'real'}
          disabled={!!busy}
          onclick={() => answer({ feedback: 'real' }, 'real', t('detect.thanks'))}
        >
          {t('detect.real')}
        </Button>
      {/if}
    </div>
  </section>
{/if}

<style>
  .alert {
    background: var(--surface);
    border: 2px solid var(--danger);
    border-radius: var(--r);
    overflow: hidden;
    margin-bottom: 16px;
    min-width: 0;
  }
  .txt {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 12px 14px 4px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .txt strong {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--danger);
  }
  .txt span {
    font-size: 13px;
    color: var(--text-2);
  }
  .btns {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 10px 14px 14px;
  }
</style>
