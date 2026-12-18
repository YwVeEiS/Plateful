<script>
  // Timelapse gallery: the server's copies of all printers' timelapses, linked to the print.
  // Filter by printer and favorites (?job=<id> shows the videos of one print), tap = play, star, download,
  // share, delete (the copy; "also on the printer" optional).
  import Page from '../components/Page.svelte';
  import Segmented from '../components/Segmented.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Sheet from '../components/Sheet.svelte';
  import Button from '../components/Button.svelte';
  import Switch from '../components/Switch.svelte';
  import Icon from '../components/Icon.svelte';
  import Name from '../components/Name.svelte';
  import { get, patch, del } from '../lib/api.js';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { route, go } from '../lib/router.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';

  let data = $state(null);
  let error = $state(null);
  let show = $state('all'); // all | fav
  let printer = $state(route.query.printer || 'all');
  const job = $derived(route.query.job || '');
  let noThumb = $state({});

  let current = $state(null); // video being watched
  let open = $state(false);
  let asking = $state(false); // delete question
  let remote = $state(false);
  let busy = $state(false);

  const showOptions = [
    { value: 'all', label: t('gallery.all') },
    { value: 'fav', label: t('gallery.favorites') },
  ];
  const printerOptions = $derived([
    { value: 'all', label: t('gallery.all_printers') },
    ...(data?.printers || []).map((p) => ({ value: String(p.id), label: p.name })),
  ]);

  let seq = 0;
  async function load() {
    const my = ++seq;
    error = null;
    const q = new URLSearchParams();
    if (printer !== 'all') q.set('printer_id', printer);
    if (show === 'fav') q.set('favorite', '1');
    if (job) q.set('job_id', job);
    try {
      const r = await get(`/timelapses?${q}`);
      if (my === seq) data = r;
    } catch (e) {
      if (my === seq) {
        error = e;
        data ??= { timelapses: [], printers: [] };
      }
    }
  }

  $effect(() => {
    void [show, printer, job];
    load();
  });

  function title(it) {
    return it.name || t('timelapse.untitled');
  }

  function length(sec) {
    if (sec == null || !isFinite(sec)) return '';
    const s = Math.max(1, Math.round(sec));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const ss = String(s % 60).padStart(2, '0');
    return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
  }

  function size(b) {
    if (!b) return '';
    return b >= 1e9 ? `${(b / 1e9).toFixed(1).replace('.', ',')} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`;
  }

  function sub(it) {
    return [it.printer_name, formatDate(it.recorded_at, { time: true })].filter(Boolean).join(' · ');
  }

  function play(it) {
    current = it;
    asking = false;
    remote = false;
    open = true;
  }

  async function star(it) {
    try {
      const r = await patch(`/timelapses/${it.id}`, { favorite: !it.favorite });
      it.favorite = r.favorite;
      if (show === 'fav' && !r.favorite) data.timelapses = data.timelapses.filter((x) => x.id !== it.id);
    } catch (e) {
      toast(errorText(e));
    }
  }

  const canShareFiles =
    typeof navigator !== 'undefined' &&
    !!navigator.canShare &&
    (() => {
      try {
        return navigator.canShare({ files: [new File([''], 'a.mp4', { type: 'video/mp4' })] });
      } catch {
        return false;
      }
    })();

  async function share() {
    const it = current;
    busy = true;
    try {
      const blob = await (await fetch(it.video_url, { credentials: 'same-origin' })).blob();
      const file = new File([blob], `${(title(it) || 'timelapse').replace(/[\\/:*?"<>|]/g, '_')}.mp4`, {
        type: 'video/mp4',
      });
      await navigator.share({ files: [file], title: title(it) });
    } catch (e) {
      if (e?.name !== 'AbortError') toast(errorText(e));
    } finally {
      busy = false;
    }
  }

  async function remove() {
    busy = true;
    try {
      await del(`/timelapses/${current.id}${remote ? '?remote=1' : ''}`);
      data.timelapses = data.timelapses.filter((x) => x.id !== current.id);
      open = false;
      current = null;
      toast(t('gallery.deleted'));
    } catch (e) {
      toast(errorText(e));
    } finally {
      busy = false;
    }
  }
</script>

<Page title={t('gallery.title')} backTo="/more" backLabel={t('more.title')} wide>
  <div class="filters">
    <Segmented options={showOptions} bind:value={show} label={t('gallery.show')} />
    {#if printerOptions.length > 2}
      <Segmented options={printerOptions} bind:value={printer} label={t('gallery.printer')} />
    {/if}
    {#if job}
      <div class="jobbar">
        <span>{t('gallery.for_job')}</span>
        <Button kind="plain" size="sm" onclick={() => go('/more/timelapses', { replace: true })}>
          {t('gallery.show_all')}
        </Button>
      </div>
    {/if}
  </div>

  {#if data === null}
    <p class="working"><span class="spin"></span>{t('common.loading')}</p>
  {:else if error && !data.timelapses.length}
    <EmptyState icon="wifi-off" title={errorText(error)}>
      <Button kind="secondary" onclick={load}>{t('common.retry')}</Button>
    </EmptyState>
  {:else if !data.timelapses.length}
    <EmptyState
      icon="camera"
      title={t('gallery.empty_title')}
      text={show === 'fav' ? t('gallery.empty_fav') : t('gallery.empty_text')}
    />
  {:else}
    <ul class="grid">
      {#each data.timelapses as it (it.id)}
        <li>
          <button type="button" class="card" onclick={() => play(it)}>
            <span class="thumb">
              {#if it.thumb_url && !noThumb[it.id]}
                <img src={it.thumb_url} alt="" loading="lazy" onerror={() => (noThumb[it.id] = true)} />
              {:else}
                <Icon name="camera" size={24} />
              {/if}
              {#if it.seconds}<span class="len">{length(it.seconds)}</span>{/if}
              <span class="play"><Icon name="play" size={16} stroke={2.4} /></span>
            </span>
            <span class="name"><Name name={title(it)} lines={1} /></span>
            <span class="sub">{sub(it)}</span>
          </button>
          <button
            type="button"
            class="star"
            class:on={it.favorite}
            onclick={() => star(it)}
            aria-pressed={it.favorite}
            aria-label={it.favorite ? t('gallery.unfavorite') : t('gallery.favorite')}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
              <path d="M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" />
            </svg>
          </button>
        </li>
      {/each}
    </ul>
  {/if}

  {#if data}
    <p class="note caption">
      {t('gallery.keep_note', { days: data.keep_days ?? 90, gb: data.max_gb ?? 20 })}
      {#if session.local}{t('gallery.local_note')}{/if}
    </p>
  {/if}
</Page>

<Sheet
  bind:open
  title={current ? (asking ? t('gallery.delete_title') : title(current)) : ''}
  onclose={() => (current = null)}
>
  {#if current && asking}
    <p class="ask">{t('gallery.delete_text')}</p>
    {#if current.printer_id}
      <label class="remote">
        <span>{t('gallery.delete_remote')}</span>
        <Switch bind:checked={remote} label={t('gallery.delete_remote')} />
      </label>
    {/if}
  {:else if current}
    <div class="player">
      <!-- svelte-ignore a11y_media_has_caption -->
      <video src={current.video_url} controls autoplay playsinline loop></video>
    </div>
    <p class="meta caption">
      {[sub(current), length(current.seconds), size(current.size)].filter(Boolean).join(' · ')}
    </p>
  {/if}
  {#snippet actions()}
    {#if current && asking}
      <div class="acts">
        <Button kind="gray" onclick={() => (asking = false)}>{t('common.cancel')}</Button>
        <Button kind="danger" {busy} onclick={remove}>{t('gallery.delete')}</Button>
      </div>
    {:else if current}
      <div class="acts">
        <Button kind="gray" onclick={() => star(current)}>
          {current.favorite ? t('gallery.unfavorite') : t('gallery.favorite')}
        </Button>
        <Button kind="secondary" href={`${current.video_url}?download=1`} download>{t('gallery.download')}</Button>
        {#if canShareFiles}
          <Button kind="secondary" {busy} onclick={share}>{t('gallery.share')}</Button>
        {/if}
        <Button kind="danger" onclick={() => (asking = true)}>{t('gallery.delete')}</Button>
      </div>
    {/if}
  {/snippet}
</Sheet>

<style>
  .filters {
    display: grid;
    gap: 10px;
    margin-bottom: 16px;
  }
  .jobbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 15px;
    color: var(--text-2);
  }
  .grid {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 14px 12px;
  }
  li {
    position: relative;
    min-width: 0;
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
    text-align: left;
    cursor: pointer;
    font: inherit;
  }
  .thumb {
    position: relative;
    display: grid;
    place-items: center;
    aspect-ratio: 16 / 9;
    border-radius: 12px;
    overflow: hidden;
    background: var(--fill);
    color: var(--text-3);
    margin-bottom: 4px;
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .play,
  .len {
    position: absolute;
    bottom: 8px;
    background: rgb(0 0 0 / 55%);
    color: #fff;
  }
  .play {
    right: 8px;
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 50%;
  }
  .len {
    left: 8px;
    padding: 2px 6px;
    border-radius: 6px;
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }
  .star {
    position: absolute;
    top: 6px;
    right: 6px;
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border: 0;
    border-radius: 50%;
    background: rgb(0 0 0 / 45%);
    color: #fff;
    cursor: pointer;
  }
  .star path {
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linejoin: round;
  }
  .star.on {
    color: #ffcc00;
  }
  .star.on path {
    fill: currentColor;
  }
  .name {
    font-size: 15px;
    font-weight: 600;
  }
  .sub,
  .meta {
    font-size: 12px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .sub {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .meta {
    text-align: center;
    margin: 8px 0 0;
  }
  .note {
    margin: 20px 4px 0;
    color: var(--text-2);
  }
  .player {
    display: grid;
    place-items: center;
    min-height: 200px;
    border-radius: 12px;
    overflow: hidden;
    background: #000;
  }
  video {
    width: 100%;
    max-height: 60vh;
    display: block;
  }
  .ask {
    margin: 0 0 12px;
    color: var(--text-2);
  }
  .remote {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .remote span {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .working {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-2);
    padding: 24px 0;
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
  .acts {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    justify-content: center;
  }
</style>
