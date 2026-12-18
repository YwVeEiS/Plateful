<script>
  // Statistics and history of the prints from Plateful: period, printer, key figures, months, material, history.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import Button from '../../components/Button.svelte';
  import EmptyState from '../../components/EmptyState.svelte';
  import Icon from '../../components/Icon.svelte';
  import Name from '../../components/Name.svelte';
  import Troubleshoot from '../../components/troubleshoot/Troubleshoot.svelte';
  import { get } from '../../lib/api.js';
  import { shortName } from '../../lib/names.js';
  import { t, i18n, errorText, formatDate } from '../../lib/i18n.svelte.js';
  import { route } from '../../lib/router.svelte.js';
  import { store, loadPrinters, duration } from '../../lib/printers.svelte.js';
  import { grams, money } from '../../lib/spools.svelte.js';

  if (!store.loaded) loadPrinters();

  let days = $state('30');
  let printer = $state(route.query.printer || 'all');
  let stats = $state(null);
  let error = $state(null);
  let items = $state([]);
  let more = $state(false);
  let loadingMore = $state(false);
  let noThumb = $state({});
  let trouble = $state(null); // history entry for "Something went wrong?"
  let troubleOpen = $state(false);
  function openTrouble(e, it) {
    e.preventDefault();
    e.stopPropagation();
    trouble = it;
    troubleOpen = true;
  }
  function rated() {
    trouble.rating = 'bad';
    load();
  }

  const periods = [
    { value: '30', label: t('stats.days_30') },
    { value: '365', label: t('stats.days_365') },
    { value: '0', label: t('stats.all') },
  ];
  const printerOptions = $derived([
    { value: 'all', label: t('stats.all_printers') },
    ...store.printers.map((p) => ({ value: String(p.id), label: p.name })),
  ]);

  function qs(extra = {}) {
    const p = new URLSearchParams();
    if (printer !== 'all') p.set('printer_id', printer);
    for (const [k, v] of Object.entries(extra)) p.set(k, v);
    return p.toString();
  }

  let seq = 0;
  async function load() {
    const my = ++seq;
    error = null;
    try {
      const [s, h] = await Promise.all([get(`/stats?${qs({ days })}`), get(`/history?${qs({ limit: 20 })}`)]);
      if (my !== seq) return;
      stats = s;
      items = h.items;
      more = h.more;
    } catch (e) {
      if (my === seq) error = e;
    }
  }

  async function loadMore() {
    if (!items.length) return;
    loadingMore = true;
    try {
      const h = await get(`/history?${qs({ limit: 30, before: items[items.length - 1].id })}`);
      items = [...items, ...h.items];
      more = h.more;
    } catch (e) {
      error = e;
    } finally {
      loadingMore = false;
    }
  }

  $effect(() => {
    days;
    printer;
    load();
  });

  const cur = $derived(stats?.currency || 'EUR');
  const tot = $derived(stats?.totals);
  const maxMonth = $derived(Math.max(0.01, ...(stats?.months ?? []).map((m) => m.cost_total ?? m.cost)));
  const maxMat = $derived(Math.max(1, ...(stats?.materials ?? []).map((m) => m.grams)));

  function hours(sec) {
    if (!sec) return '0 h';
    const h = sec / 3600;
    return h < 10 ? `${h.toFixed(1).replace('.', ',')} h` : `${Math.round(h)} h`;
  }

  const locale = $derived(i18n.lang === 'de' ? 'de-DE' : 'en-GB');
  function kwh(v) {
    return t('stats.kwh', { kwh: (v || 0).toLocaleString(locale, { maximumFractionDigits: v < 10 ? 2 : 1 }) });
  }
  function rate(r) {
    return r == null ? '–' : `${Math.round(r * 100)} %`;
  }
  // "0,84 € (0,61 € Filament + 0,23 € Strom)"; without electricity only the filament cost
  function costText(x) {
    if (!x.energy_cost) return money(x.cost, cur);
    return `${money(x.cost_total, cur)} (${t('stats.cost_split', { filament: money(x.cost, cur), power: money(x.energy_cost, cur) })})`;
  }

  function monthLabel(m) {
    const [y, mo] = m.split('-').map(Number);
    return new Date(y, mo - 1, 1).toLocaleDateString(i18n.lang === 'de' ? 'de-DE' : 'en-GB', { month: 'short' });
  }

  function sub(it) {
    const parts = [formatDate(it.finished_at, { time: true })];
    if (printer === 'all' && it.printer) parts.push(shortName(it.printer, 24));
    if (it.seconds) parts.push(duration(it.seconds));
    if (it.grams) parts.push(grams(it.grams));
    if (it.cost || it.energy_cost) parts.push(costText(it));
    return parts.join(' · ');
  }
</script>

<Page title={t('stats.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <div class="filters">
    <Segmented options={periods} bind:value={days} label={t('stats.period')} />
    {#if store.printers.length > 1}
      <Segmented options={printerOptions} bind:value={printer} label={t('stats.printer')} />
    {/if}
  </div>

  {#if error && !stats}
    <EmptyState icon="wifi-off" title={errorText(error)}>
      <Button kind="secondary" onclick={load}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !stats}
    <p class="muted">{t('common.loading')}</p>
  {:else if !tot.prints && !items.length}
    <EmptyState icon="gauge" title={t('stats.empty_title')} text={t('stats.empty_text')} />
  {:else}
    <div class="tiles">
      <div class="tile"><span class="v">{tot.prints}</span><span class="k">{t('stats.prints')}</span></div>
      <div class="tile">
        <span class="v">{tot.success_rate == null ? '–' : `${Math.round(tot.success_rate * 100)} %`}</span>
        <span class="k">{t('stats.success')}</span>
      </div>
      <div class="tile"><span class="v">{hours(tot.seconds)}</span><span class="k">{t('stats.time')}</span></div>
      <div class="tile">
        <span class="v">{grams(tot.grams) || '0 g'}</span><span class="k">{t('stats.filament')}</span>
      </div>
      <div
        class="tile"
        title={t('stats.cost_split', { filament: money(tot.cost, cur), power: money(tot.energy_cost, cur) })}
      >
        <span class="v">{money(tot.cost_total, cur)}</span><span class="k">{t('stats.cost_total')}</span>
        <span class="split">
          {t('stats.cost_split', { filament: money(tot.cost, cur), power: money(tot.energy_cost, cur) })}
        </span>
      </div>
      <div class="tile">
        <span class="v">{tot.prints ? money(tot.cost_total / tot.prints, cur) : '–'}</span><span class="k">
          {t('stats.cost_avg')}
        </span>
        <span class="split">{kwh(tot.energy_kwh)}</span>
      </div>
    </div>
    {#if tot.failed || tot.cancelled}
      <p class="caption note">{t('stats.failed_cancelled', { failed: tot.failed, cancelled: tot.cancelled })}</p>
    {/if}
    {#if tot.bad}
      <p class="caption note">{t('trouble.stats_bad', { n: tot.bad })}</p>
    {/if}

    {#if stats.months.length > 1}
      <List header={t('stats.per_month_cost')}>
        <div class="months" role="img" aria-label={t('stats.per_month_cost')}>
          {#each stats.months as m (m.month)}
            <div class="mcol" title={`${m.prints} · ${grams(m.grams)} · ${costText(m)}`}>
              <span class="mval">
                {(m.cost_total ?? m.cost).toLocaleString(locale, {
                  maximumFractionDigits: (m.cost_total ?? m.cost) < 10 ? 1 : 0,
                })}
              </span>
              <span class="mbar">
                <span class="stack" style:height={`${Math.max(2, ((m.cost_total ?? m.cost) / maxMonth) * 100)}%`}>
                  <span class="pw" style:flex-grow={m.energy_cost || 0}></span>
                  <span class="fil" style:flex-grow={m.cost || (m.energy_cost ? 0 : 1)}></span>
                </span>
              </span>
              <span class="mlab">{monthLabel(m.month)}</span>
            </div>
          {/each}
        </div>
        <div class="legend">
          <span><i class="fil"></i>{t('stats.legend_filament')}</span>
          <span><i class="pw"></i>{t('stats.legend_power')}</span>
        </div>
      </List>
    {/if}

    {#if stats.materials.length}
      <List header={t('stats.materials')}>
        {#each stats.materials as m (m.material)}
          <Row>
            <span class="mat">
              <span class="dots">
                {#each m.colors as c (c.color)}<i style:background={c.color}></i>{/each}
              </span>
              <span class="mname" title={m.material}>{m.material}</span>
              <span class="mline"><span style:width={`${Math.max(2, (m.grams / maxMat) * 100)}%`}></span></span>
              <span class="mnum">{grams(m.grams)}<small>{money(m.cost, cur)}</small></span>
            </span>
          </Row>
        {/each}
      </List>
    {/if}

    {#if printer === 'all' ? stats.printers.length > 0 : stats.printers.length === 1}
      <List header={t('stats.printers')}>
        {#each stats.printers as p (p.printer_id)}
          <Row
            title={p.name ?? '–'}
            subtitle={`${t('stats.n_prints', { n: p.prints })} · ${t('stats.printer_line', { rate: rate(p.success_rate), avg: p.cost_avg == null ? '–' : money(p.cost_avg, cur), kwh: kwh(p.energy_kwh) })}`}
            value={money(p.cost_total, cur)}
            onclick={printer === 'all' && stats.printers.length > 1
              ? () => (printer = String(p.printer_id))
              : undefined}
          />
        {/each}
      </List>
    {/if}

    {#if stats.top.length > 1 && stats.top[0].prints > 1}
      <List header={t('stats.top')}>
        {#each stats.top as tp (tp.name)}
          <Row title={tp.name} value={`${tp.prints}×`} />
        {/each}
      </List>
    {/if}

    <List header={t('stats.history')} footer={stats.estimated ? t('stats.estimated') : ''}>
      {#each items as it (it.id)}
        <Row href={it.file_id ? `#/print/${it.file_id}?from=${it.slice_id}` : undefined} chevron={false}>
          <span class="job">
            <span class="thumb">
              {#if it.thumbnail && !noThumb[it.id]}
                <img src={it.thumbnail} alt="" loading="lazy" onerror={() => (noThumb[it.id] = true)} />
              {:else}
                <Icon name="cube" size={20} />
              {/if}
            </span>
            <span class="text">
              <span class="title"><Name name={it.name} /></span>
              <small>{sub(it)}</small>
            </span>
            {#if it.status !== 'done'}
              <span class="badge" class:bad={it.status === 'failed'}>{t(`stats.status_${it.status}`)}</span>
            {:else if it.rating === 'bad'}
              <span class="badge bad">{t('trouble.history_bad')}</span>
            {/if}
            <button
              type="button"
              class="trouble"
              onclick={(e) => openTrouble(e, it)}
              aria-label={t('trouble.title')}
              title={t('trouble.title')}
            >
              <Icon name="bulb" size={17} stroke={2} />
            </button>
          </span>
        </Row>
      {:else}
        <Row title={t('stats.no_history')} />
      {/each}
    </List>
    {#if more}
      <div class="more"><Button kind="gray" busy={loadingMore} onclick={loadMore}>{t('stats.load_more')}</Button></div>
    {/if}
    <p class="caption note">{t('stats.footer')}</p>
    <p class="caption note">{t('stats.power_estimated', { price: money(stats.price_per_kwh, cur) })}</p>
  {/if}
</Page>

<Troubleshoot bind:open={troubleOpen} job={trouble} onrated={rated} />

<style>
  .muted {
    color: var(--text-2);
  }
  .filters {
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-bottom: 18px;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }
  @media (max-width: 420px) {
    .tiles {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  .tile {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 14px;
    border-radius: var(--r-lg);
    background: var(--surface);
    min-width: 0;
  }
  .tile .v {
    font-size: 22px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .tile .k {
    font-size: 13px;
    color: var(--text-2);
  }
  .note {
    margin: 8px 4px 22px;
    color: var(--text-2);
  }
  .months {
    display: flex;
    align-items: stretch;
    gap: 6px;
    height: 160px;
    padding: 14px 16px 10px;
    overflow-x: auto;
  }
  .mcol {
    flex: 1 0 28px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    min-width: 28px;
  }
  .mbar {
    flex: 1;
    width: 100%;
    max-width: 34px;
    display: flex;
    align-items: flex-end;
  }
  .stack {
    display: flex;
    flex-direction: column;
    width: 100%;
    border-radius: 5px 5px 2px 2px;
    overflow: hidden;
  }
  .stack span {
    flex-basis: 0;
    min-height: 0;
  }
  .fil {
    background: var(--accent);
  }
  .pw {
    background: color-mix(in srgb, var(--accent) 45%, var(--surface));
  }
  .legend {
    display: flex;
    gap: 16px;
    padding: 0 16px 12px;
    font-size: 12px;
    color: var(--text-2);
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .legend i {
    width: 10px;
    height: 10px;
    border-radius: 3px;
  }
  .tile .split {
    font-size: 12px;
    color: var(--text-3, var(--text-2));
    overflow-wrap: anywhere;
  }
  .mval,
  .mlab {
    font-size: 11px;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .mat {
    display: grid;
    grid-template-columns: 52px 64px minmax(0, 1fr) auto;
    align-items: center;
    gap: 10px;
    width: 100%;
  }
  .dots {
    display: flex;
  }
  .dots i {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    margin-right: -4px;
    box-shadow:
      0 0 0 2px var(--surface),
      inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .mname {
    font-weight: 600;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mline {
    height: 6px;
    border-radius: 3px;
    background: var(--fill);
    overflow: hidden;
  }
  .mline span {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .mnum {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    font-variant-numeric: tabular-nums;
  }
  .mnum small {
    color: var(--text-2);
    font-size: 12px;
  }
  .job {
    display: flex;
    align-items: center;
    gap: 12px;
    width: 100%;
    min-width: 0;
  }
  .thumb {
    flex: none;
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    border-radius: 10px;
    background: var(--fill);
    color: var(--text-3);
    overflow: hidden;
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .text {
    display: flex;
    flex-direction: column;
    min-width: 0;
    flex: 1;
  }
  .text .title {
    font-size: 17px;
    font-weight: 400;
  }
  .text small {
    color: var(--text-2);
    font-size: 13px;
  }
  .badge {
    flex: none;
    font-size: 12px;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--fill);
    color: var(--text-2);
  }
  .badge.bad {
    background: color-mix(in srgb, var(--danger) 15%, transparent);
    color: var(--danger);
  }
  .trouble {
    flex: none;
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    margin: -4px -6px -4px 0;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: none;
    color: var(--text-2);
    cursor: pointer;
  }
  .trouble:hover {
    background: var(--fill);
  }
  .more {
    display: flex;
    justify-content: center;
    margin: -8px 0 16px;
  }
</style>
