<script>
  // Print setup: pick the slot for a colour of the model, set an unknown slot's filament, or a filament profile
  // (own or Orca's, same material first, then by search).
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Sheet from '../Sheet.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { onColor } from '../../lib/printers.svelte.js';

  let { draft: d } = $props();

  const picking = $derived(d.picking);
  const sysFilChoices = $derived.by(() => {
    if (picking == null) return [];
    const want = (d.toolFor(picking)?.type || d.filaments[picking]?.type || '').toUpperCase();
    const q = d.filSearch.trim().toLowerCase();
    let list = d.sysProfiles.filaments;
    if (q) list = list.filter((f) => `${f.name} ${f.type} ${f.vendor}`.toLowerCase().includes(q));
    else if (want) list = list.filter((f) => f.type === want);
    return list.slice(0, 60);
  });
</script>

<Sheet
  open={picking != null}
  title={d.tools.length ? t('print.pick_tool') : t('profiles.filament_profile')}
  onclose={() => {
    d.picking = null;
    d.filSearch = '';
  }}
>
  {#if d.tools.length}
    <List>
      {#each d.tools as tl (tl.index)}
        <Row onclick={() => d.setTool(picking, tl.index)}>
          <span class="maprow">
            <span class="sw tool" style:background={tl.color || 'var(--fill)'} style:color={onColor(tl.color)}>
              {tl.label === 'ext' ? 'E' : tl.label}
            </span>
            <span class="mtext">
              <span>{tl.type || '?'}{tl.sub_type ? ` ${tl.sub_type}` : ''}</span>
              <small>
                {tl.label === 'ext' ? t('printers.external') : tl.label}{tl.vendor
                  ? ` · ${tl.vendor}`
                  : ''}{tl.loaded === false ? ` · ${t('printers.not_loaded')}` : ''}
              </small>
            </span>
          </span>
          {#snippet trailing()}
            {#if picking != null && d.mapping[picking] === tl.index}<Icon
                name="check"
                size={20}
                stroke={2.4}
                class="tick"
              />{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
  {/if}
  {#if d.unknownTools.length}
    <List header={t('print.unknown_tools')} footer={t('print.unknown_tools_hint')}>
      {#each d.unknownTools as tl (tl.index)}
        <Row
          onclick={() => {
            d.picking = null;
            d.slotFor = tl;
          }}
        >
          <span class="maprow">
            <span class="sw tool" style:background="var(--fill)">{tl.label === 'ext' ? 'E' : tl.label}</span>
            <span class="mtext">
              <span class="set">{t('slots.set')}</span>
              <small>{tl.label === 'ext' ? t('printers.external') : tl.label}</small>
            </span>
          </span>
        </Row>
      {/each}
    </List>
  {/if}
  {#if (d.ownFilaments.length || d.sysProfiles.filaments.length) && picking != null}
    <List header={t('profiles.filament_profile')}>
      <Row onclick={() => d.setFilProfile(picking, null)}>
        <span class="mtext"><span>{t('profiles.auto')}</span></span>
        {#snippet trailing()}
          {#if !d.filProfiles[picking]}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
      {#each d.ownFilaments as fp (fp.id)}
        <Row onclick={() => d.setFilProfile(picking, fp.id)}>
          <span class="mtext">
            <span>{fp.name}</span>
            <small>{[fp.material, fp.owner].filter(Boolean).join(' · ')}</small>
          </span>
          {#snippet trailing()}
            {#if d.filProfiles[picking] === fp.id}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
    {#if d.sysProfiles.filaments.length}
      <input
        class="select fsearch"
        type="search"
        bind:value={d.filSearch}
        placeholder={t('profiles.orca_search')}
        aria-label={t('profiles.orca_search')}
      />
      <List header={t('profiles.orca')} footer={d.filSearch ? '' : t('profiles.orca_hint')}>
        {#each sysFilChoices as sf (sf.name)}
          <Row onclick={() => d.setFilProfile(picking, 'sys:' + sf.name)}>
            <span class="mtext">
              <span>{sf.name}</span>
              <small>{[sf.type, sf.vendor].filter(Boolean).join(' · ')}</small>
            </span>
            {#snippet trailing()}
              {#if d.filProfiles[picking] === 'sys:' + sf.name}<Icon
                  name="check"
                  size={20}
                  stroke={2.4}
                  class="tick"
                />{/if}
            {/snippet}
          </Row>
        {:else}
          <p class="sheet-text">{t('profiles.orca_none')}</p>
        {/each}
      </List>
    {/if}
  {/if}
</Sheet>

<style>
  .mtext {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .mtext small {
    font-size: 13px;
    color: var(--text-2);
  }
  .maprow {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .sw {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .sw.tool {
    width: 32px;
    height: 32px;
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 700;
  }
  .mtext .set {
    color: var(--accent);
  }
  .fsearch {
    margin: 16px 0 8px;
  }
  .select {
    width: 100%;
    height: 44px;
    padding: 0 12px;
    border-radius: 10px;
    border: 0;
    background: var(--fill);
    font-size: 16px;
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
  }
</style>
