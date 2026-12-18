<script>
  // Learning path (B5), More → First steps: every step with its tick (set by the server from prints, calibrations
  // and ratings), the value a calibration found, a button for open steps, skip/bring back; loaded slots that are
  // not calibrated for their material; switch for the card on the printer page (per account).
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Switch from '../../components/Switch.svelte';
  import Button from '../../components/Button.svelte';
  import Icon from '../../components/Icon.svelte';
  import EmptyState from '../../components/EmptyState.svelte';
  import { get, put } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import {
    grouped,
    titleKey,
    textKey,
    actionKey,
    actionHref,
    resultValue,
    slotName,
    slotHref,
  } from '../../lib/learn.js';

  let data = $state(null);
  let error = $state(null);
  let busy = $state(false);

  async function load() {
    error = null;
    try {
      data = await get('/learn');
    } catch (e) {
      error = e;
    }
  }
  load();

  async function change(body) {
    busy = true;
    try {
      data = await put('/learn', body);
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4500 });
    } finally {
      busy = false;
    }
  }

  const groups = $derived(grouped(data?.steps));
  const ext = $derived(t('printers.external'));
  const kindNames = (kinds) => kinds.map((k) => t(`calib.kind.${k}`)).join(', ');
</script>

<Page title={t('learn.title')} backTo="/more" backLabel={t('more.title')} narrow>
  {#if error}
    <EmptyState icon="wifi-off" title={errorText(error)}>
      <Button kind="secondary" onclick={load}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !data}
    <div class="loading"><span class="spin"></span></div>
  {:else}
    <div class="intro">
      <p>{data.next ? t('learn.intro') : t('learn.all_done')}</p>
      <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax={data.total} aria-valuenow={data.done}>
        <span style:width={`${Math.round((100 * data.done) / Math.max(1, data.total))}%`}></span>
      </div>
      <p class="count">{t('learn.progress', { done: data.done, total: data.total })}</p>
    </div>

    {#each groups as g (g.id)}
      <List header={t(`learn.group.${g.id}`)} footer={g.id === 'calibrate' ? t('learn.group_text.calibrate') : ''}>
        {#each g.steps as s (s.id)}
          {@const href = actionHref(s)}
          {@const value = resultValue(s)}
          <div class="step" class:done={s.done} class:skipped={s.skipped} class:next={s.id === data.next}>
            <span class="tick" aria-label={s.done ? t('learn.done') : s.skipped ? t('learn.skipped') : ''}>
              {#if s.done}<Icon name="check" size={16} stroke={2.6} />{/if}
            </span>
            <div class="body">
              <span class="name">{t(titleKey(s))}</span>
              {#if s.done && value}
                <span class="result">
                  {t('learn.result', { value, material: s.result.material, printer: s.result.printer })}
                </span>
              {:else if !s.done}
                <span class="text">{t(textKey(s))}</span>
              {/if}
              {#if !s.done}
                <div class="actions">
                  {#if !s.skipped && href}
                    <Button size="sm" kind={s.id === data.next ? 'primary' : 'secondary'} {href}>
                      {t(actionKey(s))}
                    </Button>
                  {/if}
                  {#if s.skipped}
                    <Button size="sm" kind="plain" disabled={busy} onclick={() => change({ unskip: s.id })}>
                      {t('learn.unskip')}
                    </Button>
                  {:else}
                    <Button size="sm" kind="plain" disabled={busy} onclick={() => change({ skip: s.id })}>
                      {t('learn.skip')}
                    </Button>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/each}
      </List>
    {/each}

    {#if data.slots.length}
      <List header={t('learn.slots')} footer={t('learn.slots_text')}>
        {#each data.slots as sl (`${sl.printer_id}-${sl.tool}`)}
          {@const where = t('learn.slot_where', { printer: sl.printer, slot: slotName(sl.label, ext) })}
          {#if sl.done.length}
            <Row
              title={where}
              subtitle={`${sl.material} · ${t('learn.slot_done', { tests: kindNames(sl.done) })}`}
              href={slotHref(sl)}
            >
              {#snippet trailing()}
                <span class="dot" style:background={sl.color || 'var(--text-3)'}></span>
              {/snippet}
            </Row>
          {:else}
            <Row
              title={t('learn.slot_open', { material: sl.material, slot: slotName(sl.label, ext) })}
              subtitle={sl.printer}
              href={slotHref(sl)}
            >
              {#snippet trailing()}
                <span class="dot" style:background={sl.color || 'var(--text-3)'}></span>
              {/snippet}
            </Row>
          {/if}
        {/each}
      </List>
    {/if}

    <List footer={t('learn.show_card_text')}>
      <Row title={t('learn.show_card')}>
        {#snippet trailing()}
          <Switch
            checked={!data.hidden}
            disabled={busy}
            label={t('learn.show_card')}
            onchange={(v) => change({ hidden: !v })}
          />
        {/snippet}
      </Row>
    </List>
  {/if}
</Page>

<style>
  .intro {
    margin: 0 4px 24px;
  }
  .intro p {
    margin: 0;
    color: var(--text-2);
  }
  .intro .count {
    font-size: 13px;
  }
  .bar {
    height: 6px;
    margin: 14px 0 6px;
    border-radius: 3px;
    background: var(--separator);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
    border-radius: 3px;
  }
  .step {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 12px 16px;
  }
  .step:not(:last-child)::after {
    content: '';
    position: absolute;
    left: 52px;
    right: 0;
    bottom: 0;
    height: 0.5px;
    background: var(--separator);
  }
  .tick {
    flex: none;
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    margin-top: 1px;
    border-radius: 50%;
    border: 2px solid var(--text-3);
    color: #fff;
  }
  .done .tick {
    border-color: var(--success, #34c759);
    background: var(--success, #34c759);
  }
  .next .tick {
    border-color: var(--accent);
  }
  .skipped .tick {
    border-style: dashed;
  }
  .body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    overflow-wrap: anywhere;
  }
  .name {
    font-size: 17px;
  }
  .done .name,
  .skipped .name {
    color: var(--text-2);
  }
  .text,
  .result {
    font-size: 14px;
    color: var(--text-2);
  }
  .skipped .text {
    display: none;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 8px;
  }
  .dot {
    flex: none;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.15);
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
    border: 3px solid var(--separator);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
