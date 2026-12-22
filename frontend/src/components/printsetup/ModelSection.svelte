<script>
  // Print setup, left column: model or layers, edit and paint (lib/printsetup.svelte.js). The elements stay
  // direct children of the page's .left column, whose layout sizes them.
  import Icon from '../Icon.svelte';
  import Segmented from '../Segmented.svelte';
  import ModelView from '../ModelView.svelte';
  import LayerView from '../LayerView.svelte';
  import EditPanel from '../EditPanel.svelte';
  import PaintPanel from '../PaintPanel.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { doCut, adaptivePreview } from '../../lib/printsetup-send.js';

  let { draft: d } = $props();

  const layers = $derived(d.view === 'layers' && d.result && d.sliceId && !d.editing && !d.painting);
  const viewOpts = $derived([
    { value: 'model', label: t('layers.model') },
    { value: 'layers', label: t('layers.title') },
  ]);
</script>

<div class="viewbar">
  {#if d.painting}
    <span class="editing">{t('paint.title')}</span>
    <button type="button" class="done" onclick={d.stopPainting}>{t('edit.done')}</button>
  {:else if d.editing}
    <span class="editing">{t('edit.title')}</span>
    <button type="button" class="done" onclick={() => (d.editing = false)} disabled={d.editOutside}>
      {t('edit.done')}
    </button>
  {:else}
    {#if d.result && d.sliceId}
      <div class="viewswitch">
        <Segmented options={viewOpts} bind:value={d.view} label={t('layers.view')} />
      </div>
    {/if}
    {#if d.canPaint && d.view === 'model' && !d.morePlates.length}
      <button type="button" class="editbtn" class:mod={!!d.paint} onclick={d.startPainting}>
        <Icon name="paintbrush" size={16} stroke={2} />{d.paint ? t('paint.painted') : t('paint.start')}
      </button>
    {/if}
    {#if d.canEdit && d.view === 'model' && !d.morePlates.length}
      <button type="button" class="editbtn" class:mod={!!d.edit || !!d.partsKey} onclick={d.startEditing}>
        <Icon name="cube" size={16} stroke={2} />{d.edit || d.partsKey ? t('edit.edited') : t('edit.start')}
      </button>
    {/if}
  {/if}
</div>
{#if layers}
  {#key d.sliceId}
    <LayerView sliceId={d.sliceId} bed={d.bed} filaments={d.layerFilaments} />
  {/key}
{/if}
<div class="modelwrap" class:hidden={layers}>
  {#key `${d.plate}:${d.bed}`}
    <ModelView
      bind:this={d.viewer}
      sceneUrl={`/api/files/${d.fileId}/scene?plate=${d.plate}`}
      bind:editing={d.editing}
      bind:editFull={d.editFull}
      quick={d.canEdit && d.view === 'model' && !d.morePlates.length}
      multiPlate={d.file.ext === '.3mf' && d.plates.length > 1}
      edit={d.edit}
      onedit={d.onEdit}
      painting={d.painting}
      paint={d.paint}
      onpaint={d.onPaint}
      url={`/api/files/${d.fileId}/model`}
      ext={d.file.ext}
      bed={d.bed}
      colors={d.filaments.map((f, i) => d.toolFor(i)?.color || f.color)}
      fallback={d.thumbUrl}
      placeholder={d.thumbUrl || `/api/files/${d.fileId}/thumb.png`}
      onready={d.viewerReady}
      onfail={() => (d.viewerSettled = true)}
    />
  {/key}
</div>
{#if d.painting}
  <PaintPanel
    viewer={d.viewer}
    tools={d.tools}
    baseTool={d.mapping[0] ?? null}
    colorOf={d.colorOf}
    canUndo={d.paintUndo}
  />
{/if}
{#if d.editing && d.editFull}
  <EditPanel
    start={d.editFull}
    viewer={d.viewer}
    info={d.editInfo}
    outside={d.editOutside}
    changed={!!d.edit}
    plates={d.edit ? d.extraEdits.length + 1 : 1}
    project={d.file.ext === '.3mf'}
    oncut={(e) => doCut(d, e)}
    cutting={d.cutting}
    filaments={Math.min(16, Math.max(d.filaments.length, d.tools.length))}
    mixes={d.validMixes.length}
    adaptive={() => adaptivePreview(d)}
  />
{/if}

<style>
  .viewbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-height: 34px;
    margin-bottom: 10px;
  }
  .viewswitch {
    flex: 1;
    max-width: 240px;
  }
  .editbtn,
  .done {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 0;
    border-radius: 10px;
    padding: 7px 12px;
    background: var(--fill);
    font-size: 14px;
    white-space: nowrap;
  }
  .editbtn.mod {
    color: var(--accent);
    font-weight: 600;
  }
  .editing {
    flex: 1;
    font-weight: 600;
  }
  .done {
    background: var(--accent);
    color: #fff;
    font-weight: 600;
  }
  .done:disabled {
    opacity: 0.45;
  }
  /* stays mounted: snapshot() needs the model for the preview image */
  .modelwrap.hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    opacity: 0;
    pointer-events: none;
  }
</style>
