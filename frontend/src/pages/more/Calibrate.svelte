<script>
  // Guided calibration (feature 3), More → Calibrate and "Calibrate" in the slot sheet (?printer=&tool=).
  // 1. printer and slot, 2. pick a test (temperature → flow → pressure advance → retraction → max volumetric
  // speed → overhangs and bridges → fit → shrinkage), 3. the test itself (CalibRun:
  // slice, print, evaluate, apply). Backend: calibration.py. The value goes into the slot's own filament profile.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Button from '../../components/Button.svelte';
  import Switch from '../../components/Switch.svelte';
  import EmptyState from '../../components/EmptyState.svelte';
  import Icon from '../../components/Icon.svelte';
  import CalibRun from '../../components/calib/CalibRun.svelte';
  import { get, post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { route, go } from '../../lib/router.svelte.js';
  import { store, loadPrinters } from '../../lib/printers.svelte.js';
  import { formatValue, RANGE_INPUT, clearance } from '../../lib/calib.js';

  let { calibId = null } = $props();

  // values shown under "Now" (one per test)
  const NOW = [
    'nozzle_temperature',
    'filament_flow_ratio',
    'pressure_advance',
    'filament_retraction_length',
    'filament_max_volumetric_speed',
    'filament_shrink',
  ];
  // shrinkage matters for these (ABS, ASA, PA, PC …); PLA and PETG hardly shrink
  const LOW_SHRINK = ['PLA', 'PETG', 'TPU'];

  if (!store.loaded) loadPrinters();

  // svelte-ignore state_referenced_locally
  let printerId = $state(route.query.printer ? Number(route.query.printer) : null);
  // svelte-ignore state_referenced_locally
  let tool = $state(route.query.tool != null ? Number(route.query.tool) : null);
  let info = $state(null);
  let error = $state('');
  let open = $state([]);
  let expanded = $state(null); // test whose "More" is open
  let adjust = $state({}); // kind → params
  let starting = $state(null);

  const printers = $derived(store.printers);
  const printer = $derived(printers.find((p) => p.id === printerId) ?? null);
  const tools = $derived((printer?.state?.tools ?? []).filter((x) => x.index != null));

  // first printer and first loaded slot when nothing was handed over
  $effect(() => {
    if (calibId) return;
    if (printerId == null && printers.length) printerId = printers[0].id;
    if (printer && (tool == null || !tools.some((x) => x.index === tool))) {
      tool = (tools.find((x) => !x.empty) ?? tools[0])?.index ?? null;
    }
  });

  let seq = 0;
  $effect(() => {
    if (calibId || printerId == null || tool == null) return;
    const my = ++seq;
    const p = printerId;
    const n = tool;
    info = null;
    error = '';
    get(`/calibrations/tests?printer_id=${p}&tool=${n}`)
      .then((r) => {
        if (my !== seq) return;
        info = r;
        adjust = Object.fromEntries(r.tests.map((x) => [x.kind, { ...x.params }]));
      })
      .catch((e) => my === seq && (error = errorText(e)));
  });

  $effect(() => {
    if (calibId) return;
    get('/calibrations')
      .then((r) => (open = r.calibrations.filter((c) => !['applied', 'discarded'].includes(c.status))))
      .catch(() => (open = []));
  });

  function toolLabel(x) {
    return x.label === 'ext' ? t('printers.external') : `T${x.label}`.replace(/^T(\D)/, '$1');
  }

  async function start(kind) {
    starting = kind;
    error = '';
    try {
      const c = await post('/calibrations', { printer_id: printerId, tool, kind, params: adjust[kind] ?? {} });
      go(`/more/calibrate/${c.id}`);
    } catch (e) {
      error = errorText(e);
    } finally {
      starting = null;
    }
  }

  function done(kind) {
    return info?.latest?.[kind]?.status === 'applied';
  }

  // overhang and bridge limits (K3): "55° · 40 mm"
  function limitsText(l) {
    return l
      ? `${formatValue('overhang_angle', l.overhang_angle)} · ${formatValue('bridge_length', l.bridge_length)}`
      : '–';
  }

  function printerName(id) {
    return printers.find((p) => p.id === id)?.name ?? '';
  }
</script>

{#if calibId}
  {#key calibId}<CalibRun {calibId} />{/key}
{:else}
  <Page title={t('calib.title')} backTo="/more" backLabel={t('nav.more')}>
    <p class="intro">{t('calib.intro')}</p>

    {#if store.loaded && !printers.length}
      <EmptyState icon="printer" title={t('calib.no_printers')} />
    {:else}
      <List header={t('calib.printer')}>
        <div class="chips">
          {#each printers as p (p.id)}
            <button type="button" class="chip" class:on={p.id === printerId} onclick={() => (printerId = p.id)}>
              {p.name}
            </button>
          {/each}
        </div>
      </List>

      {#if tools.length}
        <List header={t('calib.slot')}>
          <div class="chips">
            {#each tools as x (x.index)}
              <button
                type="button"
                class="chip slotchip"
                class:on={x.index === tool}
                disabled={x.empty}
                onclick={() => (tool = x.index)}
              >
                <span class="dot" style:background={x.color || 'var(--fill-2)'}></span>
                <span>{toolLabel(x)} · {x.empty ? t('calib.slot_empty') : x.type || '?'}</span>
              </button>
            {/each}
          </div>
        </List>
      {/if}

      {#if info}
        <List header={t('calib.now')}>
          <Row
            title={t('calib.profile')}
            subtitle={info.profile.own ? `${info.profile.name} · ${t('calib.own')}` : info.profile.name}
          />
          {#each NOW as k (k)}
            <Row title={t(`calib.value.${k}`)}>
              {#snippet trailing()}<span class="val">{formatValue(k, info.values?.[k])}</span>{/snippet}
            </Row>
          {/each}
          <Row title={t('calib.value.xy_hole_compensation')} subtitle={t('calib.fit_now_sub')}>
            {#snippet trailing()}<span class="val">{info.fit ? clearance(info.fit.clearance) : '–'}</span>{/snippet}
          </Row>
          <Row title={t('calib.value.overhang_limits')} subtitle={t('calib.overhang_now_sub')}>
            {#snippet trailing()}<span class="val">{limitsText(info.overhang_limits)}</span>{/snippet}
          </Row>
        </List>

        <List header={t('calib.tests')} footer={t('calib.tests_footer')}>
          {#each info.tests as x, i (x.kind)}
            <div class="test" class:off={!x.available}>
              <div class="head">
                <span class="step" class:done={done(x.kind)}>
                  {#if done(x.kind)}<Icon name="check" size={16} stroke={3} />{:else}{i + 1}{/if}
                </span>
                <div class="text">
                  <p class="name">
                    {t(`calib.kind.${x.kind}`)}
                    {#if x.experimental}<span class="tag">{t('calib.experimental')}</span>{/if}
                    {#if x.optional}<span class="tag opt">{t('calib.optional')}</span>{/if}
                  </p>
                  <p class="sub">{x.available ? t(`calib.explain.${x.kind}`) : t('calib.unavailable')}</p>
                  {#if x.available}
                    <p class="sub small">
                      {t('calib.estimate', { min: x.minutes, g: x.grams })}{done(x.kind)
                        ? ` · ${t('calib.done_once')}`
                        : ''}
                    </p>
                  {/if}
                  {#if x.kind === 'pa' && info.printer.auto_flow}<p class="sub small">{t('calib.x1_pa')}</p>{/if}
                  {#if x.kind === 'retract' && !done('pa')}<p class="sub small">{t('calib.retract_after_pa')}</p>{/if}
                  {#if x.kind === 'overhang' && info.overhang_limits}<p class="sub small">
                      {t('calib.overhang_known', { v: limitsText(info.overhang_limits) })}
                    </p>{/if}
                  {#if x.kind === 'shrink' && LOW_SHRINK.includes(String(info.material)
                        .toUpperCase()
                        .split(/[-\s]/)[0])}<p class="sub small">{t('calib.shrink_pla')}</p>{/if}
                  {#if x.kind === 'fit' && info.fit}<p class="sub small">
                      {t('calib.fit_known', { v: clearance(info.fit.clearance) })}
                    </p>{/if}
                </div>
              </div>
              {#if x.available}
                {#if expanded === x.kind}
                  <div class="adjust">
                    <p class="adj-title">{t('calib.adjust')}</p>
                    {#if x.kind === 'flow'}
                      <label class="line">
                        <span><span>{t('calib.fine')}</span><small>{t('calib.fine_text')}</small></span>
                        <Switch bind:checked={adjust.flow.fine} label={t('calib.fine')} />
                      </label>
                    {:else if x.kind === 'temp'}
                      <label class="line">
                        <span>{t('calib.from')}</span>
                        <input class="num" type="number" step="5" min="170" max="350" bind:value={adjust.temp.start} /> °C
                      </label>
                      <label class="line">
                        <span>{t('calib.to')}</span>
                        <input class="num" type="number" step="5" min="170" max="350" bind:value={adjust.temp.end} /> °C
                      </label>
                    {:else}
                      {@const r = RANGE_INPUT[x.kind] ?? RANGE_INPUT.pa}
                      {#each [['from', 'start'], ['to', 'end'], ['step', 'step']] as [label, key] (key)}
                        <label class="line">
                          <span>{t(`calib.${label}`)}</span>
                          <span class="numwrap">
                            <input
                              class="num"
                              type="number"
                              step={r.step}
                              min="0"
                              bind:value={adjust[x.kind][key]}
                            />{#if r.unit}<small class="unit">{r.unit}</small>{/if}
                          </span>
                        </label>
                      {/each}
                    {/if}
                  </div>
                {/if}
                <div class="actions">
                  {#if Object.keys(x.params ?? {}).length}
                    <Button kind="plain" size="sm" onclick={() => (expanded = expanded === x.kind ? null : x.kind)}>
                      {t('calib.more')}
                    </Button>
                  {/if}
                  <Button
                    size="sm"
                    busy={starting === x.kind}
                    disabled={!!starting || info.tool.empty}
                    onclick={() => start(x.kind)}
                  >
                    {t('calib.start')}
                  </Button>
                </div>
              {/if}
            </div>
          {/each}
        </List>
      {:else if !error && tool != null}
        <p class="hint">{t('common.loading')}</p>
      {/if}

      {#if error}<p class="error" role="alert">{error}</p>{/if}

      {#if open.length}
        <List header={t('calib.open')}>
          {#each open as c (c.id)}
            <Row
              href={`#/more/calibrate/${c.id}`}
              title={`${t(`calib.kind.${c.kind}`)} · ${c.material}`}
              subtitle={`${printerName(c.printer_id)} · T${c.tool + 1}`}
              value={t(`calib.status.${c.status}`)}
            />
          {/each}
        </List>
      {/if}
    {/if}
  </Page>
{/if}

<style>
  .intro {
    margin: 0 0 18px;
    color: var(--text-2);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 12px 16px;
    min-width: 0;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 0;
    border-radius: 999px;
    padding: 6px 12px;
    background: var(--fill);
    color: var(--text);
    font: inherit;
    font-size: 15px;
    cursor: pointer;
    max-width: 100%;
    min-width: 0;
    overflow-wrap: anywhere;
    text-align: left;
  }
  .chip.on {
    background: var(--accent);
    color: var(--on-accent);
  }
  .chip:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
  .val {
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .test {
    padding: 14px 16px;
    border-top: 1px solid var(--separator);
    min-width: 0;
  }
  .test:first-child {
    border-top: 0;
  }
  .test.off {
    opacity: 0.55;
  }
  .head {
    display: flex;
    gap: 12px;
    min-width: 0;
  }
  .step {
    flex: none;
    width: 26px;
    height: 26px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--fill);
    font-weight: 700;
    font-size: 14px;
  }
  .step.done {
    background: var(--success);
    color: var(--on-accent);
  }
  .text {
    min-width: 0;
  }
  .text p {
    margin: 0;
  }
  .name {
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .tag {
    font-size: 12px;
    font-weight: 600;
    color: var(--warning);
    margin-left: 6px;
  }
  .tag.opt {
    color: var(--text-2);
  }
  .numwrap {
    display: flex;
    flex-direction: row !important;
    align-items: center;
    gap: 6px;
    flex: none;
  }
  .unit {
    min-width: 38px;
  }
  .sub {
    color: var(--text-2);
    font-size: 15px;
    margin-top: 2px !important;
  }
  .small {
    font-size: 13px;
  }
  .actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 10px;
  }
  .adjust {
    margin: 12px 0 0 38px;
    display: grid;
    gap: 8px;
  }
  .adj-title {
    margin: 0;
    font-weight: 600;
    font-size: 14px;
  }
  .line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    min-width: 0;
  }
  .line > span {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .line small {
    color: var(--text-2);
  }
  .num {
    width: 96px;
    padding: 6px 8px;
    border: 1px solid var(--separator);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--text);
    font: inherit;
    margin-left: auto;
  }
  .hint {
    color: var(--text-2);
  }
  .error {
    color: var(--danger);
  }
</style>
