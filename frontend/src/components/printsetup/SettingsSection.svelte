<script>
  // Print setup: basic settings — the maker's settings or ours (purpose, quality, supports), smart settings, and
  // the button that unfolds "More settings".
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Segmented from '../Segmented.svelte';
  import PurposeChips from '../PurposeChips.svelte';
  import HelpButton from '../HelpButton.svelte';
  import NextHint from '../troubleshoot/NextHint.svelte';
  import { t } from '../../lib/i18n.svelte.js';

  let { draft: d } = $props();

  const qualityOpts = $derived(['fast', 'standard', 'fine'].map((v) => ({ value: v, label: t(`print.q.${v}`) })));
  const supportOpts = $derived(['off', 'auto', 'everywhere'].map((v) => ({ value: v, label: t(`print.s.${v}`) })));
  const creatorOpts = $derived([
    { value: true, label: t('print.creator_yes') },
    { value: false, label: t('print.creator_no') },
  ]);
  const changed = $derived(d.advancedOn && Object.keys(d.advanced).length);
  const moreSummary = $derived(
    d.usesCreator
      ? ''
      : [
          t('print.more_sum', {
            brim: t(`print.a.${d.basic.adhesion}`).toLowerCase(),
            strength: t(`print.st.${d.basic.strength}`),
          }),
          changed ? t('adv.changed', { n: Object.keys(d.advanced).length }) : '',
        ]
          .filter(Boolean)
          .join(' · '),
  );
  const smartText = $derived.by(() => {
    const smart = d.smart;
    if (!smart) return '';
    const sup = { off: 'smart.no_supports', auto: 'smart.supports_auto', everywhere: 'smart.supports_everywhere' }[
      smart.supports
    ];
    const out = [t(sup)];
    if (d.warpType) out.push(t('smart.brim_warp', { type: d.warpType }));
    else if (smart.adhesion === 'on') out.push(t('smart.brim_small'));
    if (d.limits)
      out.push(
        t('smart.limits', {
          a: `${Math.round(d.limits.overhang_angle)}°`,
          b: `${Math.round(d.limits.bridge_length)} mm`,
        }),
      );
    return out.join(' ');
  });
  const footer = $derived(
    d.usesCreator
      ? t(d.creatorForeign ? 'print.creator_foreign' : 'print.creator_text', {
          name: d.analysis.process_name || d.analysis.creator_printer || '3MF',
          printer: d.analysis.creator_printer || '',
        })
      : '',
  );
</script>

<List header={t('print.settings')} {footer}>
  <div class="pad stack">
    <NextHint
      fileId={d.fileId}
      ready={!!d.file && !d.prefill}
      onapply={d.takeNext}
      onundo={d.undoNext}
      printerId={d.printerId}
      material={d.tools.find((x) => x.index === d.mapping[0])?.type}
      hole={d.advanced.xy_hole_compensation}
    />
    {#if d.creatorPossible}
      <label>
        {t('print.creator_title')}<Segmented
          options={creatorOpts}
          bind:value={d.useCreator}
          label={t('print.creator_title')}
        />
      </label>
    {/if}
    {#if !d.usesCreator}
      <PurposeChips
        bind:basic={d.basic}
        withQuality={!d.processProfile}
        types={d.shownIdx.map((i) => d.toolFor(i)?.type || d.filaments[i]?.type)}
      />
      {#if !d.processProfile}
        <div class="field">
          <span>{t('print.quality')}<HelpButton key="quality" title={t('print.quality')} /></span><Segmented
            options={qualityOpts}
            bind:value={d.basic.quality}
            label={t('print.quality')}
          />
        </div>
      {/if}
      <div class="field">
        <span>
          {t('print.supports')}<HelpButton key="supports" title={t('print.supports')} />
        </span><Segmented
          options={supportOpts}
          bind:value={d.basic.supports}
          onchange={() => (d.manual.supports = true)}
          label={t('print.supports')}
        />
      </div>
      {#if d.smart}
        <p class="smart">
          <Icon name="sparkles" size={15} stroke={2} />
          <span>
            {#if d.oriented}{t('smart.oriented')}
              <button type="button" class="link" onclick={d.undoOrient}>
                {t('smart.orient_undo')}
              </button>{' '}{/if}{smartText}
            {#if d.basic.supports !== d.smart.supports || d.basic.adhesion !== d.smartAdhesion}
              <button type="button" class="link" onclick={d.applySmart}>{t('smart.apply')}</button>
            {/if}
          </span>
        </p>
      {/if}
    {/if}
  </div>
  <button type="button" class="morebtn" aria-expanded={d.moreOpen} onclick={d.toggleMore}>
    <span>{t('print.more')}</span>
    <span class="moresum">{d.moreOpen ? '' : moreSummary}</span>
    <Icon name="chevron-down" size={16} stroke={2.2} class={d.moreOpen ? 'flip' : ''} />
  </button>
</List>

<style>
  .pad {
    padding: 12px 16px;
  }
  .stack {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .stack label,
  .stack .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 13px;
    color: var(--text-2);
  }
  .morebtn {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 12px 16px;
    border: 0;
    border-top: 0.5px solid var(--separator);
    background: transparent;
    color: var(--accent);
    font-size: 16px;
    text-align: left;
  }
  .smart {
    display: flex;
    gap: 6px;
    margin: -4px 0 0;
    font-size: 13px;
    line-height: 1.35;
    color: var(--text-2);
  }
  .smart :global(svg) {
    flex: none;
    margin-top: 1px;
    color: var(--accent);
  }
  .smart .link {
    border: 0;
    padding: 0;
    background: none;
    color: var(--accent);
    font-size: 13px;
    font-weight: 600;
  }
  .moresum {
    flex: 1;
    text-align: right;
    font-size: 13px;
    color: var(--text-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .morebtn :global(.flip) {
    transform: rotate(180deg);
  }
</style>
