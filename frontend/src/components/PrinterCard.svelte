<script>
  // A printer's card: live state, progress, spools, controls and queue.
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';
  import Button from './Button.svelte';
  import Sheet from './Sheet.svelte';
  import Camera from './Camera.svelte';
  import SlotFilament from './SlotFilament.svelte';
  import SkipObjects from './SkipObjects.svelte';
  import RepeatPrint from './RepeatPrint.svelte';
  import { t, i18n, errorText } from '../lib/i18n.svelte.js';
  import { get, post } from '../lib/api.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { reportView } from '../lib/report.js';
  import {
    store,
    modelLabel,
    queueOf,
    failedOf,
    duration,
    endClock,
    onColor,
    upsertPrinter,
    upsertJob,
  } from '../lib/printers.svelte.js';
  import {
    statusOf,
    controls,
    usableTools,
    toolLabel,
    swatchLabel,
    toolTitle,
    cardTemps,
    prettyName,
    bambuText,
    reportKey,
    refillText,
    refillsDone as doneRefills,
    stageText as stageLine,
    pauseText,
    lastEndedJob,
    showRepeat as repeatOffered,
    loadingText,
  } from '../lib/printer.js';

  let { printer, onsettings, detail = false } = $props();

  const cam = $derived(printer.cameras?.[0]?.id);

  const s = $derived(printer.state ?? {});
  const status = $derived(statusOf(s).status);
  const active = $derived(statusOf(s).busy);
  const queue = $derived(queueOf(printer.id));
  const failed = $derived(failedOf(printer.id));
  const tools = $derived(usableTools(s.tools));
  const temps = $derived(cardTemps(t, s));
  const pct = $derived(s.progress != null ? Math.round(s.progress * 100) : null);
  const end = $derived(s.remaining ? endClock(s.remaining, i18n.lang) : null);
  const jobTitle = $derived(prettyName(s.job_name || s.job_file));
  const needsClear = $derived(status === 'finished' && !printer.plate_clear);

  let busy = $state('');
  let slotFor = $state(null); // tool whose filament is being set (SlotFilament)
  let confirmCancel = $state(false);
  let confirmPlate = $state(null); // job that should start after "Plate is clear"
  let skipOpen = $state(false); // skip objects of the running print
  let skipJob = $state(null); // … or of a job that hasn't started
  let skipJobOpen = $state(false);

  // Number of objects of the running print and of the waiting jobs: "Objects" only with two or more
  const canSkip = $derived(controls(printer).skip);
  let objectCount = $state(0);
  let countFor = '';
  $effect(() => {
    const key = active && canSkip ? `${s.job_file}|${status === 'preparing'}` : '';
    if (key === countFor) return;
    countFor = key;
    objectCount = 0;
    if (!key) return;
    get(`/printers/${printer.id}/objects`)
      .then((r) => {
        if (countFor === key) objectCount = r.objects.length;
      })
      .catch(() => {});
  });
  let jobCounts = $state({});
  $effect(() => {
    if (!canSkip) return;
    for (const j of queue) {
      if (j.status === 'sending' || j.id in jobCounts) continue;
      jobCounts[j.id] = 0;
      get(`/jobs/${j.id}/objects`)
        .then((r) => (jobCounts[j.id] = r.objects.length))
        .catch(() => {});
    }
  });
  const skippedCount = $derived((s.skipped_objects ?? []).length);
  // "Print again": the job that just ended on this printer
  let repeatOpen = $state(false);
  // the printer's newest job, if it has ended; after a cancel or failure offered for a day
  const lastJob = $derived(lastEndedJob(store.jobs, printer.id));
  const showRepeat = $derived(repeatOffered(status, lastJob));
  // "What does this message mean?": the backend explains codes and known Klipper messages (B2)
  let reportItems = $state(null);
  let reportFor = '';
  let whatOpen = $state(false);
  $effect(() => {
    const key = reportKey(s, i18n.lang);
    if (key === reportFor) return;
    reportFor = key;
    reportItems = null;
    if (!key) {
      whatOpen = false;
      return;
    }
    get(`/printers/${printer.id}/explain?lang=${i18n.lang}`)
      .then((r) => {
        if (reportFor === key) reportItems = r.items;
      })
      .catch(() => {});
  });
  const report = $derived(reportItems ? reportView(t, reportItems, (code) => bambuText(t, code)) : null);
  const pauseReport = $derived(pauseText(t, s, report));
  const stage = $derived(stageLine(t, s, report));
  // The printer refills by itself from another slot (U1, AMS backup): an info, nothing to do
  const refilling = $derived(s.stage === 'refilling');
  const refillsDone = $derived(doneRefills(s));

  async function action(a) {
    busy = a;
    try {
      await post(`/printers/${printer.id}/action`, { action: a });
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
      confirmCancel = false;
    }
  }

  async function clearPlate() {
    busy = 'clear';
    try {
      upsertPrinter(await post(`/printers/${printer.id}/clear`));
      toast(t('printers.plate_cleared'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
    }
  }

  async function startJob(job, plateConfirmed = false) {
    if (needsClear && !plateConfirmed) {
      confirmPlate = job;
      return;
    }
    confirmPlate = null;
    busy = `job${job.id}`;
    try {
      upsertJob(await post(`/jobs/${job.id}/start`, { plate_confirmed: plateConfirmed }));
    } catch (e) {
      if (e.code === 'plate_not_clear') confirmPlate = job;
      else toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
    }
  }

  async function removeJob(job) {
    busy = `rm${job.id}`;
    try {
      await post(`/jobs/${job.id}/cancel`);
      upsertJob({ ...job, status: 'cancelled' });
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
    }
  }
</script>

<article class="card" class:offline={status === 'offline'} class:detail>
  {#if !detail && cam && status !== 'offline'}
    <a class="cam-link" href={`#/printer/${printer.id}`} aria-label={printer.name}>
      <Camera printerId={printer.id} {cam} every={active ? 5 : 15} />
    </a>
  {/if}
  <header>
    {#if detail}
      <div class="name">
        <h2><Name name={printer.name} /></h2>
        <span class="model">{modelLabel(printer.model)}</span>
      </div>
    {:else}
      <a class="name" href={`#/printer/${printer.id}`}>
        <h2>
          <Name name={printer.name} lines={1} middle={false} /><Icon
            name="chevron-right"
            size={16}
            stroke={2.4}
            class="name-chev"
          />
        </h2>
        <span class="model">{modelLabel(printer.model)}</span>
      </a>
    {/if}
    <span class="status {status}">
      <span class="dot"></span>{t(`printers.status.${status}`)}
    </span>
    {#if session.user?.is_admin && !detail}
      <button type="button" class="gear" aria-label={t('printers.settings')} onclick={() => onsettings?.(printer)}>
        <Icon name="gear" size={20} />
      </button>
    {/if}
  </header>

  {#if active || status === 'finished' || status === 'error'}
    <div class="job">
      {#if jobTitle}<p class="job-name"><Name name={jobTitle} /></p>{/if}
      {#if stage}<p class="stage" class:err={status === 'error' || !!pauseReport}>{stage}</p>{/if}
      {#if report && (status === 'error' || pauseReport)}
        {#each report.more as m}<p class="stage err more">{m}</p>{/each}
        <div class="report">
          <button type="button" class="what" aria-expanded={whatOpen} onclick={() => (whatOpen = !whatOpen)}>
            <Icon name="bulb" size={16} stroke={2.2} /><span>{t('report.what_to_do')}</span>
            <Icon name="chevron-down" size={14} stroke={2.4} class={whatOpen ? 'what-chev open' : 'what-chev'} />
          </button>
          {#if whatOpen}
            <div class="what-body">
              {#if report.steps.length}
                <ol>
                  {#each report.steps as step}<li>{step}</li>{/each}
                </ol>
              {/if}
              {#if report.wiki}
                <a class="wiki" href={report.wiki} target="_blank" rel="noopener noreferrer">
                  <Icon name="link" size={14} stroke={2.2} />{t('report.wiki')}
                </a>
              {/if}
              {#if report.code}<p class="report-code">{t('report.code', { code: report.code })}</p>{/if}
              {#if report.raw}<p class="report-code">{t('report.original', { raw: report.raw })}</p>{/if}
            </div>
          {/if}
        </div>
      {/if}
      {#if refilling}
        <p class="refill" role="status">
          <Icon name="info" size={16} stroke={2.2} /><span>{refillText(t, s.refill)}</span>
        </p>
      {:else}
        {#each refillsDone as r}<p class="refill done">
            <Icon name="spool" size={15} stroke={2} /><span>{t('printers.refill.done', r)}</span>
          </p>{/each}
      {/if}
      {#if active && pct != null}
        <div class="bar" role="progressbar" aria-valuenow={pct} aria-valuemin="0" aria-valuemax="100">
          <span style:width="{pct}%" class:paused={status === 'paused'}></span>
        </div>
        <div class="meta">
          <span class="pct">{pct} %</span>
          {#if s.remaining}
            <span>{t('printers.remaining', { time: duration(s.remaining) })}</span>
            {#if end}<span>
                · {end.days > 0
                  ? t('printers.done_at_tomorrow', { time: end.time })
                  : t('printers.done_at', { time: end.time })}
              </span>{/if}
          {/if}
          {#if s.layers}<span class="layer">{t('printers.layer', { layer: s.layer ?? 0, layers: s.layers })}</span>{/if}
        </div>
      {/if}
    </div>
  {/if}

  {#if status !== 'offline'}
    <div class="temps">
      {#each temps as x (x.key)}
        <span data-temp={x.key}>
          <small>
            {#if x.color !== undefined}<i class="dot" class:none={!x.color} style:background={x.color}
              ></i>{/if}{x.label}
          </small>{x.text}
        </span>
      {/each}
    </div>

    {#if tools.length}
      <div class="tools">
        {#each tools as tl (tl.index)}
          <button
            type="button"
            class="tool"
            class:empty={tl.empty}
            class:unloaded={tl.loaded === false}
            title={toolTitle(t, tl)}
            aria-label={t('slots.title', { tool: toolLabel(t, tl) })}
            onclick={() => (slotFor = tl)}
          >
            <span
              class="swatch"
              style:background={tl.empty ? 'transparent' : tl.color || 'var(--fill)'}
              style:color={onColor(tl.color)}
            >
              {swatchLabel(tl)}
              <span class="edit" aria-hidden="true"><Icon name="pencil" size={10} stroke={2.6} /></span>
            </span>
            <span class="tool-type" class:unknown={!tl.empty && !tl.type}>
              {tl.empty ? t('printers.empty_tool') : tl.type || '?'}
            </span>
          </button>
        {/each}
      </div>
    {/if}
  {/if}

  {#if active}
    <div class="actions">
      {#if refilling}
        <!-- the printer is busy refilling; pause/resume would only get in the way -->
      {:else if status === 'paused'}
        <Button kind="secondary" size="sm" busy={busy === 'resume'} onclick={() => action('resume')}>
          <Icon name="play" size={15} stroke={2} />{t('printers.resume')}
        </Button>
      {:else}
        <Button kind="gray" size="sm" busy={busy === 'pause'} onclick={() => action('pause')}>
          <Icon name="pause" size={15} stroke={2.2} />{t('printers.pause')}
        </Button>
      {/if}
      {#if objectCount >= 2}
        <Button kind="gray" size="sm" onclick={() => (skipOpen = true)}>
          <Icon name="cube" size={15} stroke={2} />{t('skip.button')}{skippedCount
            ? ` · ${t('skip.queued_n', { n: skippedCount })}`
            : ''}
        </Button>
      {/if}
      <Button kind="danger" size="sm" onclick={() => (confirmCancel = true)}>
        <Icon name="stop" size={14} stroke={2.2} />{t('printers.cancel')}
      </Button>
    </div>
  {/if}

  {#if needsClear}
    <div class="clear">
      <p>{t('printers.plate_clear_hint')}</p>
      <Button kind="primary" size="sm" busy={busy === 'clear'} onclick={clearPlate}>
        <Icon name="check" size={16} stroke={2.4} />{t('printers.plate_clear')}
      </Button>
    </div>
  {/if}
  {#if showRepeat}
    <div class="actions">
      <Button kind="secondary" size="sm" onclick={() => (repeatOpen = true)}>
        <Icon name="refresh" size={15} stroke={2.2} />{t('repeat.button')}
      </Button>
    </div>
  {/if}

  {#if queue.length || failed.length}
    <div class="queue">
      <h3>{t('printers.queue')}</h3>
      {#each [...queue, ...failed] as job (job.id)}
        <div class="qrow">
          <div class="qmain">
            <span class="qname"><Name name={job.name} lines={1} /></span>
            <span class="qsub" class:err={job.status === 'failed'}>
              {#if job.status === 'sending' && job.loading}{loadingText(t, job.loading)}
              {:else if job.status === 'sending'}{t('printers.queue_sending')}
              {:else if job.status === 'uploaded'}{t('printers.queue_uploaded')}
              {:else if job.status === 'failed'}{t('printers.queue_failed')}{job.error
                  ? ` · ${errorText(job.error)}`
                  : ''}
              {:else}#{job.position}{/if}{#if job.options?.skip?.length}
                · {t('skip.queued_n', { n: job.options.skip.length })}{/if}
            </span>
          </div>
          {#if job.status !== 'sending'}
            {#if jobCounts[job.id] >= 2}
              <Button
                kind="gray"
                size="sm"
                onclick={() => {
                  skipJob = job;
                  skipJobOpen = true;
                }}
                aria-label={t('skip.title')}
              >
                <Icon name="cube" size={15} stroke={2} />
              </Button>
            {/if}
            <Button
              kind="secondary"
              size="sm"
              busy={busy === `job${job.id}`}
              disabled={active || status === 'offline'}
              onclick={() => startJob(job)}
            >
              {t('printers.start_next')}
            </Button>
            <button
              type="button"
              class="x"
              aria-label={t('printers.remove')}
              disabled={busy === `rm${job.id}`}
              onclick={() => removeJob(job)}
            >
              <Icon name="close" size={16} stroke={2.2} />
            </button>
          {/if}
        </div>
      {/each}
    </div>
  {/if}
</article>

<SlotFilament printerId={printer.id} bind:tool={slotFor} />
<SkipObjects bind:open={skipOpen} printerId={printer.id} />
<RepeatPrint bind:open={repeatOpen} jobId={lastJob?.id} />
<SkipObjects bind:open={skipJobOpen} job={skipJob} />

<Sheet bind:open={confirmCancel} title={t('printers.cancel')}>
  <p class="sheet-text">{t('printers.cancel_confirm')}</p>
  {#snippet actions()}
    <Button kind="danger" size="lg" full busy={busy === 'cancel'} onclick={() => action('cancel')}>
      {t('printers.cancel_yes')}
    </Button>
  {/snippet}
</Sheet>

<Sheet open={!!confirmPlate} title={t('print.plate_title')} onclose={() => (confirmPlate = null)}>
  <p class="sheet-text">{t('print.plate_text', { name: printer.name, job: jobTitle || '…' })}</p>
  {#snippet actions()}
    <Button size="lg" full onclick={() => startJob(confirmPlate, true)}>{t('print.plate_yes')}</Button>
  {/snippet}
</Sheet>

<style>
  .card {
    background: var(--surface);
    border-radius: var(--r-lg);
    box-shadow: var(--shadow-sm);
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  /* long names never widen the card: children may shrink, text is cut or wraps */
  .card > * {
    min-width: 0;
  }
  .card.offline {
    opacity: 0.75;
  }
  header {
    display: flex;
    align-items: flex-start;
    gap: 10px;
  }
  .name {
    flex: 1;
    min-width: 0;
    color: inherit;
    text-decoration: none;
  }
  a.name h2 {
    display: flex;
    align-items: center;
  }
  .name :global(.name-chev) {
    color: var(--text-3);
    margin-left: 4px;
    vertical-align: -1px;
  }
  .cam-link {
    display: block;
    margin: -4px -6px 0;
  }
  .card.detail {
    box-shadow: none;
    background: var(--surface);
  }
  h2 {
    font-size: 20px;
    font-weight: 700;
    line-height: 1.2;
  }
  .model {
    font-size: 13px;
    color: var(--text-2);
  }
  .status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    font-weight: 600;
    padding: 5px 10px;
    border-radius: 999px;
    background: var(--fill);
    color: var(--text-2);
    white-space: nowrap;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: currentColor;
  }
  .status.idle {
    color: var(--success, #34c759);
    background: color-mix(in srgb, var(--success, #34c759) 14%, transparent);
  }
  .status.printing,
  .status.preparing {
    color: var(--accent);
    background: var(--accent-soft);
  }
  .status.printing .dot {
    animation: pulse 1.6s ease-in-out infinite;
  }
  .status.paused {
    color: #b25f00;
    background: color-mix(in srgb, var(--warning) 22%, transparent);
  }
  .status.finished {
    color: var(--success, #34c759);
    background: color-mix(in srgb, var(--success, #34c759) 14%, transparent);
  }
  .status.error {
    color: var(--danger);
    background: color-mix(in srgb, var(--danger) 12%, transparent);
  }
  @keyframes pulse {
    50% {
      opacity: 0.35;
    }
  }
  .gear {
    border: 0;
    background: none;
    color: var(--text-2);
    padding: 4px;
    margin: -2px -6px 0 0;
  }
  .job-name {
    font-weight: 600;
    font-size: 16px;
  }
  .stage {
    font-size: 14px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .stage.err {
    color: var(--danger);
  }
  .stage.more {
    margin-top: 2px;
  }
  .report {
    margin-top: 8px;
  }
  .what {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 36px;
    padding: 6px 12px;
    border: 0;
    border-radius: 18px;
    background: var(--fill);
    color: var(--text);
    font: inherit;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
  }
  .what :global(.what-chev) {
    color: var(--text-2);
    transition: transform 0.2s var(--ease);
  }
  .what :global(.what-chev.open) {
    transform: rotate(180deg);
  }
  .what-body {
    margin-top: 8px;
    padding: 10px 12px;
    border-radius: 12px;
    background: var(--fill);
    font-size: 14px;
    line-height: 1.4;
    overflow-wrap: anywhere;
  }
  .what-body ol {
    margin: 0;
    padding-left: 20px;
  }
  .what-body li + li {
    margin-top: 4px;
  }
  .wiki {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-top: 8px;
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }
  .report-code {
    margin-top: 6px;
    color: var(--text-3);
    font-size: 12px;
  }
  .refill {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    margin-top: 8px;
    padding: 10px 12px;
    border-radius: 12px;
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    font-size: 14px;
    line-height: 1.35;
    overflow-wrap: anywhere;
  }
  .refill :global(svg) {
    flex: none;
    margin-top: 1px;
    color: var(--accent);
  }
  .refill.done {
    padding: 0;
    background: none;
    color: var(--text-2);
  }
  .refill.done :global(svg) {
    color: var(--text-2);
  }
  .bar {
    margin-top: 10px;
    height: 8px;
    border-radius: 4px;
    background: var(--fill);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    border-radius: 4px;
    background: var(--accent);
    transition: width 0.6s var(--ease);
  }
  .bar span.paused {
    background: var(--warning);
  }
  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 6px;
    margin-top: 6px;
    font-size: 13px;
    color: var(--text-2);
  }
  .pct {
    font-weight: 700;
    color: var(--text);
    font-variant-numeric: tabular-nums;
  }
  .layer {
    margin-left: auto;
  }
  .temps {
    display: flex;
    gap: 18px;
    font-variant-numeric: tabular-nums;
    font-size: 15px;
    font-weight: 500;
  }
  .temps span {
    display: flex;
    flex-direction: column;
  }
  .temps small {
    display: flex;
    align-items: center;
    gap: 5px;
    font-size: 12px;
    font-weight: 500;
    color: var(--text-2);
  }
  .temps .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
  .temps .dot.none {
    background: transparent;
  }
  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
  .tool {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    min-width: 44px;
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  .swatch {
    position: relative;
    display: grid;
    place-items: center;
    width: 34px;
    height: 34px;
    border-radius: 50%;
    font-size: 11px;
    font-weight: 700;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 14%, transparent);
  }
  .tool.empty .swatch {
    color: var(--text-3) !important;
    box-shadow: inset 0 0 0 1.5px var(--separator);
    background: repeating-linear-gradient(45deg, transparent 0 4px, var(--fill) 4px 6px) !important;
  }
  .tool.unloaded .swatch {
    opacity: 0.45;
  }
  .edit {
    position: absolute;
    right: -4px;
    bottom: -4px;
    display: grid;
    place-items: center;
    width: 17px;
    height: 17px;
    border-radius: 50%;
    background: var(--surface);
    color: var(--accent);
    box-shadow: 0 0 0 1px var(--separator);
  }
  .tool-type.unknown {
    color: var(--accent);
  }
  .tool-type {
    font-size: 11px;
    color: var(--text-2);
    max-width: 60px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .actions {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .clear {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 12px;
    border-radius: var(--r);
    background: var(--accent-soft);
  }
  .clear p {
    flex: 1;
    min-width: 0;
    font-size: 14px;
  }
  .queue h3 {
    font-size: 13px;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    color: var(--text-2);
    margin-bottom: 4px;
  }
  .qrow {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 0;
    border-top: 0.5px solid var(--separator);
  }
  .qmain {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
  }
  .qname {
    font-weight: 500;
  }
  .qsub {
    font-size: 13px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .qsub.err {
    color: var(--danger);
  }
  .x {
    border: 0;
    background: none;
    color: var(--text-3);
    padding: 6px;
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
  }
</style>
