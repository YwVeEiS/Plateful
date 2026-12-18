<script>
  // Step 3: how Plateful sees the printer: live state, camera (if any), filament per slot.
  // A loaded slot the printer does not know opens "set filament" (SlotFilament) right away, once.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Button from '../Button.svelte';
  import Camera from '../Camera.svelte';
  import SlotFilament from '../SlotFilament.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { onColor } from '../../lib/printers.svelte.js';
  import { unknownSlots } from '../../lib/onboarding.js';

  let { printer, onnext, onback } = $props();

  let slotFor = $state(null);
  let asked = false;

  const status = $derived(printer.state?.status ?? 'offline');
  const tools = $derived((printer.state?.tools ?? []).filter((x) => x.index !== 254 || !x.empty));
  const cam = $derived(printer.cameras?.[0]?.id);

  $effect(() => {
    const unknown = unknownSlots(tools);
    if (!asked && unknown.length && !slotFor) {
      asked = true;
      slotFor = unknown[0];
    }
  });

  const slotName = (tl) => (tl.label === 'ext' ? t('printers.external') : tl.label);
  function slotText(tl) {
    if (tl.empty || tl.loaded === false) return t('onboarding.slot_empty');
    if (!tl.type) return t('onboarding.slot_unknown');
    return [tl.type, tl.sub_type && tl.sub_type !== tl.type ? tl.sub_type : ''].filter(Boolean).join(' · ');
  }
</script>

<h2 class="ob-title">{t('onboarding.check_title')}</h2>
<p class="ob-text">{t('onboarding.check_text')}</p>

{#if cam}
  <div class="cam"><Camera printerId={printer.id} {cam} every={5} /></div>
{/if}

<List header={printer.name}>
  <Row title={t('onboarding.status')} value={t(`printers.status.${status}`)} />
</List>
{#if status === 'offline'}<p class="ob-note">{t('onboarding.offline_hint')}</p>{/if}

<List header={t('onboarding.slots')} footer={!tools.length && status !== 'offline' ? t('onboarding.no_slots') : ''}>
  {#if !tools.length}
    <Row title={status === 'offline' ? t('onboarding.waiting_state') : '–'} />
  {/if}
  {#each tools as tl (tl.index)}
    <Row title={slotName(tl)} subtitle={slotText(tl)} onclick={() => (slotFor = tl)} chevron>
      {#snippet trailing()}
        <span
          class="swatch"
          class:empty={tl.empty}
          style:background={tl.empty ? 'transparent' : tl.color || 'var(--fill)'}
          style:color={onColor(tl.color)}
        >
          {tl.label === 'ext' ? 'E' : tl.label}
        </span>
      {/snippet}
    </Row>
  {/each}
</List>

<div class="ob-actions">
  <Button size="lg" full onclick={onnext}>{t('common.next')}</Button>
  <Button kind="plain" full onclick={onback}>{t('common.back')}</Button>
</div>

<SlotFilament printerId={printer.id} bind:tool={slotFor} />

<style>
  .cam {
    border-radius: var(--r-lg);
    overflow: hidden;
    margin-bottom: 16px;
    background: var(--fill);
    aspect-ratio: 16 / 9;
  }
  .swatch {
    display: inline-grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    font-size: 12px;
    font-weight: 700;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
  .swatch.empty {
    border: 2px dashed var(--text-3);
    box-shadow: none;
  }
</style>
