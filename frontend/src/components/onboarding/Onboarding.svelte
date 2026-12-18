<script>
  // Setup assistant: find a printer → connect → check → build plate → test print → done.
  // Admins only (pages/routes.js). The step is saved in the account (PUT /api/onboarding), so the assistant
  // continues where it was left, also on another device. Step logic: lib/onboarding.js.
  import Page from '../Page.svelte';
  import Button from '../Button.svelte';
  import EmptyState from '../EmptyState.svelte';
  import StepSearch from './StepSearch.svelte';
  import StepConnect from './StepConnect.svelte';
  import StepCheck from './StepCheck.svelte';
  import StepPlate from './StepPlate.svelte';
  import StepTest from './StepTest.svelte';
  import StepDone from './StepDone.svelte';
  import { get, put } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { go } from '../../lib/router.svelte.js';
  import { store, startPrinters, printerById } from '../../lib/printers.svelte.js';
  import { resume, nextStep, prevStep, stepNumber, TOTAL } from '../../lib/onboarding.js';

  startPrinters();

  let data = $state(null); // GET /api/onboarding
  let error = $state(null);
  let step = $state('search');
  let printerId = $state(null);
  let hit = $state(null); // search hit for "connect"

  const printer = $derived(printerId != null ? printerById(printerId) : null);
  const model = $derived(printer ? store.catalog?.models?.[printer.model] : null);

  async function load() {
    error = null;
    try {
      data = await get('/onboarding');
      const r = resume(data.step, data.printers);
      step = r.step;
      printerId = r.printerId;
    } catch (e) {
      error = e;
    }
  }
  load();

  function show(s, id = printerId) {
    step = s;
    printerId = id;
    window.scrollTo(0, 0);
    put('/onboarding', { step: s, printer_id: id ?? null, done: s === 'done' }).catch(() => {});
  }

  // a step without what it needs (hit gone after a reload, printer removed meanwhile): back to the search
  $effect(() => {
    if (!data || !store.loaded) return;
    if ((step === 'connect' && !hit) || (['check', 'plate', 'test'].includes(step) && !printer)) show('search', null);
  });

  const next = () => show(nextStep(step));
  const back = () => show(prevStep(step));
</script>

<Page title={t('onboarding.title')} narrow>
  {#if error}
    <EmptyState icon="wifi-off" title={errorText(error)}>
      <Button kind="secondary" onclick={load}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !data || !store.loaded}
    <div class="loading"><span class="spin"></span></div>
  {:else}
    <div class="wizard">
      {#if step !== 'done'}
        <p class="count caption">{t('onboarding.step', { n: stepNumber(step), total: TOTAL })}</p>
        <div class="dots" aria-hidden="true">
          {#each Array(TOTAL) as _, i (i)}<span class:on={i < stepNumber(step)}></span>{/each}
        </div>
      {/if}

      {#if step === 'search'}
        <StepSearch
          onpick={(h) => {
            hit = h;
            show('connect', null);
          }}
          onknown={(id) => show('check', id)}
        />
      {:else if step === 'connect' && hit}
        <StepConnect {hit} onconnected={(id) => show('check', id)} onback={() => show('search', null)} />
      {:else if step === 'check' && printer}
        <StepCheck {printer} onnext={next} onback={back} />
      {:else if step === 'plate' && printer}
        <StepPlate {printer} {model} onnext={next} onback={back} />
      {:else if step === 'test' && printer}
        <StepTest
          {printer}
          sample={data.sample}
          sampleTitle={data.samples.find((s) => s.id === data.sample)?.title}
          onnext={next}
          onback={back}
        />
      {:else if step === 'done'}
        <StepDone {printer} push={data.push} detect={data.detect_configured} />
      {/if}

      {#if step !== 'done'}
        <div class="later"><Button kind="plain" onclick={() => go('/')}>{t('onboarding.cancel')}</Button></div>
      {/if}
    </div>
  {/if}
</Page>

<style>
  .wizard {
    max-width: 560px;
    margin: 0 auto;
    min-width: 0;
  }
  @media (min-width: 768px) {
    .wizard {
      padding: 24px 28px;
      border-radius: var(--r-lg);
      background: var(--surface);
      box-shadow: var(--shadow-sm);
    }
  }
  .count {
    text-align: center;
    margin: 0 0 8px;
  }
  .dots {
    display: flex;
    justify-content: center;
    gap: 6px;
    margin-bottom: 20px;
  }
  .dots span {
    width: 28px;
    height: 4px;
    border-radius: 2px;
    background: var(--fill);
  }
  .dots span.on {
    background: var(--accent);
  }
  .later {
    display: flex;
    justify-content: center;
    margin-top: 12px;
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
  /* shared by the steps */
  .wizard :global(.ob-title) {
    font-size: 24px;
    font-weight: 700;
    text-align: center;
    margin: 0 0 6px;
    overflow-wrap: anywhere;
  }
  .wizard :global(.ob-text) {
    text-align: center;
    color: var(--text-2);
    margin: 0 0 20px;
  }
  .wizard :global(.ob-img) {
    display: block;
    width: 100%;
    max-width: 320px;
    height: auto;
    margin: 0 auto 16px;
  }
  .wizard :global(.ob-actions) {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 16px;
  }
  .wizard :global(.ob-error) {
    color: var(--danger);
    font-size: 14px;
    margin: 0 4px 12px;
  }
  .wizard :global(.ob-note) {
    font-size: 13px;
    color: var(--text-2);
    margin: -4px 4px 16px;
  }
</style>
