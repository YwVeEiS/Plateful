<script>
  // Print page, "Next free printer" (queue across printers): wished colours per filament (from the preview printer,
  // changeable to any colour loaded somewhere), colour mode (similar · any · exact) and "Only on" printers.
  // PrintSetup reads the result with payload().
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Segmented from './Segmented.svelte';
  import Sheet from './Sheet.svelte';
  import Icon from './Icon.svelte';
  import { get } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';
  import { onColor } from '../lib/printers.svelte.js';
  import { printerFits, wantsFrom } from '../lib/queue.js';

  let { printers = [], filaments = [], shown = [], mapping = [], tools = [] } = $props();

  let mode = $state('similar');
  let allowed = $state([]); // printer ids, empty = all
  let overrides = $state({}); // filament index → {type, color} picked by hand
  let picking = $state(null); // filament index whose colour is being picked
  let onlyOpen = $state(false);
  let loaded = $state(null); // colours loaded anywhere (GET /catalog/colors)

  const base = $derived(wantsFrom(filaments, mapping, tools));
  // hidden filaments (not on the chosen plates) run with the first shown one, as in the mapping
  const src = (i) => (shown.includes(i) ? i : (shown[0] ?? i));
  const wants = $derived(filaments.map((_, i) => overrides[src(i)] ?? base[src(i)] ?? { type: null, color: null }));
  const shownWants = $derived(shown.map((i) => wants[i]));
  const fitting = $derived(
    printers.filter((p) => (!allowed.length || allowed.includes(p.id)) && printerFits(shownWants, p, mode)),
  );

  export function payload() {
    return { wants, color_mode: mode, allowed };
  }

  function openPick(i) {
    picking = i;
    if (!loaded) {
      get('/catalog/colors')
        .then((r) => (loaded = r.colors))
        .catch(() => (loaded = []));
    }
  }

  function pick(c) {
    overrides = { ...overrides, [picking]: { type: c.material || null, color: c.color } };
    picking = null;
  }

  function toggle(id) {
    allowed = allowed.includes(id) ? allowed.filter((x) => x !== id) : [...allowed, id];
    if (allowed.length === printers.length) allowed = [];
  }

  const modeOpts = $derived(['similar', 'any', 'exact'].map((v) => ({ value: v, label: t(`pool.mode_${v}`) })));
  const onlyText = $derived(allowed.length ? t('pool.only_n', { n: allowed.length }) : t('pool.only_all'));
</script>

<List
  header={t('pool.wants')}
  footer={fitting.length ? t('pool.fits', { names: fitting.map((p) => p.name).join(', ') }) : t('pool.fits_none')}
>
  {#each shown as i (i)}
    {@const w = wants[i]}
    <Row onclick={() => openPick(i)} chevron>
      <span class="jrow">
        <span class="jk">{shown.length > 1 ? t('pool.color_n', { n: i + 1 }) : t('pool.color')}</span>
        <span class="jv">
          <span class="sw" style:background={w?.color || 'var(--fill)'} style:color={onColor(w?.color)}>
            {w?.color ? '' : '?'}
          </span>
          <span class="mtext">{w?.type || '–'}</span>
        </span>
      </span>
    </Row>
  {/each}
  <div class="pad">
    <Segmented options={modeOpts} bind:value={mode} label={t('pool.mode')} />
    <p class="hint">{t(`pool.mode_hint_${mode}`)}</p>
  </div>
  <Row onclick={() => (onlyOpen = true)} chevron>
    <span class="jrow">
      <span class="jk">{t('pool.only')}</span>
      <span class="jv"><span class="mtext">{onlyText}</span></span>
    </span>
  </Row>
</List>

<Sheet open={picking != null} title={t('pool.pick')} onclose={() => (picking = null)}>
  <List footer={loaded && !loaded.length ? t('pool.pick_none') : t('pool.pick_hint')}>
    {#if picking != null && base[picking]}
      <Row
        onclick={() => {
          overrides = { ...overrides, [picking]: undefined };
          picking = null;
        }}
      >
        <span class="prow">
          <span class="sw" style:background={base[picking].color || 'var(--fill)'}></span>
          <span class="pname">{base[picking].type || '–'}</span>
        </span>
      </Row>
    {/if}
    {#each loaded ?? [] as c (`${c.color}|${c.material}`)}
      <Row onclick={() => pick(c)}>
        <span class="prow">
          <span class="sw" style:background={c.color}></span>
          <span class="pname">{c.material || '–'}</span>
        </span>
      </Row>
    {/each}
  </List>
</Sheet>

<Sheet open={onlyOpen} title={t('pool.only')} onclose={() => (onlyOpen = false)}>
  <List>
    {#each printers as p (p.id)}
      <Row onclick={() => toggle(p.id)}>
        <span class="prow"><span class="pname">{p.name}</span></span>
        {#snippet trailing()}
          {#if !allowed.length || allowed.includes(p.id)}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    {/each}
  </List>
</Sheet>

<style>
  .jrow {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
    width: 100%;
  }
  .jk {
    flex: none;
  }
  .jv {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    color: var(--text-2);
  }
  .mtext {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sw {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    border: 1px solid var(--separator);
    font-size: 12px;
    font-weight: 700;
  }
  .pad {
    padding: 10px 16px 12px;
    border-top: 0.5px solid var(--separator);
  }
  .hint {
    margin: 8px 2px 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .prow {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .pname {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  :global(.tick) {
    color: var(--accent);
  }
</style>
