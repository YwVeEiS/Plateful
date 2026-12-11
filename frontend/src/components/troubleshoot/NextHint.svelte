<script>
  // Print page: the suggestion from "Something went wrong" for the next print of this model (files.prefs.next).
  // Hands it to the page once it is ready (onapply), shows what it changes and can undo it (onundo).
  import Icon from '../Icon.svelte';
  import { t, i18n, errorText } from '../../lib/i18n.svelte.js';
  import { get, del } from '../../lib/api.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { changeText } from '../../lib/troubleshoot.js';

  let { fileId, ready = false, onapply, onundo } = $props();

  let next = $state(null);
  let loaded = null;
  $effect(() => {
    if (!ready || !fileId || loaded === fileId) return;
    loaded = fileId;
    get(`/files/${fileId}/prefs`)
      .then((r) => {
        if (r.next && loaded === fileId) {
          next = r.next;
          onapply?.(r.next);
        }
      })
      .catch(() => null);
  });

  const fmt = (v) => new Intl.NumberFormat(i18n.lang === 'de' ? 'de-DE' : 'en-GB', { maximumFractionDigits: 3 }).format(v);
  const lines = $derived((next?.items || []).map((it) => changeText(t, it, fmt)));

  async function undo() {
    try {
      await del(`/files/${fileId}/prefs/next`);
      onundo?.(next);
      next = null;
      toast(t('trouble.hint_undone'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
</script>

{#if next}
  <div class="next" role="status">
    <Icon name="bulb" size={16} stroke={2} />
    <div>
      <strong>{t('trouble.hint_title')}</strong>
      {#each lines as l, i (i)}<small>{l}</small>{/each}
      <button type="button" class="link" onclick={undo}>{t('trouble.hint_undo')}</button>
    </div>
  </div>
{/if}

<style>
  .next {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    padding: 10px 12px;
    border-radius: var(--r);
    background: var(--accent-soft);
    color: var(--text);
    font-size: 14px;
  }
  .next :global(svg) {
    flex: none;
    margin-top: 2px;
    color: var(--accent);
  }
  .next > div {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    min-width: 0;
  }
  small {
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .link {
    margin-top: 2px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
  }
</style>
