<script>
  // Print setup: more colours than slots (lib/swaps.js, backend engine/swaps.py). Different colours on one slot are
  // swapped during the print: the hint says how many swaps, when, and whether the printer waits for them; colours
  // that overlap are named. Shown when the printer can do it and colours share a slot.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Switch from '../Switch.svelte';
  import Button from '../Button.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { colorDistance } from '../../lib/printers.svelte.js';
  import { sharesSlot, summary, startChanges, applySuggestion } from '../../lib/swaps.js';

  let { draft: d } = $props();

  const SIMILAR = 130; // backend printers/matching.py SIMILAR
  const same = (a, b) => (a == null || b == null ? a === b : colorDistance(a, b) <= SIMILAR);
  const shared = $derived(
    sharesSlot(
      d.mapping,
      d.filaments.map((f) => f.color),
      d.shownIdx,
      same,
    ),
  );
  const plan = $derived(d.fresh && d.swap ? d.swapPlan : null);
  const sum = $derived(summary(plan));
  const slotOf = (tool) => d.tools.find((x) => x.index === tool)?.label ?? String(tool + 1);
  const toolchanger = $derived(d.caps.filament_system === 'toolchanger');
  const slotWord = (tool) => t(toolchanger ? 'swap.tool' : 'swap.slot', { slot: slotOf(tool) });
</script>

{#if d.caps.filament_swap && (shared || sum)}
  <List header={t('swap.title')} footer={d.swap ? t(toolchanger ? 'swap.foot_pause' : 'swap.foot_live') : ''}>
    <Row title={t('swap.switch')} subtitle={t('swap.switch_sub')}>
      {#snippet trailing()}<Switch bind:checked={d.swap} label={t('swap.switch')} />{/snippet}
    </Row>
    {#if d.swap}
      {#if !d.fresh}
        <Row title={t('swap.after_slice')} />
      {:else if sum}
        <Row
          title={sum.conflicts
            ? t('swap.conflicts', { n: sum.conflicts })
            : t('swap.summary', { colors: sum.colors, slots: sum.slots, n: sum.swaps })}
        />
        {#each plan.swaps as s (s.n)}
          <Row>
            <span class="line">
              <span class="what">
                <span class="sw" style:background={s.from_color || 'var(--fill)'}></span>→<span
                  class="sw"
                  style:background={s.to_color || 'var(--fill)'}
                ></span>
                <span>{slotWord(s.tool)}</span>
              </span>
              <small>
                {t('swap.at_layer', { layer: s.pause })} · {t(s.live ? 'swap.no_stop' : 'swap.with_pause')}
              </small>
            </span>
          </Row>
        {/each}
        {#each startChanges(plan) as st (st.tool)}
          <Row>
            <span class="line">
              <span class="what">
                <span class="sw" style:background={st.color || 'var(--fill)'}></span>
                <span>{t('swap.load_first', { slot: slotWord(st.tool) })}</span>
              </span>
            </span>
          </Row>
        {/each}
        {#each plan.conflicts as c, k (k)}
          <Row>
            <span class="line bad">
              <span class="what">
                <span class="sw" style:background={c.a_color || 'var(--fill)'}></span>+<span
                  class="sw"
                  style:background={c.b_color || 'var(--fill)'}
                ></span>
                <span>
                  {c.kind === 'material'
                    ? t('swap.conflict_material', { slot: slotWord(c.tool) })
                    : c.from != null
                      ? t('swap.conflict_layers', { slot: slotWord(c.tool), from: c.from, to: c.to })
                      : t('swap.conflict_order', { slot: slotWord(c.tool) })}
                </span>
              </span>
            </span>
          </Row>
        {/each}
        {#if sum.conflicts && d.swapSuggestion}
          <Row>
            <span class="line">
              <span>{t('swap.suggestion')}</span>
              <Button size="sm" onclick={() => (d.mapping = applySuggestion(d.mapping, d.swapSuggestion))}>
                {t('swap.apply')}
              </Button>
            </span>
          </Row>
        {/if}
      {/if}
    {/if}
  </List>
{/if}

<style>
  .line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    width: 100%;
    flex-wrap: wrap;
  }
  .what {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .line small {
    color: var(--text-2);
  }
  .line.bad {
    color: var(--red, #e5484d);
  }
  .sw {
    display: inline-block;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
</style>
