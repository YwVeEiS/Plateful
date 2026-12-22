<script>
  // Pre-print check (B3): the notes from lib/precheck.js as one card above the print button. Each note has one
  // sentence, a short reason and, where possible, a button that fixes it. Nothing here blocks the print.
  // A note can be hidden for good ("Don't show again"), or all of them switched off in Help & notes (pages/more/Hints.svelte); both per account
  // (lib/hints.js). Sticky ones (nozzle, spool) are real problems and always show.
  import Icon from './Icon.svelte';
  import Button from './Button.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session, setSetting } from '../lib/session.svelte.js';
  import {
    hintPrefs,
    visibleHints,
    hiddenCount,
    withHidden,
    withoutHidden,
    mergeLegacy,
    LEGACY_KEY,
  } from '../lib/hints.js';

  let { items = [], onfix, count = $bindable(0) } = $props();

  const prefs = $derived(hintPrefs(session.user?.settings));
  const shown = $derived(visibleHints(items, prefs));
  $effect(() => {
    count = shown.length;
  });
  const hiddenHere = $derived(hiddenCount(items, prefs));

  // notes hidden in this browser before (B3 kept them per browser): move them to the account once
  $effect(() => {
    if (!session.user) return;
    try {
      const merged = mergeLegacy(prefs.hidden, localStorage.getItem(LEGACY_KEY));
      if (merged) setSetting('precheck_hidden', merged);
      localStorage.removeItem(LEGACY_KEY);
    } catch {
      /* no storage: nothing to move */
    }
  });

  const plateName = (p) => t(`print.plates.${p}`);
  const vars = (it) => (it.vars?.plate ? { ...it.vars, plate: plateName(it.vars.plate) } : (it.vars ?? {}));

  function fixLabel(fix) {
    if (fix.plate) return t('precheck.fix_plate', { plate: plateName(fix.plate) });
    if (fix.lanes) return t('precheck.fix_lanes');
    if (fix.tool != null) return t('precheck.fix_tool');
    if (fix.basic?.supports) return t('precheck.fix_supports');
    if (fix.basic?.adhesion) return t('precheck.fix_brim');
    return '';
  }

  function apply(it) {
    onfix?.(it.fix);
    toast(t('precheck.applied'));
  }

  function hide(it) {
    setSetting('precheck_hidden', withHidden(prefs.hidden, it.id));
    toast(t('precheck.hidden_toast'));
  }

  function showAll() {
    setSetting(
      'precheck_hidden',
      withoutHidden(
        prefs.hidden,
        items.map((x) => x.id),
      ),
    );
  }
</script>

{#if shown.length || hiddenHere}
  <section class="precheck" id="precheck" aria-labelledby="precheck-title">
    <h2 id="precheck-title" class="head" class:calm={!shown.length}>
      <Icon name={shown.length ? 'warning' : 'check'} size={17} stroke={2.2} />
      <span>
        {t('precheck.title')}{shown.length
          ? `: ${shown.length === 1 ? t('precheck.count_one') : t('precheck.count', { n: shown.length })}`
          : ''}
      </span>
    </h2>
    {#if shown.length}
      <ul>
        {#each shown as it (it.id)}
          <li data-check={it.id}>
            <p class="what">{t(`precheck.${it.key}`, vars(it))}</p>
            <p class="why">{t(`precheck.${it.why}`, vars(it))}{it.key === 'bed' ? ` ${t('precheck.bed_tip')}` : ''}</p>
            {#if it.fix || !it.sticky}
              <div class="acts">
                {#if it.fix}
                  <Button kind="secondary" size="sm" onclick={() => apply(it)}>{fixLabel(it.fix)}</Button>
                {/if}
                {#if !it.sticky}
                  <button type="button" class="link" onclick={() => hide(it)}>{t('precheck.hide')}</button>
                {/if}
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    {#if hiddenHere}
      <p class="foot">
        <span>{hiddenHere === 1 ? t('precheck.hidden_one') : t('precheck.hidden', { n: hiddenHere })}</span>
        <button type="button" class="link" onclick={showAll}>{t('precheck.show_all')}</button>
      </p>
    {/if}
  </section>
{/if}

<style>
  .precheck {
    margin: 0 0 28px;
    padding: 12px 16px;
    border-radius: var(--r);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    /* the left edge in the warning colour: noticeable, not alarming */
    border-left: 4px solid var(--warning, #ff9500);
  }
  .head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0;
    font-family: var(--font);
    font-size: 15px;
    font-weight: 600;
    color: var(--text);
  }
  .head :global(svg) {
    flex: none;
    color: var(--warning, #ff9500);
  }
  .head.calm :global(svg) {
    color: var(--text-2);
  }
  .head.calm {
    font-weight: 500;
    color: var(--text-2);
  }
  ul {
    list-style: none;
    margin: 6px 0 0;
    padding: 0;
  }
  li {
    padding: 10px 0;
    border-top: 0.5px solid var(--separator, rgba(128, 128, 128, 0.3));
    min-width: 0;
  }
  li:first-child {
    border-top: 0;
  }
  p {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .what {
    font-size: 15px;
    line-height: 1.35;
    color: var(--text);
  }
  .why {
    margin-top: 3px;
    font-size: 13px;
    line-height: 1.4;
    color: var(--text-2);
  }
  .acts {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 16px;
    margin-top: 8px;
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    margin-top: 8px;
    font-size: 13px;
    color: var(--text-2);
  }
  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    font-size: 13px;
    cursor: pointer;
    min-height: 32px;
  }
  .foot .link {
    min-height: 0;
  }
</style>
