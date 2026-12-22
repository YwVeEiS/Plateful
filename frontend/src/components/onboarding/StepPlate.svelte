<script>
  // Step 4: which build plate is in the printer, with pictures. Saved in the printer's settings (PATCH plate).
  import Button from '../Button.svelte';
  import { patch } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { upsertPrinter } from '../../lib/printers.svelte.js';
  import { defaultPlate } from '../../lib/onboarding.js';

  let { printer, model, onnext, onback } = $props();

  // svelte-ignore state_referenced_locally
  let plate = $state(defaultPlate(printer, model));
  let busy = $state(false);
  let error = $state('');

  async function save() {
    error = '';
    if (plate && plate !== printer.settings?.plate) {
      busy = true;
      try {
        upsertPrinter(await patch(`/printers/${printer.id}`, { plate }));
      } catch (e) {
        error = errorText(e);
        return;
      } finally {
        busy = false;
      }
    }
    onnext();
  }
</script>

<h2 class="ob-title">{t('onboarding.plate_title')}</h2>
<p class="ob-text">{t('onboarding.plate_text')}</p>

<div class="plates" role="radiogroup" aria-label={t('onboarding.plate_title')}>
  {#each model?.plates ?? [] as pl (pl)}
    <button
      type="button"
      class="plate"
      class:on={plate === pl}
      role="radio"
      aria-checked={plate === pl}
      onclick={() => (plate = pl)}
    >
      <img src={`onboarding/plate-${pl}.svg`} alt="" width="160" height="110" />
      <span class="name">{t(`print.plates.${pl}`)}</span>
      <span class="hint">{t(`onboarding.plate_hint.${pl}`)}</span>
    </button>
  {/each}
</div>

{#if error}<p class="ob-error" role="alert">{error}</p>{/if}
<div class="ob-actions">
  <Button size="lg" full {busy} disabled={!plate} onclick={save}>{t('common.next')}</Button>
  <Button kind="plain" full onclick={onback}>{t('common.back')}</Button>
</div>

<style>
  .plates {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }
  .plate {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 4px;
    min-width: 0;
    padding: 10px;
    border: 0;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: inset 0 0 0 1px var(--separator);
    color: inherit;
    text-align: left;
    cursor: pointer;
    font: inherit;
  }
  .plate.on {
    box-shadow: inset 0 0 0 2.5px var(--accent);
  }
  .plate img {
    width: 100%;
    height: auto;
    margin-bottom: 4px;
  }
  .name {
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .hint {
    font-size: 13px;
    color: var(--text-2);
  }
</style>
