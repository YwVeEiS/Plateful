<script>
  // Print setup: the job — printer, which slot each colour comes from, bed type.
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import HelpButton from '../HelpButton.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { store, onColor } from '../../lib/printers.svelte.js';

  let { draft: d } = $props();

  const printer = $derived(d.printer);
  const used = $derived(d.used);
  // nothing to choose: no slots and no profiles
  const noChoice = $derived(
    !d.tools.length && !d.unknownTools.length && !d.ownFilaments.length && !d.sysProfiles.filaments.length,
  );
</script>

<List header={t('print.job')}>
  {#if !store.printers.length}
    <Row title={t('print.no_printers')} href="#/printers" />
  {:else}
    <Row onclick={() => (d.printerPick = true)} chevron>
      <span class="jrow">
        <span class="jk">{t('print.printer')}</span>
        {#if d.pool}
          <span class="jv pool">
            <span>{t('pool.next_free')}</span><small>
              {printer ? t('pool.preview_on', { name: printer.name }) : ''}
            </small>
          </span>
        {:else}
          <span class="jv">
            {printer?.name ?? '–'}<small class:bad={d.printerOffline}>
              {printer ? t(`printers.status.${printer.state?.status ?? 'offline'}`) : ''}
            </small>
          </span>
        {/if}
      </span>
    </Row>
  {/if}
  {#if printer}
    {#each d.pool ? [] : d.shownIdx as i (i)}
      {@const f = d.filaments[i]}
      {@const tl = d.toolFor(i)}
      {@const prof = d.filProfiles[i]}
      <Row onclick={() => (d.picking = i)} disabled={noChoice} chevron>
        <span class="jrow" class:unused={used && !used.includes(i)}>
          <span class="jk">{d.shownIdx.length > 1 ? t('print.color_n', { n: i + 1 }) : t('print.color')}</span>
          <span class="jv maprow">
            {#if d.shownIdx.length > 1 && f.color}
              <span class="sw small" style:background={f.color}></span>
              <Icon name="chevron-right" size={12} stroke={2.4} class="arrow" />
            {/if}
            <span class="sw tool" style:background={tl?.color || 'var(--fill)'} style:color={onColor(tl?.color)}>
              {tl ? (tl.label === 'ext' ? 'E' : tl.label) : '?'}
            </span>
            <span class="mtext">
              <span>{tl ? `${tl.type || '?'}${tl.sub_type ? ` ${tl.sub_type}` : ''}` : '–'}</span>
              {#if (used && !used.includes(i)) || tl?.loaded === false || prof || tl?.profile?.name || (tl && !tl.type)}
                <small>
                  {[
                    used && !used.includes(i) ? t('print.unused') : '',
                    tl?.loaded === false ? t('printers.not_loaded') : '',
                    prof ? d.profileName(prof) : tl?.profile?.name || '',
                    tl && !tl.type ? t('slots.set') : '',
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </small>
              {/if}
            </span>
          </span>
        </span>
      </Row>
    {/each}
    <Row>
      <span class="jrow">
        <span class="jk">{t('print.bed')}<HelpButton key="bed" title={t('print.bed')} /></span>
        <select class="inline-select" bind:value={d.plateType} aria-label={t('print.bed')}>
          {#each d.model?.plates ?? [] as pl (pl)}
            <option value={pl}>{t(`print.plates.${pl}`)}</option>
          {/each}
        </select>
      </span>
    </Row>
  {/if}
</List>

<style>
  .mtext {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .mtext small {
    font-size: 13px;
    color: var(--text-2);
  }
  .maprow {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .sw {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .sw.tool {
    width: 32px;
    height: 32px;
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 700;
  }
  .maprow :global(.arrow) {
    color: var(--text-3);
    margin: 0 -4px;
  }
  .jrow {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
  }
  .jrow.unused {
    opacity: 0.5;
  }
  .jk {
    flex: none;
    color: var(--text-2);
  }
  .jv {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    text-align: right;
  }
  .jv small {
    font-size: 13px;
    color: var(--text-2);
  }
  .jv.pool {
    flex-direction: column;
    align-items: flex-end;
    gap: 0;
  }
  .jv.pool > * {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .jv small.bad {
    color: var(--danger);
  }
  .jv .mtext {
    align-items: flex-end;
  }
  .inline-select {
    border: 0;
    background: transparent;
    color: var(--text);
    font-size: 16px;
    text-align: right;
    text-align-last: right;
    padding: 4px 0;
    min-width: 0;
    max-width: 60%;
  }
  .sw.small {
    width: 16px;
    height: 16px;
  }
</style>
