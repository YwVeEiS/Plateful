<script>
  // Bibliothek: alle hochgeladenen Modelle mit Vorschaubild, Suche und Sortierung.
  // Antippen öffnet den Druck-Ablauf, „Nochmal drucken“ übernimmt die Einstellungen vom letzten Druck.
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Icon from '../components/Icon.svelte';
  import Button from '../components/Button.svelte';
  import Segmented from '../components/Segmented.svelte';
  import Sheet from '../components/Sheet.svelte';
  import Field from '../components/Field.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import { get, patch, del } from '../lib/api.js';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';

  let files = $state(null);
  let error = $state(null);
  let q = $state('');
  let sort = $state(loadSort());
  let noThumb = $state({}); // id → true, wenn es kein Bild gibt
  let menu = $state(null); // Datei, deren Aktionen offen sind
  let renaming = $state(null);
  let newName = $state('');
  let deleting = $state(null);
  let busy = $state('');

  function loadSort() {
    try {
      return localStorage.getItem('plateful-library-sort') || 'recent';
    } catch {
      return 'recent';
    }
  }

  let seq = 0;
  async function load() {
    const my = ++seq;
    try {
      const r = await get(`/files?${new URLSearchParams({ q: q.trim(), sort })}`);
      if (my === seq) {
        files = r.files;
        error = null;
      }
    } catch (e) {
      if (my === seq) error = e;
    }
  }

  // Suche kurz entprellt (Sortierung genauso, schadet nicht)
  let timer;
  let first = true;
  $effect(() => {
    q;
    sort;
    if (first) {
      first = false;
      load();
      return;
    }
    clearTimeout(timer);
    timer = setTimeout(load, 200);
    return () => clearTimeout(timer);
  });

  function setSort(v) {
    try {
      localStorage.setItem('plateful-library-sort', v);
    } catch {
      /* egal */
    }
  }

  const sortOpts = $derived([
    { value: 'recent', label: t('library.sort_recent') },
    { value: 'name', label: t('library.sort_name') },
    { value: 'printed', label: t('library.sort_printed') },
  ]);

  function stem(name) {
    return name.replace(/\.[^.]+$/, '');
  }

  function meta(f) {
    const a = f.analysis || {};
    const parts = [f.ext.slice(1).toUpperCase()];
    if ((a.filaments?.length ?? 0) > 1) parts.push(`${a.filaments.length} ${t('print.colors')}`);
    if (a.size) parts.push(a.size.map((v) => Math.round(v)).join(' × ') + ' mm');
    return parts.join(' · ');
  }

  function when(f) {
    const s = f.last_printed
      ? t('library.printed_on', { date: formatDate(f.last_printed) })
      : t('library.added_on', { date: formatDate(f.created_at) });
    return f.prints > 1 ? `${s} · ${t('library.prints', { n: f.prints })}` : s;
  }

  function startRename(f) {
    menu = null;
    renaming = f;
    newName = stem(f.name);
  }

  async function doRename(e) {
    e?.preventDefault();
    if (!renaming || !newName.trim()) return;
    busy = 'rename';
    try {
      const r = await patch(`/files/${renaming.id}`, { name: newName });
      files = files.map((x) => (x.id === r.id ? { ...x, name: r.name } : x));
      renaming = null;
    } catch (err) {
      toast(errorText(err), { kind: 'error', ms: 4000 });
    } finally {
      busy = '';
    }
  }

  async function doDelete() {
    const f = deleting;
    if (!f) return;
    busy = 'delete';
    try {
      await del(`/files/${f.id}`);
      files = files.filter((x) => x.id !== f.id);
      deleting = null;
      toast(t('library.deleted', { name: stem(f.name) }));
    } catch (err) {
      toast(errorText(err), { kind: 'error', ms: 4500 });
    } finally {
      busy = '';
    }
  }
</script>

<Page title={t('library.title')} wide>
  {#if files?.length || q}
    <div class="tools">
      <label class="search">
        <Icon name="search" size={17} stroke={2} />
        <input type="search" bind:value={q} placeholder={t('library.search')} aria-label={t('library.search')} autocapitalize="off" spellcheck="false" />
      </label>
      <div class="sort"><Segmented options={sortOpts} bind:value={sort} onchange={setSort} label={t('library.sort_label')} /></div>
    </div>
  {/if}

  {#if error && !files}
    <EmptyState icon="wifi-off" title={errorText(error)} />
  {:else if files && !files.length && !q}
    <EmptyState icon="library" title={t('library.empty_title')} text={t('library.empty_text')} />
  {:else if files && !files.length}
    <p class="none">{t('library.no_match', { q: q.trim() })}</p>
  {:else if files}
    <ul class="grid">
      {#each files as f (f.id)}
        <li class="card">
          <a class="open" href={`#/print/${f.id}`} aria-label={`${t('library.open')}: ${f.name}`}>
            <span class="thumb">
              {#if noThumb[f.id]}
                <Icon name="cube" size={40} stroke={1.4} />
              {:else}
                <img src={`/api/files/${f.id}/thumb.png`} alt="" loading="lazy" onerror={() => (noThumb[f.id] = true)} />
              {/if}
            </span>
            <span class="text">
              <span class="name" title={stem(f.name)}>{stem(f.name)}</span>
              <span class="sub">{meta(f)}</span>
              <span class="sub">{when(f)}</span>
            </span>
          </a>
          <button type="button" class="more" onclick={() => (menu = f)} aria-label={t('library.actions', { name: stem(f.name) })}>
            <Icon name="more" size={20} stroke={2.2} />
          </button>
          {#if f.again_slice}
            <div class="acts">
              <Button kind="secondary" size="sm" full href={`#/print/${f.id}?from=${f.again_slice}`}>
                <Icon name="refresh" size={15} stroke={2.2} />{t('library.again')}
              </Button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</Page>

<Sheet open={!!menu} title={menu ? stem(menu.name) : ''} onclose={() => (menu = null)}>
  <List>
    <Row icon="pencil" title={t('library.rename')} onclick={() => startRename(menu)} chevron={false} />
    <Row
      icon="trash"
      tint="var(--danger)"
      danger
      title={t('library.delete')}
      onclick={() => ((deleting = menu), (menu = null))}
      chevron={false}
    />
  </List>
</Sheet>

<Sheet open={!!renaming} title={t('library.rename_title')} onclose={() => (renaming = null)}>
  <form onsubmit={doRename}>
    <Field label={t('library.name')} bind:value={newName} autofocus maxlength="190" />
  </form>
  {#snippet actions()}
    <Button size="lg" full busy={busy === 'rename'} disabled={!newName.trim()} onclick={doRename}>{t('common.save')}</Button>
  {/snippet}
</Sheet>

<Sheet open={!!deleting} title={deleting ? t('library.delete_title', { name: stem(deleting.name) }) : ''} onclose={() => (deleting = null)}>
  <p class="sheet-text">{t('library.delete_text')}</p>
  {#snippet actions()}
    <Button size="lg" full kind="danger" busy={busy === 'delete'} onclick={doDelete}>{t('library.delete')}</Button>
  {/snippet}
</Sheet>

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: 10px 16px;
    align-items: center;
    margin-bottom: 18px;
  }
  .search {
    flex: 1 1 240px;
    display: flex;
    align-items: center;
    gap: 8px;
    height: 40px;
    padding: 0 12px;
    border-radius: var(--r);
    background: var(--fill);
    color: var(--text-2);
  }
  .search input {
    flex: 1;
    min-width: 0;
    height: 100%;
    border: 0;
    background: none;
    color: var(--text);
    font-size: 16px;
    outline: none;
  }
  .sort {
    flex: 1 1 280px;
    max-width: 380px;
  }
  .none {
    color: var(--text-2);
    text-align: center;
    padding: 40px 0;
  }
  .grid {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
  }
  .card {
    position: relative;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--r-lg);
    box-shadow: var(--shadow-sm);
    overflow: hidden;
    min-width: 0;
  }
  .open {
    display: flex;
    flex-direction: column;
    color: inherit;
    text-decoration: none;
  }
  .thumb {
    display: grid;
    place-items: center;
    aspect-ratio: 4 / 3;
    background: var(--fill);
    color: var(--text-3);
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .text {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 10px 12px 6px;
    min-width: 0;
  }
  .name {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sub {
    font-size: 13px;
    color: var(--text-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .acts {
    padding: 6px 10px 10px;
    margin-top: auto;
  }
  .more {
    position: absolute;
    top: 6px;
    right: 6px;
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 0;
    border-radius: 50%;
    background: color-mix(in srgb, var(--surface) 80%, transparent);
    backdrop-filter: blur(8px);
    color: var(--text);
    cursor: pointer;
  }
  .more:hover {
    background: var(--surface-raised);
  }
  .sheet-text {
    color: var(--text-2);
    margin: 0 0 8px;
  }
</style>
