<script>
  // Step 5: test print. Takes the suggested test model (Orca Cube), slices it for the printer with the first
  // loaded filament and shows time and grams. "Print" asks whether the plate is clear, then sends the job and
  // shows the progress here. Nothing starts without that tap.
  import Button from '../Button.svelte';
  import Sheet from '../Sheet.svelte';
  import { get, post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { store, upsertJob, duration, grams } from '../../lib/printers.svelte.js';
  import { firstLoadedSlot, testPrintState } from '../../lib/onboarding.js';

  let { printer, sample, sampleTitle = '', onnext, onback } = $props();

  let sliceId = $state(null);
  let jobId = $state(null);
  let error = $state('');
  let asking = $state(false);
  let sending = $state(false);

  // svelte-ignore state_referenced_locally
  const slot = firstLoadedSlot(printer.state?.tools ?? []);
  const tool = $derived((printer.state?.tools ?? []).find((x) => x.index === slot));
  const slice = $derived(sliceId != null ? store.slices[sliceId] : null);
  const result = $derived(slice?.status === 'done' ? slice.result : null);
  const job = $derived(jobId != null ? store.jobs.find((j) => j.id === jobId) : null);
  // the job list is fetched anew after a reconnect and may no longer hold it: keep the last state seen
  let lastJob = $state(null);
  $effect(() => {
    if (job) lastJob = { status: job.status };
  });
  const phase = $derived(testPrintState(job ?? lastJob ?? (jobId != null ? { status: 'sending' } : null), printer));
  const progress = $derived(Math.round((printer.state?.progress ?? 0) * 100));

  async function prepare() {
    error = '';
    try {
      const file = await post(`/samples/${encodeURIComponent(sample)}`);
      const n = Math.max(1, file.analysis?.filaments?.length ?? 1);
      const s = await post('/slices', {
        file_id: file.id,
        printer_id: printer.id,
        plate: 1,
        plate_type: printer.settings?.plate ?? null,
        mapping: Array(n).fill(slot),
      });
      if (!store.slices[s.id] || store.slices[s.id].status === 'queued') store.slices[s.id] = s;
      sliceId = s.id;
      poll(s.id);
    } catch (e) {
      error = errorText(e);
    }
  }

  // the live channel updates the slice too; this is the fallback if it is gone
  async function poll(id) {
    if (id !== sliceId) return;
    const cur = store.slices[id];
    if (cur && ['done', 'failed', 'cancelled'].includes(cur.status)) {
      if (cur.status !== 'done') error = errorText(cur.error ?? { code: 'slice_failed' });
      return;
    }
    try {
      store.slices[id] = await get(`/slices/${id}`);
    } catch {
      /* next try */
    }
    setTimeout(() => poll(id), 2500);
  }

  if (sample && slot != null) prepare();

  async function print() {
    sending = true;
    error = '';
    try {
      const j = await post('/jobs', { slice_id: sliceId, action: 'print', plate_confirmed: true });
      upsertJob(j);
      jobId = j.id;
      asking = false;
    } catch (e) {
      error = errorText(e);
      asking = false;
    } finally {
      sending = false;
    }
  }
</script>

<h2 class="ob-title">{t('onboarding.test_title')}</h2>
<p class="ob-text">{t('onboarding.test_text')}</p>

<div class="box">
  <img class="cube" src="icon.svg" alt="" width="56" height="56" />
  <div class="info">
    {#if !sample}
      <p>{t('onboarding.test_no_sample')}</p>
    {:else if slot == null}
      <p>{t('onboarding.test_no_filament')}</p>
    {:else}
      <p class="name">{sampleTitle || sample}</p>
      <p class="sub">
        <span class="dot" style:background={tool?.color || 'var(--fill)'}></span>
        {t('onboarding.test_filament', {
          slot: [tool?.label === 'ext' ? t('printers.external') : tool?.label, tool?.type].filter(Boolean).join(' · '),
        })}
      </p>
      {#if result}
        <p class="sub">
          {t('onboarding.test_summary', { time: duration(result.seconds), grams: grams(result.grams_total) })}
        </p>
      {:else if !error}
        <p class="sub"><span class="spin"></span>{t('onboarding.preparing')}</p>
      {/if}
    {/if}
  </div>
</div>

{#if phase === 'sending'}
  <p class="state">{t('onboarding.sending')}</p>
{:else if phase === 'printing'}
  <div class="bar"><span style:width={`${progress}%`}></span></div>
  <p class="state">
    {t('onboarding.printing', { p: progress })}{printer.state?.remaining
      ? ` · ${t('onboarding.printing_left', { time: duration(printer.state.remaining) })}`
      : ''}
  </p>
{:else if phase === 'finished'}
  <p class="state ok">{t('onboarding.finished')}</p>
{:else if phase === 'failed'}
  <p class="state bad">{t('onboarding.failed')}</p>
{/if}

{#if error}<p class="ob-error" role="alert">{error}</p>{/if}

<div class="ob-actions">
  {#if !phase}
    <Button size="lg" full disabled={!result} onclick={() => (asking = true)}>{t('onboarding.print')}</Button>
    <Button kind="plain" full onclick={onnext}>{t('onboarding.test_later')}</Button>
    <Button kind="plain" full onclick={onback}>{t('common.back')}</Button>
  {:else}
    <Button size="lg" full kind={phase === 'finished' ? 'primary' : 'secondary'} onclick={onnext}>
      {t('common.next')}
    </Button>
  {/if}
</div>

<Sheet bind:open={asking} title={t('onboarding.plate_question')}>
  <p class="ob-text">{t('onboarding.plate_question_text')}</p>
  <div class="ob-actions">
    <Button size="lg" full busy={sending} onclick={print}>{t('onboarding.plate_yes')}</Button>
    <Button kind="plain" full onclick={() => (asking = false)}>{t('common.cancel')}</Button>
  </div>
</Sheet>

<style>
  .box {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 14px 16px;
    border-radius: var(--r-lg);
    background: var(--fill);
    min-width: 0;
  }
  .cube {
    border-radius: 12px;
    flex: none;
  }
  .info {
    min-width: 0;
  }
  .info p {
    margin: 0;
  }
  .name {
    font-weight: 600;
  }
  .sub {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--text-2);
    font-size: 14px;
    overflow-wrap: anywhere;
  }
  .dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
  .spin {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
    flex: none;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .bar {
    height: 8px;
    border-radius: 4px;
    background: var(--fill);
    overflow: hidden;
    margin-top: 16px;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 0.4s var(--ease);
  }
  .state {
    text-align: center;
    margin: 10px 0 0;
    font-weight: 600;
  }
  .state.ok {
    color: var(--success, #34c759);
  }
  .state.bad {
    color: var(--danger);
  }
</style>
