<script>
  // Set the filament of a tool or AMS slot by hand (material, colour, filament profile), for spools the
  // printer doesn't recognise. Optionally also written to the printer (Bambu, U1). Backend: printers/slots.py.
  import Sheet from './Sheet.svelte';
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Switch from './Switch.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { get, put, del } from '../lib/api.js';
  import { toast } from '../lib/ui.svelte.js';
  import { go } from '../lib/router.svelte.js';
  import { guideKey } from '../lib/materialguide.js';
  import { session } from '../lib/session.svelte.js';
  import { isExpert } from '../lib/hints.js';

  let { printerId, tool = $bindable(null) } = $props();

  const MATERIALS = [
    'PLA',
    'PETG',
    'ABS',
    'ASA',
    'TPU',
    'PC',
    'PA',
    'PLA-CF',
    'PETG-CF',
    'PET-CF',
    'PA-CF',
    'PVA',
    'HIPS',
    'PP',
  ];
  const COLORS = [
    '#FFFFFF',
    '#000000',
    '#808080',
    '#C0C0C0',
    '#E53935',
    '#FB8C00',
    '#FDD835',
    '#43A047',
    '#1E88E5',
    '#8E24AA',
    '#EC407A',
    '#795548',
    '#F5DEB3',
    '#00ACC1',
  ];
  const STORE = 'plateful-slot-to-printer';

  let type = $state('PLA');
  let color = $state('#FFFFFF');
  let profile = $state(null); // null = matching the material, number = own profile, 'sys:<name>' = Orca profile
  let toPrinter = $state(localStorage.getItem(STORE) !== '0');
  let search = $state('');
  let saving = $state(false);
  let sys = $state([]);
  let own = $state([]);
  let loadedFor = null;
  let wantDefault = $state(false); // slot without a profile: pick Generic PLA/PETG once the profiles are there

  // guided calibration for this slot (feature 3): close the sheet, open the test list
  function calibrate() {
    const index = tool.index;
    tool = null;
    go(`/more/calibrate?printer=${printerId}&tool=${index}`);
  }

  // material guide (B4): close the sheet, open the card for this material
  const guide = $derived(isExpert(session.user?.settings) ? null : guideKey(type)); // not in experienced mode
  function aboutMaterial() {
    const key = guide;
    tool = null;
    go(`/more/materials?m=${encodeURIComponent(key)}`);
  }

  const label = $derived(tool ? (tool.label === 'ext' ? t('printers.external') : tool.label) : '');
  const custom = $derived(!MATERIALS.includes(type));

  // fill in from the slot when the sheet opens
  let openedFor = null;
  $effect(() => {
    if (!tool) {
      openedFor = null;
      return;
    }
    if (openedFor === tool.index) return;
    openedFor = tool.index;
    type = (tool.type || 'PLA').toUpperCase();
    color = (tool.color || '#FFFFFF').toUpperCase();
    profile = tool.profile?.id ?? (tool.profile?.name ? 'sys:' + tool.profile.name : null);
    wantDefault = profile == null;
    search = '';
    if (loadedFor !== printerId) {
      loadedFor = printerId;
      get(`/printers/${printerId}/system-profiles`)
        .then((r) => (sys = r.filaments))
        .catch(() => (sys = []));
      get('/profiles')
        .then((r) => (own = r.profiles.filter((x) => x.kind === 'filament')))
        .catch(() => (own = []));
    }
  });

  // Orca's plain "Generic PLA"/"Generic PETG" for this printer (also "Generic PLA @BBL P1P", "Generic PLA @U1 0.4 nozzle"
  // and the like); printers without one get the shortest other generic one, e.g. "Generic PLA High Speed"
  function generic(material) {
    const byLength = (a, b) => a.name.length - b.name.length;
    const exact = new RegExp(`^Generic ${material}( ?@.*)?$`, 'i');
    const other = new RegExp(`^Generic ${material} (?!.*(support|silk))`, 'i');
    return (
      sys.filter((f) => exact.test(f.name)).sort(byLength)[0] ??
      sys.filter((f) => f.type === material && other.test(f.name)).sort(byLength)[0] ??
      null
    );
  }
  const pinned = $derived(['PLA', 'PETG'].map(generic).filter(Boolean));
  const defaultFor = (m) => (['PLA', 'PETG'].includes(m) && generic(m) ? 'sys:' + generic(m).name : null);
  $effect(() => {
    if (wantDefault && tool && sys.length) {
      wantDefault = false;
      // a slot with another material (PET-CF, PP …) keeps "matching the material", never Generic PLA
      if (profile == null) profile = defaultFor(type) ?? (tool.type ? null : defaultFor('PLA'));
      if (profile != null && profile === defaultFor('PLA')) type = 'PLA';
    }
  });

  const sysChoices = $derived.by(() => {
    const q = search.trim().toLowerCase();
    const skip = new Set(pinned.map((f) => f.name));
    let list = sys.filter((f) => !skip.has(f.name));
    if (q) list = list.filter((f) => `${f.name} ${f.type} ${f.vendor}`.toLowerCase().includes(q));
    else list = list.filter((f) => f.type === type);
    return [...list].sort((a, b) => a.name.localeCompare(b.name)).slice(0, 60);
  });
  const ownChoices = $derived(
    own
      .filter((p) => !p.material || p.material.toUpperCase() === type || profile === p.id)
      .sort((a, b) => a.name.localeCompare(b.name)),
  );

  function pickType(m) {
    if (m === type) return;
    type = m;
    profile = defaultFor(m); // a profile for another material doesn't fit any more
  }

  function pickSys(f) {
    profile = 'sys:' + f.name;
    if (f.type && f.type !== type) type = f.type; // the profile decides the material
  }

  async function save() {
    saving = true;
    localStorage.setItem(STORE, toPrinter ? '1' : '0');
    try {
      const r = await put(`/printers/${printerId}/slots/${tool.index}`, {
        type,
        color,
        profile_id: typeof profile === 'number' ? profile : null,
        profile_name: typeof profile === 'string' ? profile.slice(4) : null,
        to_printer: toPrinter,
      });
      if (!toPrinter) toast(t('slots.saved'));
      else if (r.printer === 'ok') toast(t('slots.saved_printer'));
      else if (r.printer === 'not_supported') toast(t('slots.saved_only'), { ms: 4000 });
      else toast(t('slots.saved_failed', { error: errorText({ code: r.printer }) }), { kind: 'error', ms: 5000 });
      tool = null;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      saving = false;
    }
  }

  async function reset() {
    saving = true;
    try {
      await del(`/printers/${printerId}/slots/${tool.index}`);
      tool = null;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      saving = false;
    }
  }
</script>

<Sheet open={!!tool} title={t('slots.title', { tool: label })} onclose={() => (tool = null)}>
  {#if tool}
    <List header={t('slots.material')}>
      <div class="chips">
        {#each MATERIALS as m (m)}
          <button type="button" class="chip" class:on={type === m} onclick={() => pickType(m)}>{m}</button>
        {/each}
        {#if custom}<button type="button" class="chip on">{type}</button>{/if}
      </div>
    </List>
    {#if guide}
      <List>
        <Row
          icon="bulb"
          tint="#ffcc00"
          title={t('materials.more_about', { mat: guide })}
          onclick={aboutMaterial}
          chevron
        />
      </List>
    {/if}

    <List header={t('slots.color')}>
      <div class="colors">
        {#each COLORS as c (c)}
          <button
            type="button"
            class="dot"
            class:on={color === c}
            style:background={c}
            onclick={() => (color = c)}
            aria-label={c}
          >
            {#if color === c}<Icon name="check" size={16} stroke={3} />{/if}
          </button>
        {/each}
        <label
          class="dot own"
          class:on={!COLORS.includes(color)}
          style:background={COLORS.includes(color) ? '' : color}
        >
          <input
            type="color"
            value={color.toLowerCase()}
            oninput={(e) => (color = e.currentTarget.value.toUpperCase())}
            aria-label={t('slots.color_own')}
          />
          {#if COLORS.includes(color)}<Icon name="plus" size={16} stroke={2.4} />{/if}
        </label>
      </div>
    </List>

    {#if pinned.length}
      <div class="pinned">
        <List header={t('slots.standard')}>
          {#each pinned as f (f.name)}
            <Row onclick={() => pickSys(f)} chevron={false}>
              <span class="mtext">
                <span>{f.name}</span><small>{[f.type, f.vendor].filter(Boolean).join(' · ')}</small>
              </span>
              {#snippet trailing()}{#if profile === 'sys:' + f.name}<Icon
                    name="check"
                    size={20}
                    stroke={2.4}
                    class="tick"
                  />{/if}{/snippet}
            </Row>
          {/each}
        </List>
      </div>
    {/if}
    <List header={t('profiles.filament_profile')} footer={t('slots.profile_hint')}>
      <Row onclick={() => (profile = null)} chevron={false}>
        <span class="mtext">
          <span>{t('profiles.auto')}</span><small>{t('slots.auto_text', { material: type })}</small>
        </span>
        {#snippet trailing()}{#if profile == null}<Icon
              name="check"
              size={20}
              stroke={2.4}
              class="tick"
            />{/if}{/snippet}
      </Row>
      {#each ownChoices as p (p.id)}
        <Row onclick={() => (profile = p.id)} chevron={false}>
          <span class="mtext">
            <span>{p.name}</span><small>{[p.material, p.owner].filter(Boolean).join(' · ')}</small>
          </span>
          {#snippet trailing()}{#if profile === p.id}<Icon
                name="check"
                size={20}
                stroke={2.4}
                class="tick"
              />{/if}{/snippet}
        </Row>
      {/each}
    </List>
    {#if sys.length}
      <input
        class="select fsearch"
        type="search"
        bind:value={search}
        placeholder={t('profiles.orca_search')}
        aria-label={t('profiles.orca_search')}
      />
      <List header={t('profiles.orca')}>
        {#each sysChoices as f (f.name)}
          <Row onclick={() => pickSys(f)} chevron={false}>
            <span class="mtext">
              <span>{f.name}</span><small>{[f.type, f.vendor].filter(Boolean).join(' · ')}</small>
            </span>
            {#snippet trailing()}{#if profile === 'sys:' + f.name}<Icon
                  name="check"
                  size={20}
                  stroke={2.4}
                  class="tick"
                />{/if}{/snippet}
          </Row>
        {:else}
          <p class="sheet-text">{t('profiles.orca_none')}</p>
        {/each}
      </List>
    {/if}

    <List footer={t('slots.footer')}>
      <Row>
        <span class="mtext"><span>{t('slots.to_printer')}</span><small>{t('slots.to_printer_text')}</small></span>
        {#snippet trailing()}<Switch bind:checked={toPrinter} label={t('slots.to_printer')} />{/snippet}
      </Row>
      {#if tool.manual}
        <Row title={t('slots.reset')} onclick={reset} disabled={saving} chevron={false} />
      {/if}
    </List>
    {#if tool.type}
      <List footer={t('slots.calibrate_text')}>
        <Row icon="scale" tint="#5ac8fa" title={t('slots.calibrate')} onclick={calibrate} />
      </List>
    {/if}
  {/if}
  {#snippet actions()}
    <Button size="lg" full busy={saving} onclick={save}>{t('slots.save')}</Button>
  {/snippet}
</Sheet>

<style>
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 12px 16px;
  }
  .chip {
    border: 0;
    border-radius: 999px;
    padding: 6px 12px;
    background: var(--fill);
    color: var(--text);
    font: inherit;
    font-size: 15px;
    cursor: pointer;
  }
  .chip.on {
    background: var(--accent);
  }
  .colors {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    padding: 12px 16px;
  }
  .dot {
    position: relative;
    display: grid;
    place-items: center;
    width: 34px;
    height: 34px;
    border: 1px solid var(--separator);
    border-radius: 50%;
    color: #fff;
    cursor: pointer;
    padding: 0;
  }
  .dot :global(svg) {
    filter: drop-shadow(0 0 1.5px rgba(0, 0, 0, 0.8));
  }
  .dot.on {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .dot.own {
    background: conic-gradient(#e53935, #fdd835, #43a047, #1e88e5, #8e24aa, #e53935);
  }
  .dot.own input {
    position: absolute;
    inset: 0;
    opacity: 0;
    width: 100%;
    height: 100%;
    cursor: pointer;
  }
  .mtext {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .mtext small {
    color: var(--text-2);
    font-size: 13px;
  }
  .fsearch {
    display: block;
    margin: 16px 0 8px;
  }
  .select {
    width: 100%;
    height: 44px;
    padding: 0 12px;
    border-radius: 10px;
    border: 0;
    background: var(--fill);
    color: var(--text);
    font-size: 16px;
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
    padding: 8px 16px;
  }
  .chip.on {
    color: #fff;
  }
  .pinned :global(.card) {
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1.5px var(--accent);
  }
  .pinned :global(.header) {
    color: var(--accent);
  }
  :global(.tick) {
    color: var(--accent);
  }
</style>
