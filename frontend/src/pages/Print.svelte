<script>
  // Druck-Ablauf, Schritt 1: Datei ablegen oder auswählen (oder eine der letzten nehmen).
  // Mit Datei (#/print/<id>) geht es in PrintSetup weiter.
  import Page from '../components/Page.svelte';
  import Icon from '../components/Icon.svelte';
  import Button from '../components/Button.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import PrintSetup from './PrintSetup.svelte';
  import LinkImport from '../components/LinkImport.svelte';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { route, go } from '../lib/router.svelte.js';
  import { get } from '../lib/api.js';
  import { uploadFile } from '../lib/upload.js';
  import { toast } from '../lib/ui.svelte.js';

  const fileId = $derived(route.parts[1] ? Number(route.parts[1]) : null);

  let input = $state();
  let over = $state(false);
  let progress = $state(null); // 0..1 beim Hochladen, 1 = Server analysiert
  let recent = $state([]);
  let link = $state(''); // Eingabefeld
  let openLink = $state(null); // Link, der gerade geöffnet wird (Dialog)
  let packed = $state(null); // abgelegte ZIP mit mehreren Modellen

  // Link aus der Adresse (Teilen an die App, Lesezeichen): #/print?link=…
  $effect(() => {
    if (!fileId && route.query.link) {
      openLink = findUrl(route.query.link) || route.query.link;
      go('/print', { replace: true });
    }
  });

  // irgendwo im Text einen Link finden (Teilen liefert oft „Titel https://…“)
  function findUrl(text) {
    const m = (text || '').match(/https?:\/\/\S+/i);
    return m ? m[0] : null;
  }

  function submitLink(e) {
    e.preventDefault();
    const u = link.trim();
    if (!u) return;
    const found = findUrl(u);
    // Ohne Link, aber mit Punkt und ohne Leerzeichen (printables.com/model/…) auch als Link nehmen; sonst suchen
    if (found || /^[^\s]+\.[a-z]{2,}\/\S+/i.test(u)) openLink = found || u;
    else go(`/search?q=${encodeURIComponent(u)}`);
  }

  function onPaste(e) {
    if (fileId || openLink || e.target?.closest?.('input, textarea')) return;
    const u = findUrl(e.clipboardData?.getData('text'));
    if (u) {
      e.preventDefault();
      openLink = u;
    }
  }

  $effect(() => {
    if (!fileId) loadRecent();
  });

  async function loadRecent() {
    try {
      recent = (await get('/files?limit=6')).files;
    } catch {
      recent = [];
    }
  }

  async function take(file) {
    if (!file || progress != null) return;
    progress = 0;
    try {
      if (/\.zip$/i.test(file.name)) {
        // ZIP (z. B. von Thingiverse): ein Modell → direkt weiter, mehrere → Auswahl
        const r = await uploadFile(file, (p) => (progress = p), '/api/import/upload');
        if (r.file) go(`/print/${r.file.id}`);
        else packed = r;
        return;
      }
      const f = await uploadFile(file, (p) => (progress = p));
      go(`/print/${f.id}`);
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
    } finally {
      progress = null;
      if (input) input.value = '';
    }
  }

  function onDrop(e) {
    e.preventDefault();
    over = false;
    const f = e.dataTransfer?.files?.[0];
    if (f) return take(f);
    const u = findUrl(e.dataTransfer?.getData('text/uri-list') || e.dataTransfer?.getData('text/plain'));
    if (u) openLink = u;
  }

  function sizeText(b) {
    return b > 1e6 ? `${(b / 1e6).toFixed(1).replace('.', ',')} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`;
  }
</script>

<svelte:window
  onpaste={onPaste}
  ondragover={(e) => {
    if (!fileId) {
      e.preventDefault();
      over = true;
    }
  }}
  ondragleave={(e) => {
    if (!e.relatedTarget) over = false;
  }}
  ondrop={(e) => !fileId && onDrop(e)}
/>

<LinkImport bind:url={openLink} bind:packed />

{#if fileId}
  {#key fileId}<PrintSetup {fileId} />{/key}
{:else}
  <Page title={t('print.title')} subtitle={t('print.steps')}>
    <button type="button" class="drop" class:over onclick={() => input.click()} disabled={progress != null}>
      <div class="art"><Icon name="upload" size={40} stroke={1.6} /></div>
      {#if progress != null}
        <h2 class="title">{progress < 1 ? t('print.uploading', { pct: Math.round(progress * 100) }) : t('print.analyzing')}</h2>
        <div class="bar"><span style:width="{Math.round(progress * 100)}%"></span></div>
      {:else}
        <h2 class="title">{t('print.drop_title')}</h2>
        <p class="subhead">{t('print.drop_text')}</p>
        <span class="btn-like">{t('print.choose')}</span>
      {/if}
    </button>
    <input bind:this={input} type="file" accept=".stl,.3mf,.obj,.zip" hidden onchange={(e) => take(e.currentTarget.files?.[0])} />

    <form class="link" onsubmit={submitLink}>
      <Icon name="link" size={18} stroke={2} />
      <input
        type="text"
        bind:value={link}
        placeholder={t('link.placeholder')}
        aria-label={t('link.placeholder')}
        autocapitalize="off"
        autocomplete="off"
        spellcheck="false"
      />
      <Button size="sm" type="submit" disabled={!link.trim()}>{findUrl(link) || /^[^\s]+\.[a-z]{2,}\/\S+/i.test(link.trim()) ? t('link.open') : t('search.go')}</Button>
    </form>
    <p class="link-hint caption">{t('link.hint')}</p>

    {#if recent.length}
      <div class="recent">
        <List header={t('print.recent')}>
          {#each recent as f (f.id)}
            <Row icon="cube" title={f.name} subtitle={`${formatDate(f.created_at)} · ${sizeText(f.size)}`} href={`#/print/${f.id}`} />
          {/each}
        </List>
      </div>
    {/if}
  </Page>
{/if}

<style>
  .drop {
    width: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    text-align: center;
    padding: 56px 24px;
    border-radius: var(--r-xl);
    background: var(--surface);
    border: 2px dashed color-mix(in srgb, var(--accent) 35%, var(--separator));
    color: inherit;
    cursor: pointer;
    transition:
      border-color 0.2s,
      background-color 0.2s,
      transform 0.2s var(--ease);
  }
  .drop.over {
    border-color: var(--accent);
    background: var(--accent-soft);
    transform: scale(1.01);
  }
  .art {
    display: grid;
    place-items: center;
    width: 80px;
    height: 80px;
    border-radius: 24px;
    background: var(--accent-soft);
    color: var(--accent);
    margin-bottom: 12px;
  }
  .btn-like {
    margin-top: 16px;
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    padding: 0 18px;
    border-radius: var(--r);
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 600;
  }
  .bar {
    width: min(280px, 80%);
    height: 6px;
    border-radius: 3px;
    background: var(--fill);
    overflow: hidden;
    margin-top: 8px;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 0.2s;
  }
  .recent {
    margin-top: 28px;
  }
  .link {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 16px;
    padding: 6px 6px 6px 14px;
    border-radius: var(--r-lg);
    background: var(--surface);
    color: var(--text-2);
  }
  .link input {
    flex: 1;
    min-width: 0;
    height: 36px;
    border: 0;
    background: none;
    color: var(--text);
    font-size: 16px;
    outline: none;
  }
  .link-hint {
    color: var(--text-3);
    margin: 6px 4px 0;
  }
</style>
