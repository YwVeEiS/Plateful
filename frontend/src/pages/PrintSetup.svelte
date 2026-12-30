<script>
  // Print flow for a file: preview, printer, colors, settings. "Print" slices and starts in one step
  // (the server starts the job after slicing, printing.run_then); "Preview" slices first and shows the layers.
  // State and rules: lib/printsetup.svelte.js (draft), lib/printsetup.js (pure), lib/printsetup-send.js (slice,
  // send); the sections are in components/printsetup/.
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import MixPanel from '../components/MixPanel.svelte';
  import WishNote from '../components/WishNote.svelte';
  import SlotFilament from '../components/SlotFilament.svelte';
  import PoolTarget from '../components/PoolTarget.svelte';
  import PreCheck from '../components/PreCheck.svelte';
  import ModelSection from '../components/printsetup/ModelSection.svelte';
  import SliceResult from '../components/printsetup/SliceResult.svelte';
  import PlateSection from '../components/printsetup/PlateSection.svelte';
  import FilamentSection from '../components/printsetup/FilamentSection.svelte';
  import SwapSection from '../components/printsetup/SwapSection.svelte';
  import SettingsSection from '../components/printsetup/SettingsSection.svelte';
  import MoreSettings from '../components/printsetup/MoreSettings.svelte';
  import OptionsSection from '../components/printsetup/OptionsSection.svelte';
  import AdvancedSection from '../components/printsetup/AdvancedSection.svelte';
  import ActionBar from '../components/printsetup/ActionBar.svelte';
  import PrinterSheet from '../components/printsetup/PrinterSheet.svelte';
  import FilamentSheet from '../components/printsetup/FilamentSheet.svelte';
  import ConfirmSheets from '../components/printsetup/ConfirmSheets.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { store } from '../lib/printers.svelte.js';
  import { PrintDraft } from '../lib/printsetup.svelte.js';

  let { fileId } = $props();

  // svelte-ignore state_referenced_locally (the page is keyed by fileId in Print.svelte)
  const d = new PrintDraft(fileId);
</script>

<Page
  title={d.file?.name?.replace(/\.(stl|3mf|obj)$/i, '') ?? t('print.title')}
  backTo="/print"
  backLabel={t('print.title')}
  wide
  fit
>
  {#if d.loadError}
    <EmptyState icon="cube" title={errorText(d.loadError)} />
  {:else if !d.file}
    <div class="loading"><span class="spin"></span></div>
  {:else}
    {#if d.wishId}<WishNote id={d.wishId} />{/if}
    <div class="layout">
      <div class="left" class:editing={d.editing || d.painting}>
        <ModelSection draft={d} />
        {#if d.sentKey && !d.stale && d.result && !d.slicing}
          <SliceResult draft={d} />
        {/if}
      </div>

      <div class="right">
        <div class="cols">
          {#if d.plates.length > 1}
            <PlateSection draft={d} />
          {/if}
          <FilamentSection draft={d} />
          {#if !d.pool && d.printer}<SwapSection draft={d} />{/if}
          {#if d.pool && d.printer}
            <PoolTarget
              bind:this={d.poolTarget}
              printers={store.printers}
              filaments={d.filaments}
              shown={d.shownIdx}
              mapping={d.mapping}
              tools={d.tools}
            />
          {/if}
          {#if d.printer}
            <SettingsSection draft={d} />
            {#if d.moreOpen}
              {#if !d.usesCreator}<MoreSettings draft={d} />{/if}
              <MixPanel
                bind:mixes={d.mixes}
                bind:base={d.baseFil}
                count={d.filaments.length}
                colorOf={d.mixColor}
                onneed={d.growFor}
              />
              {#if d.hasOptions}<OptionsSection draft={d} />{/if}
              {#if !d.usesCreator}<AdvancedSection draft={d} />{/if}
            {/if}
          {/if}
          <PreCheck items={d.checks} onfix={d.fixCheck} bind:count={d.checksShown} />
        </div>
      </div>
    </div>

    <ActionBar draft={d} />
  {/if}
</Page>

<PrinterSheet draft={d} />
<FilamentSheet draft={d} />
{#if d.printerId}<SlotFilament printerId={d.printerId} bind:tool={d.slotFor} />{/if}
<ConfirmSheets draft={d} />

<style>
  .layout {
    display: grid;
    /* minmax(0, …): otherwise wide content (plate strip) stretches the column and the whole page on phones */
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }
  @media (min-width: 900px) {
    .layout {
      grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr);
      align-items: start;
    }
  }
  /* wide windows: model large, settings on the right with a fixed width */
  @media (min-width: 1300px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(380px, 460px);
      gap: 32px;
    }
    .left :global(.view) {
      max-height: 72dvh;
    }
  }
  /* ultrawide: settings in two or three columns side by side instead of one long list
     (the print buttons follow in ActionBar) */
  @media (min-width: 1900px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(780px, 940px);
    }
    .cols {
      columns: 2;
      column-gap: 24px;
    }
    .cols > :global(*) {
      break-inside: avoid;
    }
    .left :global(.view) {
      max-height: 80dvh;
    }
  }
  @media (min-width: 2800px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(1180px, 1420px);
    }
    .cols {
      columns: 3;
    }
  }
  @media (min-width: 900px) {
    .left {
      position: sticky;
      top: 64px;
    }
    /* while editing the panel is taller than the screen */
    .left.editing {
      position: static;
    }
  }
  /* two columns in a window that is tall enough: the page does not scroll (Page fit), the plate stays
     on the left and fills the height, only the settings on the right scroll inside themselves */
  @media (min-width: 900px) and (min-height: 520px) {
    .layout {
      flex: 1 1 0;
      min-height: 0;
      grid-template-rows: minmax(0, 1fr);
      align-items: stretch;
    }
    .left,
    .left.editing {
      position: static;
      display: flex;
      flex-direction: column;
      min-height: 0;
      /* only when the edit panel or the summary need more than the window */
      overflow-y: auto;
      overscroll-behavior: contain;
    }
    .left > :global(*) {
      flex: none;
    }
    .left > :global(.modelwrap:not(.hidden)),
    .left > :global(.wrap) {
      flex: 1 1 0;
      min-height: 260px;
      display: flex;
      flex-direction: column;
    }
    .left :global(.view) {
      flex: 1 1 0;
      min-height: 0;
      aspect-ratio: auto;
      max-height: none;
    }
    .right {
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      /* room for focus rings and shadows of the lists */
      margin: 0 -4px;
      padding: 0 4px 8px;
    }
  }
  :global(.tick) {
    color: var(--accent);
  }
  .loading {
    display: grid;
    place-items: center;
    padding: 64px;
  }
  .spin {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 3px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
