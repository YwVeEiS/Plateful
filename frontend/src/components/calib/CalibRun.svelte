<script>
  // One calibration test (feature 3): slice the test plate (with layer preview), print it after "Plate clear?",
  // then tap the best field/band (shrinkage: type in the measured sizes) and apply the value to the slot's own
  // filament profile. Fit (K2) keeps its
  // clearance per printer and material instead, overhangs and bridges (K3) the printer's limits. "Discard" always
  // works.
  // Bambu: the printer's flow calibration is off for this print (it would overwrite pressure advance).
  import Page from '../Page.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Button from '../Button.svelte';
  import Sheet from '../Sheet.svelte';
  import Camera from '../Camera.svelte';
  import LayerView from '../LayerView.svelte';
  import CalibPick from './CalibPick.svelte';
  import CalibMeasure from './CalibMeasure.svelte';
  import { get, post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { go } from '../../lib/router.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { store, loadPrinters, upsertJob, duration, grams } from '../../lib/printers.svelte.js';
  import { formatValue, changes, nextTest, clearance } from '../../lib/calib.js';

  let { calibId } = $props();

  const BED = { snapmaker_u1: 270, bambu_p1s: 256, bambu_x1c: 256 };
  // question and hint when tapping the result, per test
  const PICK = {
    flow: ['calib.pick_flow'],
    pa: ['calib.pick_band', 'calib.pick_pa_hint'],
    temp: ['calib.pick_band', 'calib.pick_temp_hint'],
    retract: ['calib.pick_retract', 'calib.pick_retract_hint'],
    retract_speed: ['calib.pick_retract_speed', 'calib.pick_retract_speed_hint'],
    mvs: ['calib.pick_mvs', 'calib.pick_mvs_hint'],
    fit: ['calib.pick_fit', 'calib.pick_fit_hint'],
    overhang: ['calib.pick_overhang_both', 'calib.pick_overhang_hint'],
    shrink: ['calib.pick_shrink', 'calib.pick_shrink_hint'],
  };

  if (!store.loaded) loadPrinters();

  let c = $state(null);
  let error = $state('');
  let loadError = $state(null);
  let sliceId = $state(null);
  let slicing = $state(false);
  let asking = $state(false);
  let sending = $state(false);
  let evaluating = $state(false);
  let choosing = $state(false);
  let applying = $state(false);
  let tests = $state([]);

  const printer = $derived(c ? (store.printers.find((p) => p.id === c.printer_id) ?? null) : null);
  const tool = $derived(c && printer ? (printer.state?.tools ?? []).find((x) => x.index === c.tool) : null);
  const slice = $derived(sliceId != null ? store.slices[sliceId] : null);
  const result = $derived(slice?.status === 'done' ? slice.result : null);
  const job = $derived(
    c?.slice_id ? store.jobs.filter((j) => j.slice_id === c.slice_id).sort((a, b) => b.id - a.id)[0] : null,
  );
  const progress = $derived(Math.round((printer?.state?.progress ?? 0) * 100));
  const cam = $derived(printer?.cameras?.[0]?.id);
  const closed = $derived(c && ['applied', 'discarded'].includes(c.status));
  const pick = $derived(c && !closed && (c.status === 'printed' || evaluating));
  const bambu = $derived(c?.flavor === 'bambu');
  const title = $derived(c ? `${t(`calib.kind.${c.kind}`)} · ${c.material}` : t('calib.title'));
  const slotText = $derived(
    c
      ? `${printer?.name ?? ''} · ${tool?.label === 'ext' ? t('printers.external') : `T${tool?.label ?? c.tool + 1}`.replace(/^T(\D)/, '$1')}`
      : '',
  );

  async function load() {
    try {
      c = await get(`/calibrations/${calibId}`);
      loadError = null;
      if (c.slice_id && sliceId == null) {
        sliceId = c.slice_id;
        if (!store.slices[c.slice_id]) {
          try {
            store.slices[c.slice_id] = await get(`/slices/${c.slice_id}`);
          } catch {
            sliceId = null; // gone (cleaned up): slice again
          }
        }
        poll(c.slice_id);
      }
      if (c.status === 'prepared' && sliceId == null && !slicing) sliceNow();
      if (!tests.length) {
        get(`/calibrations/tests?printer_id=${c.printer_id}&tool=${c.tool}`)
          .then((r) => (tests = r.tests))
          .catch(() => {});
      }
    } catch (e) {
      loadError = e;
    }
  }
  load();

  // the print moved on (printing, done, failed): fetch the test's state again
  let lastJob = '';
  $effect(() => {
    const key = job ? `${job.id}:${job.status}` : '';
    if (key && key !== lastJob) {
      lastJob = key;
      if (c && !closed) load();
    }
  });

  async function sliceNow() {
    if (!c) return;
    slicing = true;
    error = '';
    try {
      const p = store.printers.find((x) => x.id === c.printer_id);
      const s = await post('/slices', {
        file_id: c.file_id,
        printer_id: c.printer_id,
        plate: 1,
        mapping: [c.tool],
        plate_type: p?.settings?.plate ?? null,
        basic: { quality: 'standard' },
      });
      if (!store.slices[s.id] || store.slices[s.id].status === 'queued') store.slices[s.id] = s;
      sliceId = s.id;
      c.slice_id = s.id;
      poll(s.id);
    } catch (e) {
      error = errorText(e);
    } finally {
      slicing = false;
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

  async function print() {
    sending = true;
    error = '';
    try {
      const j = await post('/jobs', {
        slice_id: sliceId,
        action: 'print',
        plate_confirmed: true,
        options: bambu ? { flow_cali: false } : {},
      });
      upsertJob(j);
      asking = false;
      await load();
    } catch (e) {
      error = errorText(e);
      asking = false;
    } finally {
      sending = false;
    }
  }

  // part 'bridge': the overhang test's bridge (the fin is the choice)
  async function choose(n, part) {
    choosing = true;
    error = '';
    try {
      c = await post(`/calibrations/${calibId}/choice`, part === 'bridge' ? { bridge: n } : { choice: n });
    } catch (e) {
      error = errorText(e);
    } finally {
      choosing = false;
    }
  }

  async function measure(m) {
    choosing = true;
    error = '';
    try {
      c = await post(`/calibrations/${calibId}/measure`, m);
    } catch (e) {
      error = errorText(e);
    } finally {
      choosing = false;
    }
  }

  async function apply() {
    applying = true;
    error = '';
    try {
      const r = await post(`/calibrations/${calibId}/apply`, { suffix: t('calib.suffix') });
      c = r;
    } catch (e) {
      error = errorText(e);
    } finally {
      applying = false;
    }
  }

  async function discard() {
    try {
      c = await post(`/calibrations/${calibId}/discard`);
      toast(t('calib.discarded'));
    } catch (e) {
      error = errorText(e);
    }
  }

  const applied = $derived(c?.applied ?? null);
  // unchanged values (pressure advance was already on) are left out
  const changed = (list) => list.filter((v) => v.old !== v.new);
  const preview = $derived(c?.result ? changed(changes(c.base?.values, c.result)) : []);
  const after = $derived(
    c?.status === 'applied' ? changed(changes(applied?.old ?? c.base?.values, applied?.new ?? c.result)) : [],
  );
  const next = $derived(c ? nextTest(tests, c.kind) : null);
  const fitValue = $derived(c?.kind === 'fit' ? (applied?.new ?? c.result)?.xy_hole_compensation : null);
  const limits = $derived(c?.kind === 'overhang' ? (applied?.new ?? c.result) : null);
  // the fin tapped is steeper than what is kept (at most 65°)
  const capped = $derived.by(() => {
    if (c?.kind !== 'overhang' || !c.choice) return null;
    const f = (c.layout?.fins ?? []).find((x) => x.n === c.choice);
    return f && c.layout?.max_angle && f.angle > c.layout.max_angle
      ? { a: `${f.angle}°`, max: `${c.layout.max_angle}°` }
      : null;
  });
  // what to describe the result with: the "kept per printer and material" tests have no profile name
  const own = $derived(c && ['fit', 'overhang'].includes(c.kind));
</script>

<Page {title} backTo="/more/calibrate" backLabel={t('calib.title')} wide>
  {#if loadError}
    <p class="error" role="alert">{errorText(loadError)}</p>
  {:else if c}
    <p class="slot">
      <span class="dot" style:background={tool?.color || 'var(--fill-2)'}></span>
      <span>{slotText} · {c.base?.name}</span>
    </p>

    {#if c.status === 'applied'}
      {#if c.kind === 'fit'}
        <div class="box ok">
          <p class="big">
            {t('calib.fit_saved', { v: clearance(fitValue), material: c.material, printer: printer?.name ?? '' })}
          </p>
          <p class="sub">{t('calib.fit_use')}</p>
        </div>
      {:else if c.kind === 'overhang'}
        <div class="box ok">
          <p class="big">
            {t('calib.overhang_saved', {
              a: formatValue('overhang_angle', limits?.overhang_angle),
              b: formatValue('bridge_length', limits?.bridge_length),
              material: c.material,
              printer: printer?.name ?? '',
            })}
          </p>
          <p class="sub">{t('calib.overhang_use')}</p>
        </div>
      {:else}
        <div class="box ok">
          <p class="big">
            {t(applied?.created === false ? 'calib.applied_upd' : 'calib.applied_new', { name: applied?.name ?? '' })}
          </p>
        </div>
      {/if}
      {#if after.length}
        <List header={t('calib.old_new')}>
          {#each after as v (v.key)}
            <Row title={t(`calib.value.${v.key}`)}>
              {#snippet trailing()}<span class="val">
                  {formatValue(v.key, v.old)} → <b>{formatValue(v.key, v.new)}</b>
                </span>{/snippet}
            </Row>
          {/each}
        </List>
      {/if}
      <div class="buttons">
        {#if next}
          <Button size="lg" full onclick={() => go(`/more/calibrate?printer=${c.printer_id}&tool=${c.tool}`)}>
            {t('calib.next_test')}: {t(`calib.kind.${next}`)}
          </Button>
        {/if}
        <Button
          kind={next ? 'plain' : 'primary'}
          size="lg"
          full
          onclick={() => go(`/more/calibrate?printer=${c.printer_id}&tool=${c.tool}`)}
        >
          {t('calib.to_list')}
        </Button>
      </div>
    {:else if c.status === 'discarded'}
      <div class="box"><p>{t('calib.discarded')}</p></div>
      <div class="buttons">
        <Button size="lg" full onclick={() => go(`/more/calibrate?printer=${c.printer_id}&tool=${c.tool}`)}>
          {t('calib.to_list')}
        </Button>
      </div>
    {:else if pick}
      <div class="eval">
        <div class="left">
          {#if c.kind === 'shrink'}
            <CalibMeasure calib={c} onmeasure={measure} busy={choosing} disabled={applying} />
          {:else}
            <CalibPick calib={c} choice={c.choice} onpick={choose} disabled={choosing || applying} />
          {/if}
          <!-- fit and shrinkage are evaluated off the printer: no camera -->
          {#if cam && !['fit', 'shrink'].includes(c.kind)}<div class="cam">
              <Camera printerId={printer.id} {cam} every={6} />
            </div>{/if}
        </div>
        <div class="right">
          <p class="lead">{t(PICK[c.kind]?.[0] ?? 'calib.pick_band')}</p>
          {#if PICK[c.kind]?.[1]}<p class="hint">{t(PICK[c.kind][1])}</p>{/if}
          {#if c.kind === 'fit' && c.result}
            <div class="box ok">
              <p class="big">{t('calib.fit_result', { v: clearance(c.result.xy_hole_compensation) })}</p>
            </div>
          {/if}
          {#if c.kind === 'overhang'}
            {#if c.result}
              <div class="box ok">
                <p class="big">
                  {t('calib.overhang_result', {
                    a: formatValue('overhang_angle', c.result.overhang_angle),
                    b: formatValue('bridge_length', c.result.bridge_length),
                  })}
                </p>
                {#if capped}<p class="sub small">{t('calib.overhang_capped', capped)}</p>{/if}
              </div>
            {:else}
              <p class="hint">
                {t(
                  c.choice
                    ? 'calib.pick_bridge'
                    : c.picks?.bridge
                      ? 'calib.pick_overhang'
                      : 'calib.pick_overhang_start',
                )}
              </p>
            {/if}
            <p class="hint small">{t('calib.overhang_warn')}</p>
          {/if}
          {#if preview.length && !own}
            <List header={t('calib.old_new')}>
              {#each preview as v (v.key)}
                <Row title={t(`calib.value.${v.key}`)}>
                  {#snippet trailing()}<span class="val">
                      {formatValue(v.key, v.old)} → <b>{formatValue(v.key, v.new)}</b>
                    </span>{/snippet}
                </Row>
              {/each}
            </List>
          {/if}
          <div class="buttons">
            <Button size="lg" full busy={applying} disabled={!c.choice || !c.result || choosing} onclick={apply}>
              {t(own ? 'calib.fit_save' : 'calib.apply')}
            </Button>
            <Button kind="plain" full onclick={discard}>{t('calib.discard')}</Button>
          </div>
        </div>
      </div>
    {:else}
      <div class="box">
        <p class="lead">{t(`calib.explain.${c.kind}`)}</p>
        {#if result}
          <p class="sub">{t('calib.summary', { time: duration(result.seconds), grams: grams(result.grams_total) })}</p>
        {:else if sliceId != null && !error}
          <p class="sub"><span class="spin"></span>{t('calib.prepare')}</p>
        {/if}
        {#if bambu}<p class="sub small">{t('calib.flow_cali_off')}</p>{/if}
        {#if c.kind === 'mvs'}<p class="sub small">{t('calib.mvs_time')} {t('calib.mvs_warn')}</p>{/if}
        {#if c.kind === 'shrink'}<p class="sub small">{t('calib.shrink_tools')}</p>{/if}
        {#if c.experimental}<p class="sub small warn">{t('calib.experimental_text')}</p>{/if}
      </div>

      {#if c.status === 'printing'}
        <div class="bar"><span style:width={`${progress}%`}></span></div>
        <p class="state">{job?.status === 'sending' ? t('calib.sending') : t('calib.printing', { p: progress })}</p>
        {#if cam}<div class="cam wide"><Camera printerId={printer.id} {cam} live /></div>{/if}
      {:else if result}
        <h3 class="sec">{t('calib.preview')}</h3>
        <div class="layers">
          <LayerView
            {sliceId}
            bed={BED[printer?.model] ?? 256}
            filaments={[{ color: tool?.color || null, type: tool?.type || null, slot: null }]}
          />
        </div>
        {#if job?.status === 'failed' || job?.status === 'cancelled'}<p class="hint">{t('calib.print_failed')}</p>{/if}
      {/if}

      {#if error}<p class="error" role="alert">{error}</p>{/if}

      <div class="buttons">
        {#if c.status !== 'printing'}
          {#if slice && ['failed', 'cancelled'].includes(slice.status)}
            <Button size="lg" full busy={slicing} onclick={sliceNow}>{t('common.retry')}</Button>
          {:else}
            <Button size="lg" full disabled={!result} onclick={() => (asking = true)}>{t('calib.print')}</Button>
          {/if}
        {/if}
        <Button kind="plain" full onclick={() => (evaluating = true)}>{t('calib.evaluate_now')}</Button>
        <Button kind="plain" full onclick={discard}>{t('calib.discard')}</Button>
      </div>
    {/if}
    {#if error && (pick || closed)}<p class="error" role="alert">{error}</p>{/if}
  {/if}
</Page>

<Sheet bind:open={asking} title={t('calib.plate_question')}>
  <p class="sheet-text">{t('calib.plate_question_text')}</p>
  {#snippet actions()}
    <Button size="lg" full busy={sending} onclick={print}>{t('calib.plate_yes')}</Button>
    <Button kind="plain" full onclick={() => (asking = false)}>{t('common.cancel')}</Button>
  {/snippet}
</Sheet>

<style>
  .slot {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0 0 16px;
    color: var(--text-2);
    min-width: 0;
  }
  .slot span:last-child {
    overflow-wrap: anywhere;
    min-width: 0;
  }
  .dot {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
  .box {
    padding: 14px 16px;
    border-radius: var(--r-lg);
    background: var(--fill);
    min-width: 0;
  }
  .box p {
    margin: 0;
  }
  .box.ok {
    background: var(--accent-soft);
    margin-bottom: 20px;
  }
  .big {
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .lead {
    font-weight: 600;
    margin: 0 0 6px;
  }
  .sub {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 6px !important;
    color: var(--text-2);
  }
  .small {
    font-size: 14px;
  }
  .warn {
    color: var(--warning);
  }
  .hint {
    color: var(--text-2);
    font-size: 15px;
  }
  .sec {
    margin: 20px 0 8px;
    font-size: 17px;
  }
  .layers {
    max-width: 720px;
  }
  .eval {
    display: grid;
    gap: 20px;
    min-width: 0;
  }
  @media (min-width: 900px) {
    .eval {
      grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
      align-items: start;
    }
  }
  .left,
  .right {
    min-width: 0;
  }
  .cam {
    margin-top: 12px;
    border-radius: var(--r-lg);
    overflow: hidden;
    max-width: 520px;
  }
  .cam.wide {
    max-width: none;
  }
  .val {
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .val b {
    color: var(--text);
  }
  .buttons {
    display: grid;
    gap: 8px;
    margin-top: 18px;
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
    font-weight: 600;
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
  .error {
    color: var(--danger);
  }
</style>
