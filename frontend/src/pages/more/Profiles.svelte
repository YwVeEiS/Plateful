<script>
  // Own filament and process profiles: list, import (file) and a new profile based on a system profile.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import Icon from '../../components/Icon.svelte';
  import { api, get, post } from '../../lib/api.js';
  import { go } from '../../lib/router.svelte.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { refreshCatalog } from '../../lib/printers.svelte.js';

  let profiles = $state([]);
  let loaded = $state(false);
  let importing = $state(false);
  let result = $state(null);
  let input = $state();

  let creating = $state(false);
  let kind = $state('filament');
  let name = $state('');
  let base = $state('');
  let search = $state('');
  let bases = $state([]);
  let busy = $state(false);

  const filaments = $derived(profiles.filter((p) => p.kind === 'filament'));
  const processes = $derived(profiles.filter((p) => p.kind === 'process'));
  const printerProfiles = $derived(profiles.filter((p) => p.kind === 'machine'));
  const kindOpts = $derived([
    { value: 'filament', label: t('profiles.filament') },
    { value: 'process', label: t('profiles.process') },
  ]);
  const shownBases = $derived.by(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return bases.filter((b) => words.every((w) => b.name.toLowerCase().includes(w))).slice(0, 40);
  });

  async function load() {
    try {
      profiles = (await get('/profiles')).profiles;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      loaded = true;
    }
  }
  load();

  // system profiles of the set-up printers for "New"
  $effect(() => {
    if (!creating) return;
    const k = kind;
    let gone = false;
    base = '';
    get(`/profiles/bases?kind=${k}`)
      .then((r) => !gone && (bases = r.bases))
      .catch((e) => !gone && toast(errorText(e), { kind: 'error' }));
    return () => (gone = true);
  });

  async function upload(e) {
    const file = e.currentTarget.files?.[0];
    e.currentTarget.value = '';
    if (!file) return;
    importing = true;
    try {
      const form = new FormData();
      form.append('file', file);
      result = await api('/profiles/import', { method: 'POST', form });
      load();
      if ([...result.imported, ...result.updated].some((x) => x.kind === 'machine')) refreshCatalog();
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      importing = false;
    }
  }

  function openNew() {
    name = '';
    search = '';
    creating = true;
  }

  async function create() {
    busy = true;
    try {
      const r = await post('/profiles', { kind, name: name.trim(), inherits: base });
      creating = false;
      go(`/more/profiles/${r.id}`);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  function sub(p) {
    const bits = [];
    if (p.material) bits.push(p.material);
    if (p.inherits) bits.push(p.inherits);
    bits.push(t('profiles.values', { n: p.values }));
    if (!p.editable && p.owner) bits.push(t('profiles.by', { name: p.owner }));
    return bits.join(' · ');
  }
</script>

<Page title={t('profiles.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <p class="intro">{t('profiles.intro')}</p>

  <div class="actions">
    <Button kind="secondary" busy={importing} onclick={() => input?.click()}>
      <Icon name="upload" size={18} />{t('profiles.import')}
    </Button>
    <Button onclick={openNew}><Icon name="plus" size={18} />{t('profiles.new')}</Button>
  </div>
  <input
    bind:this={input}
    class="file"
    type="file"
    accept=".json,.zip,.orca_filament,.orca_printer,.bbsflmt,.bbscfg,application/json,application/zip"
    onchange={upload}
  />
  <p class="hint">{t('profiles.import_hint')}</p>

  {#if loaded && !profiles.length}
    <p class="empty">{t('profiles.empty')}</p>
  {/if}
  {#if filaments.length}
    <List header={t('profiles.filaments')}>
      {#each filaments as p (p.id)}
        <Row icon="spool" tint="#ff9500" title={p.name} subtitle={sub(p)} href={`#/more/profiles/${p.id}`} />
      {/each}
    </List>
  {/if}
  {#if processes.length}
    <List header={t('profiles.processes')}>
      {#each processes as p (p.id)}
        <Row icon="sliders" tint="#34c759" title={p.name} subtitle={sub(p)} href={`#/more/profiles/${p.id}`} />
      {/each}
    </List>
  {/if}
  {#if printerProfiles.length}
    <List header={t('profiles.machines')} footer={t('profiles.machine_hint')}>
      {#each printerProfiles as p (p.id)}
        <Row icon="printer" tint="#0a84ff" title={p.name} subtitle={sub(p)} href={`#/more/profiles/${p.id}`} />
      {/each}
    </List>
  {/if}
</Page>

<Sheet open={!!result} title={t('profiles.import_title')} onclose={() => (result = null)}>
  {#if result}
    <p class="text">
      {[
        t('profiles.imported', { n: result.imported.length }),
        t('profiles.updated', { n: result.updated.length }),
        t('profiles.skipped', { n: result.skipped.length }),
      ].join(' · ')}
    </p>
    {#if result.imported.length || result.updated.length}
      <List>
        {#each [...result.imported, ...result.updated] as p (p.id)}
          <Row
            title={p.name}
            subtitle={t(`profiles.${p.kind}`)}
            href={`#/more/profiles/${p.id}`}
            onclick={() => (result = null)}
          />
        {/each}
      </List>
    {/if}
    {#if result.skipped.length}
      <List header={t('profiles.skipped', { n: result.skipped.length })}>
        {#each result.skipped as s, i (i)}
          <Row title={s.name} subtitle={t(`profiles.reason.${s.reason}`)} />
        {/each}
      </List>
    {/if}
  {/if}
</Sheet>

<Sheet open={creating} title={t('profiles.new')} onclose={() => (creating = false)}>
  <div class="form">
    <Segmented options={kindOpts} bind:value={kind} label={t('profiles.kind')} />
    <Field label={t('profiles.name')} bind:value={name} required />
    <Field label={t('profiles.base')} placeholder={t('profiles.base_search')} bind:value={search} />
  </div>
  <List>
    {#each shownBases as b (b.name)}
      <Row onclick={() => (base = b.name)}>
        <span class="base">
          <span>{b.name}</span>
          <small>{b.printers.join(', ')}</small>
        </span>
        {#snippet trailing()}
          {#if base === b.name}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    {/each}
  </List>
  {#snippet actions()}
    <Button size="lg" full {busy} disabled={!name.trim() || !base} onclick={create}>{t('profiles.create')}</Button>
  {/snippet}
</Sheet>

<style>
  .intro,
  .hint {
    color: var(--text-2);
    margin: 0 4px 16px;
  }
  .hint {
    font-size: 13px;
    margin-top: 10px;
    margin-bottom: 24px;
  }
  .actions {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
  }
  .file {
    display: none;
  }
  .empty {
    color: var(--text-2);
    text-align: center;
    margin: 32px 0;
  }
  .text {
    margin: 0 4px 16px;
  }
  .form {
    display: flex;
    flex-direction: column;
    gap: 14px;
    margin-bottom: 16px;
  }
  .base {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .base small {
    color: var(--text-2);
    font-size: 13px;
  }
  .base :global(+ .tick),
  :global(.tick) {
    color: var(--accent);
  }
</style>
