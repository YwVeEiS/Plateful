<script>
  // Model search on Printables (public API). Tapping opens the model like a pasted link.
  // MakerWorld and Thingiverse block server queries; for them there are buttons that open their search in the browser.
  import Page from '../components/Page.svelte';
  import Name from '../components/Name.svelte';
  import Icon from '../components/Icon.svelte';
  import Button from '../components/Button.svelte';
  import Segmented from '../components/Segmented.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import LinkImport from '../components/LinkImport.svelte';
  import { get } from '../lib/api.js';
  import { t, errorText, i18n } from '../lib/i18n.svelte.js';
  import { route, go } from '../lib/router.svelte.js';

  const initial = route.query.q || '';
  let q = $state(initial);
  let order = $state(route.query.order || 'best');
  let items = $state([]);
  let total = $state(0);
  let more = $state(false);
  let loading = $state(false);
  let error = $state(null);
  let searched = $state('');
  let openLink = $state(null);
  let packed = $state(null);
  let noImg = $state({});

  const orders = [
    { value: 'best', label: t('search.best') },
    { value: 'popular', label: t('search.popular') },
    { value: 'new', label: t('search.new') },
  ];

  let seq = 0;
  async function run(append = false) {
    const query = (append ? searched : q).trim();
    if (!query) return;
    const my = ++seq;
    loading = true;
    error = null;
    try {
      const offset = append ? items.length : 0;
      const r = await get(
        `/import/search?q=${encodeURIComponent(query)}&order=${order}&offset=${offset}&lang=${i18n.lang}`,
      );
      if (my !== seq) return;
      items = append ? [...items, ...r.items.filter((x) => !items.some((y) => y.id === x.id))] : r.items;
      total = r.total;
      more = r.more;
      searched = query;
    } catch (e) {
      if (my === seq) error = e;
    } finally {
      if (my === seq) loading = false;
    }
  }

  function submit(e) {
    e.preventDefault();
    const query = q.trim();
    if (!query) return;
    if (/^https?:\/\//i.test(query)) {
      openLink = query;
      return;
    }
    if (query === searched) run();
    else go(`/search?q=${encodeURIComponent(query)}&order=${order}`, { replace: true }); // reloads the page
  }

  function setOrder(v) {
    order = v;
    if (searched) go(`/search?q=${encodeURIComponent(searched)}&order=${v}`, { replace: true });
  }

  if (initial.trim()) run();

  function count(n) {
    if (n == null) return '';
    return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1).replace('.', ',')}k` : String(n);
  }

  const enc = (s) => encodeURIComponent(s);
</script>

<LinkImport bind:url={openLink} bind:packed />

<Page title={t('search.title')} backTo="/print" backLabel={t('print.title')} wide>
  <form class="bar" onsubmit={submit} role="search">
    <Icon name="search" size={18} stroke={2} />
    <input
      type="search"
      bind:value={q}
      placeholder={t('search.placeholder')}
      aria-label={t('search.placeholder')}
      autocomplete="off"
      enterkeyhint="search"
    />
    <Button size="sm" type="submit" disabled={!q.trim()}>{t('search.go')}</Button>
  </form>
  <div class="order"><Segmented options={orders} value={order} onchange={setOrder} label={t('search.order')} /></div>

  {#if error}
    <EmptyState icon="wifi-off" title={errorText(error)}>
      <Button kind="secondary" onclick={() => run()}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if searched && !items.length && !loading}
    <EmptyState icon="search" title={t('search.none', { q: searched })} />
  {:else if !searched && !loading}
    <EmptyState icon="search" title={t('search.start_title')} text={t('search.start_text')} />
  {/if}

  {#if items.length}
    <p class="caption count">{t('search.count', { n: total.toLocaleString() })}</p>
    <ul class="grid">
      {#each items as it (it.id)}
        <li>
          <button type="button" class="card" onclick={() => (openLink = it.url)}>
            <span class="img">
              {#if it.cover && !noImg[it.id]}
                <img
                  src={it.cover}
                  alt=""
                  loading="lazy"
                  referrerpolicy="no-referrer"
                  onerror={() => (noImg[it.id] = true)}
                />
              {:else}
                <Icon name="cube" size={30} />
              {/if}
            </span>
            <span class="name"><Name name={it.title} /></span>
            <span class="sub">
              {#if it.author}<span class="who">{it.author}</span>{/if}
              <span class="nums">♥ {count(it.likes)} · ↓ {count(it.downloads)}</span>
            </span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}

  {#if loading}
    <p class="loading"><span class="spin"></span>{t('search.loading')}</p>
  {:else if more}
    <div class="more"><Button kind="gray" onclick={() => run(true)}>{t('search.more')}</Button></div>
  {/if}

  <div class="elsewhere">
    <p class="caption">{t('search.elsewhere')}</p>
    <div class="links">
      <Button
        kind="gray"
        size="sm"
        href={`https://makerworld.com/search/models?keyword=${enc(searched || q)}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        MakerWorld
      </Button>
      <Button
        kind="gray"
        size="sm"
        href={`https://space.snapmaker.com/en/search/featured?keyword=${enc(searched || q)}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Snapmaker Space
      </Button>
      <Button
        kind="gray"
        size="sm"
        href={`https://www.makeronline.com/en/search/modelList?keyword=${enc(searched || q)}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        MakerOnline
      </Button>
      <Button
        kind="gray"
        size="sm"
        href={`https://www.thingiverse.com/search?q=${enc(searched || q)}&type=things`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Thingiverse
      </Button>
      <Button
        kind="gray"
        size="sm"
        href={`https://www.printables.com/search/models?q=${enc(searched || q)}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Printables
      </Button>
    </div>
  </div>
</Page>

<style>
  .bar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 6px 6px 14px;
    border-radius: var(--r-lg);
    background: var(--surface);
    color: var(--text-2);
  }
  .bar input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: none;
    color: var(--text);
    font: inherit;
    font-size: 17px;
    padding: 8px 0;
    outline: none;
  }
  .order {
    margin: 12px 0 16px;
    max-width: 420px;
  }
  .count {
    color: var(--text-2);
    margin: 0 4px 10px;
  }
  .grid {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
    gap: 14px;
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: 3px;
    width: 100%;
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .img {
    display: grid;
    place-items: center;
    aspect-ratio: 4 / 3;
    border-radius: var(--r);
    overflow: hidden;
    background: var(--surface);
    color: var(--text-3);
    margin-bottom: 5px;
    transition: transform 0.2s var(--ease);
  }
  .card:hover .img {
    transform: scale(1.02);
  }
  .img img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .name {
    font-weight: 600;
    font-size: 15px;
    line-height: 1.25;
  }
  .sub {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: var(--text-2);
  }
  .who {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .nums {
    flex: none;
    font-variant-numeric: tabular-nums;
  }
  .loading {
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 10px;
    color: var(--text-2);
    padding: 20px 0;
  }
  .spin {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .more {
    display: flex;
    justify-content: center;
    margin: 18px 0;
  }
  .elsewhere {
    margin: 28px 0 8px;
    text-align: center;
  }
  .elsewhere .caption {
    color: var(--text-2);
  }
  .links {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
    margin-top: 8px;
  }
</style>
