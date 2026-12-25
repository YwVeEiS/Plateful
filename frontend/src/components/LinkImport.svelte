<script>
  // Open from link: recognises the site (Printables, MakerWorld, Snapmaker Space, MakerOnline, Thingiverse, direct link), shows title and image
  // and the downloadable files. Tapping loads the file into the library and goes on to the print flow.
  // Sites that only download in the browser (sign-in, Cloudflare) get a button to open them and the hint to drop the file.
  import Sheet from './Sheet.svelte';
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Button from './Button.svelte';
  import { post } from '../lib/api.js';
  import { t, errorText, i18n } from '../lib/i18n.svelte.js';
  import { go } from '../lib/router.svelte.js';
  import { appPlatform } from '../lib/nativeapp.js';
  import { browserSteps } from '../lib/sharehint.js';

  // url set = resolve the link; packed set = result of a dropped ZIP ({pack, name, entries})
  let { url = $bindable(null), packed = $bindable(null) } = $props();

  let info = $state(null);
  let error = $state(null);
  let loading = $state(''); // ref or entry that is loading right now
  let pack = $state(null); // {pack, name, entries}
  let open = $state(false);

  let seq = 0;
  $effect(() => {
    if (!url) return;
    const my = ++seq;
    open = true;
    info = null;
    error = null;
    pack = null;
    loading = '';
    // the language the app runs in: MakerWorld and Printables answer in it where they can
    post('/import/resolve', { url, lang: i18n.lang })
      .then((r) => my === seq && (info = r))
      .catch((e) => my === seq && (error = e));
  });

  $effect(() => {
    if (!packed) return;
    seq++;
    open = true;
    error = null;
    loading = '';
    info = { files: [] };
    pack = packed;
  });

  function close() {
    seq++;
    open = false;
    url = null;
    packed = null;
  }

  function size(b) {
    if (!b) return '';
    return b > 1e6 ? `${(b / 1e6).toFixed(1).replace('.', ',')} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`;
  }

  function done(r) {
    if (r.file) {
      close();
      go(`/print/${r.file.id}`);
    } else if (r.pack) {
      pack = r;
    }
  }

  async function take(f) {
    if (loading) return;
    loading = f.ref;
    error = null;
    try {
      done(await post('/import/fetch', { url: info.url, ref: f.ref, lang: i18n.lang }));
    } catch (e) {
      error = e;
    } finally {
      loading = '';
    }
  }

  async function takeEntry(e) {
    if (loading) return;
    loading = `entry-${e.entry}`;
    error = null;
    try {
      done(await post('/import/fetch', { pack: pack.pack, entry: e.entry }));
    } catch (err) {
      error = err;
    } finally {
      loading = '';
    }
  }

  // Sites that only download in the browser: steps open → (sign in) → download → hand the file over
  // (Share in the Android app, otherwise drop/choose); Snapmaker's slicer button opens the apps directly
  const platform = appPlatform();
  const steps = $derived(info?.needs_browser ? browserSteps(info.source, platform) : null);

  const sourceName = $derived(
    {
      printables: 'Printables',
      makerworld: 'MakerWorld',
      snapmaker: 'Snapmaker Space',
      makeronline: 'MakerOnline',
      thingiverse: 'Thingiverse',
      direct: '',
    }[info?.source] ?? '',
  );
</script>

<Sheet {open} title={pack ? pack.name : info?.title || sourceName || t('link.title')} onclose={close}>
  {#if !info && !error}
    <p class="muted">{t('link.resolving')}</p>
  {:else if info}
    {#if info.cover || info.author || info.license}
      <div class="head">
        {#if info.cover}<img src={info.cover} alt="" referrerpolicy="no-referrer" />{/if}
        <div class="meta">
          {#if sourceName}<span class="source">{sourceName}</span>{/if}
          {#if info.author}<span>{t('link.by', { name: info.author })}</span>{/if}
          {#if info.license}<span class="muted">{info.license}</span>{/if}
        </div>
      </div>
    {/if}

    {#if pack}
      <List header={t('link.pack_choose', { n: pack.entries.length })}>
        {#each pack.entries as e (e.entry)}
          <Row
            icon="cube"
            title={e.name}
            subtitle={e.path !== e.name ? e.path : size(e.size)}
            value={loading === `entry-${e.entry}` ? t('link.loading') : ''}
            onclick={() => takeEntry(e)}
            disabled={!!loading}
          />
        {/each}
      </List>
    {:else if info.needs_browser}
      <p class="hint">{t(`link.${info.reason}`)}</p>
      {#if steps}
        <ol class="steps">
          {#each steps.steps as k (k)}<li>{t(`link.${k}`, { site: sourceName })}</li>{/each}
        </ol>
      {/if}
      <div class="acts">
        <Button kind="secondary" href={info.link} target="_blank" rel="noopener noreferrer">
          {t('link.open_site', { site: sourceName })}
        </Button>
        {#if info.reason === 'makerworld_login'}
          <Button kind="plain" href="#/more/accounts" onclick={close}>{t('link.connect_makerworld')}</Button>
        {/if}
      </div>
      {#if steps}
        <p class="hint note">{t(`link.${steps.note}`)}</p>
      {/if}
    {:else}
      <List header={info.files.length > 1 ? t('link.choose') : ''}>
        {#each info.files as f (f.ref)}
          <Row
            icon="cube"
            title={f.name || t('link.profile')}
            subtitle={[f.note, f.materials > 1 ? t('link.filaments', { n: f.materials }) : '', size(f.size)]
              .filter(Boolean)
              .join(' · ')}
            value={loading === f.ref ? t('link.loading') : ''}
            onclick={() => take(f)}
            disabled={!!loading}
          />
        {/each}
      </List>
    {/if}
  {/if}
  {#if error}
    <p class="error">{errorText(error)}</p>
    {#if error.code === 'makerworld_token'}
      <Button kind="plain" href="#/more/accounts" onclick={close}>{t('link.connect_makerworld')}</Button>
    {/if}
  {/if}
</Sheet>

<style>
  .head {
    display: flex;
    gap: 14px;
    align-items: center;
    margin-bottom: 14px;
  }
  .head img {
    width: 96px;
    height: 72px;
    object-fit: cover;
    border-radius: var(--r-sm);
    background: var(--fill);
    flex: none;
  }
  .meta {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    font-size: 14px;
  }
  .source {
    font-weight: 600;
  }
  .muted {
    color: var(--text-2);
  }
  .hint {
    color: var(--text-2);
    margin: 0 0 14px;
  }
  .steps {
    margin: 0 0 16px;
    padding-left: 22px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    overflow-wrap: anywhere;
  }
  .steps li::marker {
    font-weight: 600;
  }
  .note {
    margin: 14px 0 0;
    font-size: 14px;
  }
  .acts {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
  .error {
    color: var(--danger);
    margin: 12px 0 0;
  }
</style>
