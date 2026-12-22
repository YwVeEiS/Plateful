<script>
  // Learning path (B5) on the printer page: progress, the next sensible step with its button, a slot still to
  // calibrate. Hidden per account (✕, back on under More → First steps), in experienced mode (lib/hints.js) and
  // when everything is done.
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import { get, put } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { isExpert } from '../lib/hints.js';
  import {
    cardVisible,
    nextStep,
    titleKey,
    textKey,
    actionKey,
    actionHref,
    uncalibrated,
    slotName,
    slotHref,
  } from '../lib/learn.js';

  let data = $state(null);

  const expert = $derived(isExpert(session.user?.settings));

  $effect(() => {
    if (expert) return;
    get('/learn', { quiet401: true })
      .then((d) => (data = d))
      .catch(() => (data = null));
  });

  const step = $derived(nextStep(data));
  const slot = $derived(uncalibrated(data?.slots)[0] ?? null);
  const href = $derived(step ? actionHref(step) : null);

  async function hide() {
    const before = data;
    data = { ...data, hidden: true };
    try {
      data = await put('/learn', { hidden: true });
      toast(t('learn.hide_text'), { ms: 4500 });
    } catch (e) {
      data = before;
      toast(errorText(e), { kind: 'error', ms: 4500 });
    }
  }
</script>

{#if !expert && cardVisible(data)}
  <section class="learn" aria-label={t('learn.title')}>
    <div class="head">
      <span class="badge"><Icon name="sparkles" size={18} stroke={2} /></span>
      <a class="title" href="#/more/learn">
        <span class="name">{t('learn.title')}</span>
        <span class="progress-text">{t('learn.progress', { done: data.done, total: data.total })}</span>
      </a>
      <button type="button" class="close" aria-label={t('learn.hide')} title={t('learn.hide')} onclick={hide}>
        <Icon name="close" size={18} stroke={2} />
      </button>
    </div>
    <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax={data.total} aria-valuenow={data.done}>
      <span style:width={`${Math.round((100 * data.done) / Math.max(1, data.total))}%`}></span>
    </div>
    {#if step}
      <p class="next"><span class="label">{t('learn.next')}</span> <strong>{t(titleKey(step))}</strong></p>
      <p class="text">{t(textKey(step))}</p>
    {:else if slot}
      <p class="next">
        <strong>
          {t('learn.slot_open', { material: slot.material, slot: slotName(slot.label, t('printers.external')) })}
        </strong>
      </p>
      <p class="text">{slot.printer}</p>
    {/if}
    <div class="actions">
      {#if step && href}
        <Button size="sm" {href}>{t(actionKey(step))}</Button>
      {:else if !step && slot}
        <Button size="sm" href={slotHref(slot)}>{t('learn.action.calibrate')}</Button>
      {/if}
      <Button size="sm" kind="plain" href="#/more/learn">{t('learn.open_all')}</Button>
    </div>
  </section>
{/if}

<style>
  .learn {
    margin: 0 0 16px;
    padding: 14px 16px 12px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    min-width: 0;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .badge {
    flex: none;
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 8px;
    background: #ff2d55;
    color: #fff;
  }
  .title {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    color: inherit;
    text-decoration: none;
  }
  .name {
    font-weight: 600;
  }
  .progress-text {
    font-size: 13px;
    color: var(--text-2);
  }
  .close {
    flex: none;
    border: 0;
    background: none;
    color: var(--text-2);
    padding: 6px;
    margin: -6px -6px -6px 0;
    cursor: pointer;
    border-radius: 8px;
  }
  .bar {
    height: 4px;
    margin: 12px 0 10px;
    border-radius: 2px;
    background: var(--separator);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
    border-radius: 2px;
  }
  .next {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .label {
    color: var(--text-2);
  }
  .text {
    margin: 4px 0 0;
    font-size: 14px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 12px;
  }
</style>
