<script>
  // "Print again": the same G-code once more, optionally with its colours in other slots. Bambu and the U1 take
  // another assignment at the start; another material, a deleted result or other printers need slicing again
  // (then on to the print setup with the old settings). Backend: printing.py (repeat).
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { get, post } from '../lib/api.js';
  import { toast } from '../lib/ui.svelte.js';
  import { printerById, upsertJob, onColor } from '../lib/printers.svelte.js';

  let { open = $bindable(false), jobId = null } = $props();

  let info = $state(null);
  let slots = $state({}); // filament index → slot
  let busy = $state(false);
  let askPlate = $state(false);
  let serverReason = $state(null);

  const printer = $derived(info ? printerById(info.printer_id) : null);
  const tools = $derived((printer?.state?.tools ?? []).filter((x) => !x.empty));
  const busyPrinter = $derived(['printing', 'paused', 'preparing'].includes(printer?.state?.status));
  const changed = $derived(info ? info.filaments.filter((f) => slots[f.index] !== f.slot) : []);

  // why it needs new G-code (null = send the old one)
  const reason = $derived.by(() => {
    if (!info) return null;
    if (!info.slice_ready) return 'slice_gone';
    if (changed.length && !info.can_remap) return 'no_remap';
    for (const f of changed) {
      const tool = tools.find((x) => x.index === slots[f.index]);
      if (tool?.type && f.type && tool.type.toUpperCase() !== f.type.toUpperCase()) return 'material';
    }
    return serverReason;
  });

  $effect(() => {
    if (!open || !jobId) {
      info = null;
      askPlate = false;
      serverReason = null;
      return;
    }
    get(`/jobs/${jobId}/repeat`)
      .then((r) => {
        info = r;
        slots = Object.fromEntries(r.filaments.map((f) => [f.index, f.slot]));
      })
      .catch((e) => {
        toast(errorText(e), { kind: 'error' });
        open = false;
      });
  });

  function toolLabel(tl) {
    return tl.label === 'ext' ? 'E' : tl.label;
  }

  // to the print setup with the old settings and the new slots
  const sliceHref = $derived(
    info?.file_id
      ? `#/print/${info.file_id}?from=${info.slice_id}${changed.length ? `&slots=${changed.map((f) => `${f.index}:${slots[f.index]}`).join(',')}` : ''}`
      : null,
  );

  async function print(plateConfirmed = false) {
    busy = true;
    try {
      const body = {
        slots: Object.fromEntries(changed.map((f) => [f.index, slots[f.index]])),
        action: busyPrinter ? 'queue' : 'print',
        plate_confirmed: plateConfirmed,
      };
      upsertJob(await post(`/jobs/${jobId}/repeat`, body));
      toast(busyPrinter ? t('repeat.queued') : t('repeat.started'));
      open = false;
    } catch (e) {
      if (e.code === 'plate_not_clear') askPlate = true;
      else if (e.code === 'needs_slice') serverReason = e.data?.reason || 'material';
      else toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }
</script>

<Sheet bind:open title={t('repeat.title')}>
  {#if !info}
    <p class="sheet-text">{t('common.loading')}</p>
  {:else if askPlate}
    <p class="sheet-text">{t('print.plate_text', { name: printer?.name ?? '', job: info.name })}</p>
  {:else}
    <div class="head">
      <img
        src={`/api/history/${info.job_id}/thumb.png`}
        alt=""
        onerror={(e) => (e.currentTarget.style.display = 'none')}
      />
      <div>
        <p class="name"><Name name={info.name} /></p>
        <p class="sub">{printer?.name ?? ''}</p>
      </div>
    </div>
    {#each info.filaments as f (f.index)}
      <div class="fil">
        <span class="color" style:background={f.color || 'var(--fill)'}></span>
        <span class="ftext">{f.type || '?'}</span>
        <Icon name="arrow_right" size={16} stroke={2} />
        <div class="slots">
          {#each tools as tl (tl.index)}
            <button
              type="button"
              class="slot"
              class:on={slots[f.index] === tl.index}
              style:background={tl.color || 'var(--fill)'}
              style:color={onColor(tl.color)}
              title={`${toolLabel(tl)} · ${tl.type || '?'}`}
              onclick={() => {
                slots[f.index] = tl.index;
                serverReason = null;
              }}
            >
              {toolLabel(tl)}
            </button>
          {/each}
        </div>
      </div>
    {/each}
    <p class="sheet-text" class:warn={!!reason}>
      {reason ? t(`repeat.reason_${reason}`) : changed.length ? t('repeat.direct_remap') : t('repeat.direct')}
    </p>
  {/if}
  {#snippet actions()}
    {#if info && askPlate}
      <Button size="lg" full {busy} onclick={() => print(true)}>{t('print.plate_yes')}</Button>
    {:else if info && reason}
      {#if sliceHref}<Button size="lg" full href={sliceHref} onclick={() => (open = false)}>{t('repeat.slice')}</Button>
      {:else}<p class="sheet-text warn">{t('repeat.file_gone')}</p>{/if}
    {:else if info}
      <Button size="lg" full {busy} disabled={printer?.state?.status === 'offline'} onclick={() => print()}>
        {busyPrinter ? t('repeat.queue') : t('repeat.print')}
      </Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .sheet-text {
    font-size: 15px;
    color: var(--text-2);
    padding: 6px 4px;
  }
  .warn {
    color: var(--danger);
  }
  .head {
    display: flex;
    gap: 12px;
    align-items: center;
    margin-bottom: 12px;
  }
  .head img {
    width: 64px;
    height: 64px;
    object-fit: contain;
    border-radius: 10px;
    background: var(--fill);
  }
  .name {
    font-weight: 600;
    font-size: 17px;
  }
  .sub {
    color: var(--text-2);
    font-size: 14px;
  }
  .fil {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 4px;
    border-top: 1px solid var(--separator);
    color: var(--text-2);
  }
  .color {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    border: 1px solid var(--separator);
    flex: none;
  }
  .ftext {
    min-width: 44px;
    color: var(--text);
    font-weight: 600;
    font-size: 14px;
  }
  .slots {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .slot {
    width: 34px;
    height: 34px;
    border-radius: 50%;
    border: 1px solid var(--separator);
    font: inherit;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    padding: 0;
  }
  .slot.on {
    outline: 2.5px solid var(--accent);
    outline-offset: 2px;
  }
</style>
