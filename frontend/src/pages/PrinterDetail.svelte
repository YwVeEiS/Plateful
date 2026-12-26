<script>
  // Printer detail: large camera, state, controls (light, speed, temperatures, fans, filament),
  // "Expert" with axes, console and macros, plus the history.
  import Page from '../components/Page.svelte';
  import Camera from '../components/Camera.svelte';
  import PrinterCard from '../components/PrinterCard.svelte';
  import PrinterSettings from '../components/PrinterSettings.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import Switch from '../components/Switch.svelte';
  import Segmented from '../components/Segmented.svelte';
  import Sheet from '../components/Sheet.svelte';
  import Button from '../components/Button.svelte';
  import Icon from '../components/Icon.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Timelapses from '../components/Timelapses.svelte';
  import DetectSettings from '../components/DetectSettings.svelte';
  import DetectAlert from '../components/DetectAlert.svelte';
  import SwapCard from '../components/SwapCard.svelte';
  import RepeatPrint from '../components/RepeatPrint.svelte';
  import RateCard from '../components/troubleshoot/RateCard.svelte';
  import MaintenanceCard from '../components/MaintenanceCard.svelte';
  import FirstLayerSheet from '../components/FirstLayerSheet.svelte';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { get, post, put } from '../lib/api.js';
  import { spoolStore, loadSpools, spoolById, spoolTitle, grams } from '../lib/spools.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { store, startPrinters, printerById, onColor } from '../lib/printers.svelte.js';
  import { every } from '../lib/every.js';
  import {
    statusOf,
    controls,
    usableTools,
    toolLabel,
    swatchLabel,
    toolMaterial,
    toolDetails,
    assignChoices as choicesFor,
    heaterRows,
    tempPresets,
    fanLabel,
    cameraOptions,
    pickCamera,
    printerHistory,
    rateJob as recentJob,
  } from '../lib/printer.js';

  let { printerId } = $props();

  startPrinters();

  const printer = $derived(printerById(printerId));
  const s = $derived(printer?.state ?? {});
  const status = $derived(statusOf(s).status);
  const busy = $derived(statusOf(s).busy);
  const online = $derived(statusOf(s).online);
  // what this printer offers (capabilities from the backend, lib/printer.js): e.g. PrusaLink only status and
  // print control, Anycubic LAN Mode temperatures, light, speed and fans
  const can = $derived(controls(printer));
  const cams = $derived(printer?.cameras ?? []);
  const history = $derived(printerHistory(store.jobs, printerId));
  // last print, if it ran and ended in the last 7 days: "How did it turn out?" / "Something went wrong?"
  const rateJob = $derived(recentJob(history));

  let cam = $state(null);
  let showLapses = $state(false);
  let assignFor = $state(null); // tool a spool is being assigned to
  let assigning = $state(false);

  loadSpools();

  const assignChoices = $derived(choicesFor(spoolStore.spools, assignFor));

  async function assign(spoolId) {
    assigning = true;
    try {
      await put('/spools/assign', { printer_id: printerId, tool: assignFor.index, spool_id: spoolId });
      assignFor = null;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      assigning = false;
    }
  }

  function spoolLeft(tl) {
    const sp = spoolById(tl.spool_id);
    return sp?.remaining_weight != null ? t('spools.left', { g: grams(sp.remaining_weight) }) : '';
  }
  $effect(() => {
    cam = pickCamera(cams, cam);
  });

  let editing = $state(null);
  let pending = $state('');
  let expert = $state(false);
  let repeatJob = $state(null); // job for "Print again"
  let repeatOpen = $state(false);
  $effect(() => {
    if (repeatJob) repeatOpen = true;
  });
  $effect(() => {
    if (!repeatOpen) repeatJob = null;
  });
  let tempSheet = $state(null); // {heater, index, label, target}
  let tempValue = $state('');
  let confirm = $state(null); // {title, text, run}
  let step = $state(10);
  let macros = $state(null);
  let macroFilter = $state('');
  const shownMacros = $derived(
    (macros ?? []).filter(
      (m) =>
        !macroFilter ||
        m.name.toLowerCase().includes(macroFilter.toLowerCase()) ||
        m.description.toLowerCase().includes(macroFilter.toLowerCase()),
    ),
  );
  let lines = $state([]);
  let gcode = $state('');
  let consoleEl = $state();

  async function control(kind, args = {}, key = kind) {
    pending = key;
    try {
      await post(`/printers/${printerId}/control`, { kind, args });
      return true;
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
      return false;
    } finally {
      pending = '';
    }
  }

  // Temperaturen
  function openTemp(heater, index, label, cur) {
    tempSheet = { heater, index, label };
    tempValue = cur?.target ? String(cur.target) : '';
  }
  async function setTemp(v) {
    const target = Number(v);
    if (!Number.isFinite(target)) return;
    if (await control('temp', { heater: tempSheet.heater, index: tempSheet.index, target }, 'temp')) tempSheet = null;
  }
  const presets = $derived(tempPresets(t, tempSheet?.heater));

  // fans: send only on release
  const fanNames = $derived(Object.keys(s.fans ?? {}));

  // console and macros (only some printers answer, can.consoleLog)
  async function loadConsole() {
    try {
      lines = (await get(`/printers/${printerId}/console`)).lines.slice(-120);
      requestAnimationFrame(() => consoleEl && (consoleEl.scrollTop = consoleEl.scrollHeight));
    } catch {
      /* egal */
    }
  }
  async function loadMacros() {
    try {
      macros = (await get(`/printers/${printerId}/macros`)).macros;
    } catch {
      macros = [];
    }
  }
  $effect(() => {
    if (!expert || !printer) return;
    if (macros === null && can.macros) loadMacros();
    if (!can.consoleLog) return;
    return every(loadConsole, 3000);
  });

  async function sendGcode(e) {
    e?.preventDefault();
    const script = gcode.trim();
    if (!script) return;
    if (await control('gcode', { script }, 'gcode')) {
      gcode = '';
      if (can.consoleLog) setTimeout(loadConsole, 400);
      else toast(t('detail.sent'));
    }
  }

  function runMacro(m) {
    confirm = {
      title: m.name,
      text: m.description || t('detail.macro_confirm'),
      run: () => control('macro', { name: m.name }, `macro-${m.name}`),
    };
  }

  function filament(action, tool) {
    const label = toolLabel(t, tool);
    confirm = {
      title: action === 'load' ? t('detail.load') : t('detail.unload'),
      text: t(action === 'load' ? 'detail.load_confirm' : 'detail.unload_confirm', { tool: label ?? '' }),
      run: () => control('filament', { action, tool: tool?.index ?? 0 }, `fil-${action}-${tool?.index}`),
    };
  }

  async function doConfirm() {
    const c = confirm;
    confirm = null;
    await c.run();
  }

  const speedOpts = $derived(can.speeds.map((v) => ({ value: v, label: t(`detail.speed_${v}`) })));
  const toolsForFilament = $derived(usableTools(s.tools));
</script>

<Page title={printer?.name ?? t('printers.title')} backTo="/" backLabel={t('printers.title')} wide>
  {#snippet actions()}
    {#if session.user?.is_admin && printer}
      <Button kind="plain" size="sm" onclick={() => (editing = printer)} aria-label={t('printers.settings')}>
        <Icon name="gear" size={20} />
      </Button>
    {/if}
  {/snippet}

  {#if !store.loaded}
    <div class="loading"><span class="spin"></span></div>
  {:else if !printer}
    <EmptyState icon="printer" title={t('errors.printer_not_found')} />
  {:else}
    <div class="layout">
      <div class="left">
        {#if busy}
          <!-- hit of the failure detection: frame, "false alarm – resume", "cancel" -->
          <DetectAlert {printerId} {status} />
          <!-- spool swap during the print (more colours than slots): swap now / "Swapped" -->
          <SwapCard {printerId} />
          <!-- first layer (B7): switch per print, then the frame after layer 1 -->
          <FirstLayerSheet {printerId} {status} />
        {/if}
        {#if cams.length && online}
          {#key cam}
            {#if cam}<Camera {printerId} {cam} live />{/if}
          {/key}
          {#if cams.length > 1}
            <div class="cam-switch">
              <Segmented options={cameraOptions(t, cams)} bind:value={cam} />
            </div>
          {/if}
        {/if}
        <PrinterCard {printer} detail />
      </div>

      <div class="right">
        {#if can.experimental === 'anycubic'}
          <p class="experimental">{t('anycubic.experimental')}</p>
        {:else if can.experimental === 'qidi'}
          <p class="experimental">{t('qidi.experimental')} {t('qidi.mapping_note')}</p>
        {/if}
        {#if online && !busy && can.jog}
          <!-- Move axes: always open, at the very top; hidden during a print -->
          <List header={t('detail.axes')}>
            <div class="pad axes">
              <div class="jog">
                <span></span>
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'y', dist: step }, 'move')}
                  aria-label="Y+"
                >
                  <Icon name="arrow_up" size={18} stroke={2.2} /><small>Y</small>
                </button>
                <span></span>
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'x', dist: -step }, 'move')}
                  aria-label="X-"
                >
                  <Icon name="arrow_left" size={18} stroke={2.2} /><small>X</small>
                </button>
                <button
                  type="button"
                  class="home"
                  disabled={pending === 'home'}
                  onclick={() => control('home')}
                  aria-label={t('detail.home')}
                >
                  <Icon name="home" size={20} stroke={2} />
                </button>
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'x', dist: step }, 'move')}
                  aria-label="X+"
                >
                  <Icon name="arrow_right" size={18} stroke={2.2} /><small>X</small>
                </button>
                <span></span>
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'y', dist: -step }, 'move')}
                  aria-label="Y-"
                >
                  <Icon name="arrow_down" size={18} stroke={2.2} /><small>Y</small>
                </button>
                <span></span>
              </div>
              <div class="zcol">
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'z', dist: step / 10 }, 'move')}
                  aria-label="Z+"
                >
                  <Icon name="arrow_up" size={18} stroke={2.2} /><small>Z</small>
                </button>
                <button
                  type="button"
                  onclick={() => control('move', { axis: 'z', dist: -step / 10 }, 'move')}
                  aria-label="Z-"
                >
                  <Icon name="arrow_down" size={18} stroke={2.2} /><small>Z</small>
                </button>
              </div>
            </div>
            <div class="pad">
              <Segmented
                options={[
                  { value: 1, label: '1 mm' },
                  { value: 10, label: '10 mm' },
                  { value: 50, label: '50 mm' },
                ]}
                bind:value={step}
                label={t('detail.step')}
              />
              <p class="hint">{t('detail.z_hint')}</p>
            </div>
          </List>
        {/if}

        {#if online}
          <List header={t('detail.control')}>
            {#if s.light != null}
              <Row icon="bulb" tint="#ffcc00" title={t('detail.light')}>
                {#snippet trailing()}
                  <Switch
                    checked={s.light}
                    label={t('detail.light')}
                    disabled={pending === 'light'}
                    onchange={(v) => control('light', { on: v })}
                  />
                {/snippet}
              </Row>
            {/if}
            {#each heaterRows(t, s) as h (`${h.heater}${h.index}`)}
              <Row
                icon="thermo"
                tint={h.heater === 'bed' ? '#ff9500' : '#ff6b35'}
                title={h.label}
                value={h.value}
                onclick={can.temps ? () => openTemp(h.heater, h.index, h.label, h.temp) : undefined}
                chevron={can.temps}
              />
            {/each}
          </List>

          {#if busy && s.speed && speedOpts.length}
            <List header={t('detail.speed')}>
              <div class="pad">
                <Segmented
                  options={speedOpts}
                  value={s.speed}
                  label={t('detail.speed')}
                  onchange={(v) => control('speed', { level: v })}
                />
              </div>
            </List>
          {/if}

          {#if fanNames.length && can.fans}
            <List header={t('detail.fans')}>
              {#each fanNames as f (f)}
                <div class="fan">
                  <span class="fan-name"><Icon name="fan" size={18} />{fanLabel(t, f)}</span>
                  <input
                    type="range"
                    min="0"
                    max="100"
                    step="5"
                    value={Math.round((s.fans[f] ?? 0) * 100)}
                    onchange={(e) =>
                      control('fan', { name: f, speed: Number(e.currentTarget.value) / 100 }, `fan-${f}`)}
                    aria-label={fanLabel(t, f)}
                  />
                  <span class="fan-val">{Math.round((s.fans[f] ?? 0) * 100)} %</span>
                </div>
              {/each}
            </List>
          {/if}

          {#if !busy && toolsForFilament.length}
            <List
              header={t('detail.filament')}
              footer={can.unloadCurrent ? t('detail.filament_hint_bambu') : t('detail.filament_hint')}
            >
              {#each toolsForFilament as tl (tl.index)}
                <Row>
                  <span class="tool-row">
                    <span
                      class="sw"
                      style:background={tl.empty ? 'transparent' : tl.color || 'var(--fill)'}
                      style:color={onColor(tl.color)}
                    >
                      {swatchLabel(tl)}
                    </span>
                    <span class="tool-text">
                      <span>{toolMaterial(t, tl)}</span>
                      <small>{toolDetails(t, tl, spoolLeft(tl))}</small>
                    </span>
                  </span>
                  {#snippet trailing()}
                    {#if !tl.empty && spoolStore.configured && !tl.uuid && !tl.card_uid}
                      <Button kind="gray" size="sm" onclick={() => (assignFor = tl)}>{t('spools.assign')}</Button>
                    {/if}
                    {#if !tl.empty && can.load}
                      <Button
                        kind="secondary"
                        size="sm"
                        busy={pending === `fil-load-${tl.index}`}
                        onclick={() => filament('load', tl)}
                      >
                        {t('detail.load')}
                      </Button>
                    {/if}
                    {#if can.unloadSlot && !tl.empty}
                      <Button
                        kind="gray"
                        size="sm"
                        busy={pending === `fil-unload-${tl.index}`}
                        onclick={() => filament('unload', tl)}
                      >
                        {t('detail.unload')}
                      </Button>
                    {/if}
                  {/snippet}
                </Row>
              {/each}
              {#if can.unloadCurrent}
                <Row title={t('detail.unload_current')} onclick={() => filament('unload', null)} />
              {/if}
            </List>
          {/if}

          {#if can.expert}
            <List>
              <Row
                icon="terminal"
                tint="#8e8e93"
                title={t('detail.expert')}
                onclick={() => (expert = !expert)}
                chevron={!expert}
              />
            </List>
          {/if}

          {#if expert && can.expert && can.console}
            <List header={t('detail.console')} footer={can.consoleLog ? '' : t('detail.console_bambu')}>
              {#if can.consoleLog}
                <div class="console" bind:this={consoleEl}>
                  {#each lines as l, i (i)}
                    <div class:cmd={l.type === 'command'} class:err={/^!!|error/i.test(l.text)}>
                      {l.type === 'command' ? '› ' : ''}{l.text}
                    </div>
                  {:else}
                    <div class="muted">…</div>
                  {/each}
                </div>
              {/if}
              <form class="gcode" onsubmit={sendGcode}>
                <input
                  bind:value={gcode}
                  placeholder="G28, M104 S200 …"
                  autocapitalize="off"
                  autocomplete="off"
                  spellcheck="false"
                  aria-label={t('detail.console')}
                />
                <Button type="submit" size="sm" busy={pending === 'gcode'} disabled={!gcode.trim()}>
                  {t('detail.send')}
                </Button>
              </form>
            </List>
          {/if}
          {#if expert && can.macros}
            <List header={t('detail.macros')}>
              {#if macros === null}
                <Row title={t('common.loading')} />
              {:else if !macros.length}
                <Row title={t('detail.no_macros')} />
              {/if}
              {#if (macros?.length ?? 0) > 8}
                <div class="filter">
                  <input
                    bind:value={macroFilter}
                    placeholder={t('detail.macro_filter')}
                    aria-label={t('detail.macro_filter')}
                    autocapitalize="off"
                    spellcheck="false"
                  />
                </div>
              {/if}
              {#each shownMacros as m (m.name)}
                <Row onclick={() => runMacro(m)} disabled={pending === `macro-${m.name}`}>
                  <span class="macro">
                    <span class="mname">{m.name}</span>{#if m.description}<small>{m.description}</small>{/if}
                  </span>
                </Row>
              {/each}
            </List>
          {/if}
        {/if}

        {#if can.timelapses}
          <List>
            <Row
              icon="camera"
              tint="#ff2d55"
              title={t('timelapse.title')}
              onclick={() => (showLapses = true)}
              chevron
            />
          </List>
        {/if}

        {#if printer.cameras?.length}
          <DetectSettings {printerId} />
        {/if}

        <RateCard job={busy ? null : rateJob} />

        <MaintenanceCard {printerId} {busy} />

        {#if history.length}
          <List header={t('detail.history')}>
            {#each history as j (j.id)}
              <Row
                title={j.name}
                subtitle={`${formatDate(j.finished_at || j.created_at, { time: true })} · ${t(`detail.job_${j.status}`)}`}
              >
                {#snippet trailing()}
                  {#if j.started_at}
                    <Button kind="gray" size="sm" onclick={() => (repeatJob = j.id)} aria-label={t('repeat.title')}>
                      <Icon name="refresh" size={15} stroke={2.2} />
                    </Button>
                  {/if}
                {/snippet}
              </Row>
            {/each}
            <Row icon="gauge" tint="#af52de" title={t('more.stats')} href={`#/more/stats?printer=${printerId}`} />
          </List>
        {/if}
      </div>
    </div>
  {/if}
</Page>

<RepeatPrint bind:open={repeatOpen} jobId={repeatJob} />

<Sheet
  open={!!assignFor}
  title={assignFor
    ? t('spools.assign_title', { tool: assignFor.label === 'ext' ? t('printers.external') : assignFor.label })
    : ''}
  onclose={() => (assignFor = null)}
>
  {#if assignFor}
    {#if assignChoices.match.length}
      <List header={t('spools.assign_match', { material: assignFor.type || '?' })}>
        {#each assignChoices.match as sp (sp.id)}
          <Row
            title={spoolTitle(sp)}
            subtitle={[sp.material, sp.location].filter(Boolean).join(' · ')}
            value={grams(sp.remaining_weight)}
            onclick={() => assign(sp.id)}
            disabled={assigning}
            chevron={false}
          />
        {/each}
      </List>
    {/if}
    {#if assignChoices.other.length}
      <List header={t('spools.assign_other')}>
        {#each assignChoices.other as sp (sp.id)}
          <Row
            title={spoolTitle(sp)}
            subtitle={[sp.material, sp.location].filter(Boolean).join(' · ')}
            value={grams(sp.remaining_weight)}
            onclick={() => assign(sp.id)}
            disabled={assigning}
            chevron={false}
          />
        {/each}
      </List>
    {/if}
    <List footer={t('spools.assign_footer')}>
      <Row title={t('spools.assign_none')} onclick={() => assign(null)} disabled={assigning} chevron={false} />
    </List>
  {/if}
</Sheet>

<Sheet open={!!tempSheet} title={tempSheet?.label ?? ''} onclose={() => (tempSheet = null)}>
  <div class="presets">
    {#each presets as p (p.label)}
      <Button
        kind="secondary"
        busy={pending === 'temp' && Number(tempValue) === p.v}
        onclick={() => ((tempValue = String(p.v)), setTemp(p.v))}
      >
        {p.label}{p.v ? ` · ${p.v}°` : ''}
      </Button>
    {/each}
  </div>
  <form class="temp-form" onsubmit={(e) => (e.preventDefault(), setTemp(tempValue))}>
    <input type="number" inputmode="numeric" min="0" max="320" bind:value={tempValue} aria-label={t('detail.target')} />
    <span>°C</span>
    <Button type="submit" busy={pending === 'temp'}>{t('detail.set')}</Button>
  </form>
</Sheet>

<Sheet open={!!confirm} title={confirm?.title ?? ''} onclose={() => (confirm = null)}>
  <p class="sheet-text">{confirm?.text}</p>
  {#snippet actions()}
    <Button size="lg" full onclick={doConfirm}>{t('detail.run')}</Button>
  {/snippet}
</Sheet>

{#if session.user?.is_admin}
  <PrinterSettings bind:printer={editing} />
{/if}

<Timelapses {printerId} bind:open={showLapses} />

<style>
  .experimental {
    margin: 0 0 12px;
    padding: 10px 12px;
    border-radius: 10px;
    background: var(--fill);
    color: var(--text-2);
    font-size: 13px;
  }

  .layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 20px;
  }
  .left {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  @media (min-width: 900px) {
    .layout {
      grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
      align-items: start;
    }
    .left {
      position: sticky;
      top: 64px;
    }
  }
  /* ultrawide: right side in two columns */
  @media (min-width: 1900px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(780px, 960px);
    }
    .right {
      columns: 2;
      column-gap: 24px;
    }
    .right > :global(*) {
      break-inside: avoid;
    }
  }
  .cam-switch {
    max-width: 360px;
  }
  .pad {
    padding: 12px 16px;
  }
  .fan {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 16px;
  }
  .fan + .fan {
    border-top: 0.5px solid var(--separator);
  }
  .fan-name {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 96px;
    flex: none;
  }
  .fan input {
    flex: 1;
    min-width: 0;
    accent-color: var(--accent);
  }
  .filter {
    padding: 10px 12px;
    border-bottom: 0.5px solid var(--separator);
  }
  .filter input {
    width: 100%;
    height: 36px;
    padding: 0 12px;
    border: 0;
    border-radius: 10px;
    background: var(--fill);
    font-size: 15px;
  }
  .macro {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .mname {
    font-family: var(--mono);
    font-size: 14px;
    overflow-wrap: anywhere;
  }
  .macro small {
    font-size: 12px;
    color: var(--text-2);
  }
  .fan-val {
    width: 48px;
    flex: none;
    white-space: nowrap;
    text-align: right;
    font-variant-numeric: tabular-nums;
    color: var(--text-2);
    font-size: 14px;
  }
  .tool-row {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .tool-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  /* long filament names: one line each, cut with … (full text in the slot sheet) */
  .tool-text > * {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tool-text small {
    color: var(--text-2);
    font-size: 13px;
  }
  .sw {
    width: 30px;
    height: 30px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 700;
    flex: none;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .axes {
    display: flex;
    justify-content: center;
    gap: 24px;
  }
  .jog {
    display: grid;
    grid-template-columns: repeat(3, 52px);
    grid-template-rows: repeat(3, 52px);
    gap: 6px;
  }
  .zcol {
    display: grid;
    grid-template-rows: repeat(2, 52px);
    gap: 6px;
    align-content: center;
  }
  .jog button,
  .zcol button {
    width: 52px;
    height: 52px;
    border: 0;
    border-radius: 12px;
    background: var(--fill);
    color: var(--text);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 1px;
  }
  .jog button small,
  .zcol button small {
    font-size: 10px;
    font-weight: 700;
    color: var(--text-2);
  }
  .jog .home {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .jog button:disabled,
  .zcol button:disabled {
    opacity: 0.4;
  }
  .jog button:active:not(:disabled),
  .zcol button:active:not(:disabled) {
    transform: scale(0.95);
  }
  .hint {
    font-size: 12px;
    color: var(--text-2);
    margin-top: 6px;
  }
  .console {
    max-height: 260px;
    overflow: auto;
    padding: 10px 14px;
    font-family: var(--mono);
    font-size: 12px;
    line-height: 1.45;
    background: color-mix(in srgb, var(--fill) 60%, transparent);
    white-space: pre-wrap;
    word-break: break-word;
  }
  .console .cmd {
    color: var(--accent);
  }
  .console .err {
    color: var(--danger);
  }
  .console .muted {
    color: var(--text-3);
  }
  .gcode {
    display: flex;
    gap: 8px;
    padding: 10px 12px;
  }
  .gcode input {
    flex: 1;
    min-width: 0;
    height: 36px;
    padding: 0 12px;
    border: 0;
    border-radius: 10px;
    background: var(--fill);
    font-family: var(--mono);
    font-size: 14px;
  }
  .presets {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 8px;
    margin-bottom: 16px;
  }
  .temp-form {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .temp-form input {
    flex: 1;
    height: 48px;
    padding: 0 14px;
    border-radius: var(--r);
    border: 0;
    box-shadow: inset 0 0 0 1px var(--separator);
    background: var(--surface);
    font-size: 20px;
    font-variant-numeric: tabular-nums;
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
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
</style>
