<script>
  // Spools from Spoolman: what's in the printer, stock, empty/archived. Tap: remaining amount, price, location.
  // Plateful creates spools with a chip itself; U1 cards lack the remaining amount, then the page asks for it.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import EmptyState from '../../components/EmptyState.svelte';
  import Icon from '../../components/Icon.svelte';
  import { patch, post } from '../../lib/api.js';
  import { t, errorText, formatDate } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { session } from '../../lib/session.svelte.js';
  import { spoolStore, loadSpools, grams, money, spoolTitle } from '../../lib/spools.svelte.js';

  loadSpools();

  let showOld = $state(false);
  let open = $state(null); // spool in the sheet
  let rest = $state('');
  let price = $state('');
  let location = $state('');
  let busy = $state('');
  let adding = $state(false);
  let add = $state(blank());

  function blank() {
    return { vendor: '', material: 'PLA', name: '', color: '#ffffff', weight: '1000', price: '', location: '' };
  }

  const active = $derived(spoolStore.spools.filter((s) => !s.archived));
  const loaded = $derived(active.filter((s) => s.loaded?.length));
  const stock = $derived(active.filter((s) => !s.loaded?.length && (s.remaining_weight ?? 1) > 0));
  const old = $derived(spoolStore.spools.filter((s) => s.archived || (!s.loaded?.length && s.remaining_weight === 0)));
  const toCheck = $derived(active.filter((s) => s.needs_check));
  const totalRest = $derived(active.reduce((a, s) => a + (s.remaining_weight || 0), 0));

  function sub(s) {
    const parts = [s.material];
    if (s.loaded?.length)
      parts.push(
        s.loaded.map((l) => `${l.printer} ${l.label === 'ext' ? t('printers.external') : l.label}`).join(', '),
      );
    else if (s.location) parts.push(s.location);
    return parts.filter(Boolean).join(' · ');
  }

  function show(s) {
    open = s;
    rest = s.remaining_weight != null ? String(Math.round(s.remaining_weight)) : '';
    price = s.price != null ? String(s.price).replace('.', ',') : '';
    location = s.location || '';
  }

  const fractions = [
    { value: '1', label: t('spools.full') },
    { value: '0.75', label: '¾' },
    { value: '0.5', label: '½' },
    { value: '0.25', label: '¼' },
  ];

  function num(v) {
    const n = Number(String(v).replace(',', '.').trim());
    return Number.isFinite(n) ? n : null;
  }

  async function save(values, key = 'save') {
    busy = key;
    try {
      const s = await patch(`/spools/${open.id}`, values);
      spoolStore.spools = spoolStore.spools.map((x) => (x.id === s.id ? s : x));
      open = s;
      rest = s.remaining_weight != null ? String(Math.round(s.remaining_weight)) : '';
      toast(t('common.saved'));
      return s;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
    }
  }

  function saveAll(e) {
    e?.preventDefault();
    const values = {};
    const r = num(rest);
    if (rest !== '' && r != null && r !== Math.round(open.remaining_weight ?? -1)) values.remaining_weight = r;
    const p = num(price);
    if (price !== '' && p != null && p !== open.price) values.price = p;
    if (location !== (open.location || '')) values.location = location.trim();
    if (!Object.keys(values).length) return;
    save(values);
  }

  async function create(e) {
    e?.preventDefault();
    busy = 'add';
    try {
      const body = {
        vendor: add.vendor.trim() || t('spools.unknown_vendor'),
        material: add.material.trim() || 'PLA',
        name: add.name.trim(),
        color: add.color,
        weight: num(add.weight) || 1000,
        location: add.location.trim(),
      };
      if (num(add.price) != null && add.price !== '') body.price = num(add.price);
      await post('/spools', body);
      adding = false;
      add = blank();
      await loadSpools();
      toast(t('spools.added'));
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      busy = '';
    }
  }
</script>

{#snippet spoolRow(s)}
  <Row onclick={() => show(s)}>
    <span class="spool">
      <span class="sw" style:background={s.color || 'var(--fill)'}></span>
      <span class="text">
        <span class="title">{spoolTitle(s)}</span>
        <small>{sub(s)}</small>
      </span>
      <span class="rest">
        <span class="g">{s.remaining_weight != null ? grams(s.remaining_weight) : '–'}</span>
        {#if s.percent != null}
          <span class="bar">
            <span style:width={`${Math.max(2, Math.min(100, s.percent))}%`} class:low={s.percent < 15}></span>
          </span>
        {/if}
      </span>
    </span>
  </Row>
{/snippet}

<Page title={t('spools.title')} backTo="/more" backLabel={t('more.title')} narrow>
  {#snippet actions()}
    {#if spoolStore.configured && spoolStore.reachable}
      <button type="button" class="icon-btn" onclick={() => (adding = true)} aria-label={t('spools.add')}>
        <Icon name="plus" size={22} stroke={2.2} />
      </button>
    {/if}
  {/snippet}

  {#if !spoolStore.loaded}
    <p class="muted">{t('common.loading')}</p>
  {:else if !spoolStore.configured}
    <EmptyState icon="spool" title={t('spools.off_title')} text={t('spools.off_text')}>
      {#if session.user.is_admin}<Button kind="secondary" href="#/more/instance">{t('spools.connect')}</Button>{/if}
    </EmptyState>
  {:else if !spoolStore.reachable}
    <EmptyState icon="wifi-off" title={t('errors.spoolman_unreachable')} text={spoolStore.spoolman_url}>
      <Button kind="secondary" onclick={loadSpools}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !spoolStore.spools.length}
    <EmptyState icon="spool" title={t('spools.empty_title')} text={t('spools.empty_text')}>
      <Button kind="secondary" onclick={() => (adding = true)}>{t('spools.add')}</Button>
    </EmptyState>
  {:else}
    <p class="summary">{t('spools.summary', { n: active.length, rest: grams(totalRest) })}</p>

    {#if toCheck.length}
      <List header={t('spools.check_header')} footer={t('spools.check_footer')}>
        {#each toCheck as s (s.id)}{@render spoolRow(s)}{/each}
      </List>
    {/if}
    {#if loaded.length}
      <List header={t('spools.in_printer')}>
        {#each loaded as s (s.id)}{@render spoolRow(s)}{/each}
      </List>
    {/if}
    {#if stock.length}
      <List header={t('spools.stock')}>
        {#each stock as s (s.id)}{@render spoolRow(s)}{/each}
      </List>
    {/if}
    {#if old.length}
      <List>
        <Row
          title={showOld ? t('spools.hide_old') : t('spools.show_old', { n: old.length })}
          onclick={() => (showOld = !showOld)}
          chevron={false}
        />
        {#if showOld}
          {#each old as s (s.id)}{@render spoolRow(s)}{/each}
        {/if}
      </List>
    {/if}
    <p class="hint">{t('spools.hint')}</p>
  {/if}
</Page>

<Sheet open={!!open} title={open ? spoolTitle(open) : ''} onclose={() => (open = null)}>
  {#if open}
    <div class="facts">
      <span class="sw big" style:background={open.color || 'var(--fill)'}></span>
      <span>
        <strong>{open.material}</strong>{open.initial_weight ? ` · ${grams(open.initial_weight)}` : ''}
        <small>
          {open.used_weight ? t('spools.used', { g: grams(open.used_weight) }) : t('spools.unused')}{open.last_used
            ? ` · ${t('spools.last_used', { date: formatDate(open.last_used) })}`
            : ''}
        </small>
      </span>
    </div>
    <form class="form" onsubmit={saveAll}>
      <span class="label">{t('spools.how_much')}</span>
      <div class="fracs" role="group" aria-label={t('spools.how_much')}>
        {#each fractions as f (f.value)}
          <Button
            kind="gray"
            size="sm"
            onclick={() => (rest = String(Math.round((open.initial_weight || 1000) * Number(f.value))))}
          >
            {f.label}
          </Button>
        {/each}
      </div>
      <Field label={t('spools.remaining_g')} type="number" inputmode="numeric" min="0" bind:value={rest} />
      <Field
        label={t('spools.price', { currency: spoolStore.currency })}
        inputmode="decimal"
        bind:value={price}
        hint={open.price == null
          ? t('spools.price_hint', { price: money(spoolStore.price_per_kg) })
          : open.price_own
            ? ''
            : t('spools.price_from_filament')}
      />
      <Field label={t('spools.location')} bind:value={location} maxlength="64" />
      <Button type="submit" busy={busy === 'save'}>{t('common.save')}</Button>
    </form>
  {/if}
  {#snippet actions()}
    {#if open}
      <div class="sheet-acts">
        <Button
          kind="gray"
          full
          busy={busy === 'archive'}
          onclick={() => save({ archived: !open.archived }, 'archive')}
        >
          {open.archived ? t('spools.unarchive') : t('spools.archive')}
        </Button>
        {#if spoolStore.spoolman_url}
          <Button
            kind="plain"
            full
            href={`${spoolStore.spoolman_url}/spool/show/${open.id}`}
            target="_blank"
            rel="noopener"
          >
            {t('spools.open_spoolman')}
          </Button>
        {/if}
      </div>
    {/if}
  {/snippet}
</Sheet>

<Sheet open={adding} title={t('spools.add')} onclose={() => (adding = false)}>
  <form class="form" onsubmit={create}>
    <Field label={t('spools.vendor')} bind:value={add.vendor} placeholder="Bambu Lab" maxlength="64" />
    <div class="two">
      <Field label={t('spools.material')} bind:value={add.material} maxlength="32" />
      <label class="color">
        <span>{t('spools.color')}</span>
        <input type="color" bind:value={add.color} />
      </label>
    </div>
    <Field label={t('spools.name')} bind:value={add.name} placeholder="PLA Basic" maxlength="64" />
    <div class="two">
      <Field label={t('spools.weight_g')} type="number" inputmode="numeric" bind:value={add.weight} />
      <Field label={t('spools.price', { currency: spoolStore.currency })} inputmode="decimal" bind:value={add.price} />
    </div>
    <Field label={t('spools.location')} bind:value={add.location} maxlength="64" />
  </form>
  {#snippet actions()}
    <Button size="lg" full busy={busy === 'add'} onclick={create}>{t('spools.add')}</Button>
  {/snippet}
</Sheet>

<style>
  .muted,
  .hint {
    color: var(--text-2);
  }
  .hint {
    font-size: 13px;
    margin: 8px 4px 24px;
  }
  .summary {
    color: var(--text-2);
    margin: -6px 4px 16px;
  }
  .spool {
    display: flex;
    align-items: center;
    gap: 12px;
    width: 100%;
    min-width: 0;
  }
  .sw {
    flex: none;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px var(--sep);
  }
  .sw.big {
    width: 40px;
    height: 40px;
  }
  .text {
    display: flex;
    flex-direction: column;
    min-width: 0;
    flex: 1;
  }
  .title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  small {
    color: var(--text-2);
    font-size: 13px;
    display: block;
  }
  .rest {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 4px;
    flex: none;
  }
  .g {
    font-variant-numeric: tabular-nums;
    color: var(--text-2);
  }
  .bar {
    width: 64px;
    height: 4px;
    border-radius: 2px;
    background: var(--fill);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .bar span.low {
    background: var(--danger);
  }
  .facts {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 16px;
  }
  .form {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .form :global(button[type='submit']) {
    align-self: flex-start;
  }
  .label {
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
  }
  .fracs {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .two {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 12px;
    align-items: end;
  }
  .color {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
  }
  .color input {
    width: 100%;
    height: 44px;
    border: 0;
    border-radius: var(--r);
    background: var(--fill);
    padding: 4px;
  }
  .sheet-acts {
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: 100%;
  }
  .icon-btn {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 0;
    border-radius: 50%;
    background: none;
    color: var(--accent);
    cursor: pointer;
  }
</style>
