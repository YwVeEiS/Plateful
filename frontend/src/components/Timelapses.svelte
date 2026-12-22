<script>
  // A printer's timelapses: list (preview image, date, size), tap = view.
  // The backend only downloads the video from the printer when viewing (Bambu AVI becomes MP4), that takes a moment.
  // "To gallery" copies a video into the timelapse gallery by hand (after a print that happens by itself).
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';
  import { get, post, del } from '../lib/api.js';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { go } from '../lib/router.svelte.js';

  let { printerId, open = $bindable(false) } = $props();

  let items = $state(null);
  let error = $state(null);
  let current = $state(null); // video being watched
  let status = $state(null); // working | ready | failed
  let url = $state('');
  let busy = $state(false);
  let noThumb = $state({});
  let poll;

  const enc = encodeURIComponent;

  async function load(fresh = false) {
    error = null;
    try {
      items = (await get(`/printers/${printerId}/timelapses${fresh ? '?fresh=1' : ''}`)).timelapses;
    } catch (e) {
      error = e;
      items = items ?? [];
    }
  }

  $effect(() => {
    if (open && items === null) load();
  });

  function size(b) {
    if (!b) return '';
    return b >= 1e9 ? `${(b / 1e9).toFixed(1).replace('.', ',')} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`;
  }

  function when(it) {
    if (!it.modified) return '';
    return formatDate(new Date(it.modified * 1000).toISOString(), { time: true });
  }

  function title(it) {
    // printers often name videos "Model_PLA_1h25m_20260313152041.mp4" or "video_2026-…avi"
    const base = it.name.replace(/\.[^.]+$/, '');
    if (/^video_\d{4}-/.test(base)) return t('timelapse.untitled');
    return base.replace(/_\d{14}$/, '').replace(/_/g, ' ');
  }

  async function show(it) {
    current = it;
    url = '';
    status = 'working';
    clearTimeout(poll);
    await step();
  }

  async function step() {
    const it = current;
    if (!it) return;
    try {
      const r = await post(`/printers/${printerId}/timelapses/prepare?name=${enc(it.name)}`);
      if (current !== it) return;
      status = r.status;
      if (r.status === 'ready') {
        url = r.url;
        it.ready = true;
      } else if (r.status === 'failed') {
        error = r.error;
      } else {
        poll = setTimeout(step, 1500);
      }
    } catch (e) {
      if (current === it) {
        status = 'failed';
        error = e;
      }
    }
  }

  function back() {
    clearTimeout(poll);
    current = null;
    status = null;
    error = null;
  }

  async function remove() {
    if (!confirm(t('timelapse.delete_confirm'))) return;
    busy = true;
    try {
      await del(`/printers/${printerId}/timelapses?name=${enc(current.name)}`);
      items = items.filter((x) => x !== current);
      back();
      toast(t('timelapse.deleted'));
    } catch (e) {
      toast(errorText(e));
    } finally {
      busy = false;
    }
  }

  function close() {
    back();
  }

  let saving = $state(false);
  async function toGallery() {
    const it = current;
    if (it.gallery_id) {
      open = false;
      back();
      go('/more/timelapses');
      return;
    }
    saving = true;
    try {
      for (;;) {
        const r = await post('/timelapses/import', { printer_id: printerId, name: it.name });
        if (r.status === 'ready') {
          it.gallery_id = r.id;
          toast(t('timelapse.saved'));
          break;
        }
        if (r.status === 'failed') {
          toast(errorText(r.error));
          break;
        }
        await new Promise((res) => setTimeout(res, 1500));
        if (current !== it || !open) break;
      }
    } catch (e) {
      toast(errorText(e));
    } finally {
      saving = false;
    }
  }
</script>

<Sheet bind:open title={current ? title(current) : t('timelapse.on_printer')} onclose={close}>
  {#if current}
    <div class="player">
      {#if status === 'ready' && url}
        <!-- svelte-ignore a11y_media_has_caption -->
        <video src={url} controls autoplay playsinline loop></video>
      {:else if status === 'failed'}
        <p class="err"><Icon name="warning" size={18} stroke={2} />{errorText(error)}</p>
      {:else}
        <p class="working">
          <span class="spin"></span>{current.convert ? t('timelapse.converting') : t('timelapse.loading')}
        </p>
      {/if}
    </div>
    <p class="meta caption">{when(current)} · {size(current.size)}</p>
  {:else if items === null}
    <p class="working"><span class="spin"></span>{t('common.loading')}</p>
  {:else if error && !items.length}
    <p class="err"><Icon name="wifi-off" size={18} stroke={2} />{errorText(error)}</p>
  {:else if !items.length}
    <p class="empty">{t('timelapse.empty')}</p>
  {:else}
    <ul class="grid">
      {#each items as it (it.name)}
        <li>
          <button type="button" onclick={() => show(it)}>
            <span class="thumb">
              {#if it.thumb && !noThumb[it.name]}
                <img
                  src={`/api/printers/${printerId}/timelapses/thumb?name=${enc(it.name)}`}
                  alt=""
                  loading="lazy"
                  onerror={() => (noThumb[it.name] = true)}
                />
              {:else}
                <Icon name="camera" size={24} />
              {/if}
              <span class="play"><Icon name="play" size={16} stroke={2.4} /></span>
            </span>
            <span class="name"><Name name={title(it)} lines={1} /></span>
            <span class="sub">{when(it)} · {size(it.size)}</span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}
  {#snippet actions()}
    {#if current}
      <div class="acts">
        <Button kind="gray" onclick={back}>
          <Icon name="chevron-left" size={16} stroke={2.4} />{t('timelapse.all')}
        </Button>
        {#if status === 'ready' && url}
          <Button kind="secondary" href={`${url}&download=1`} download>{t('timelapse.download')}</Button>
        {/if}
        <Button kind="secondary" busy={saving} onclick={toGallery}>
          {#if current.gallery_id}<Icon name="check" size={16} stroke={2.4} />{t('timelapse.in_gallery')}{:else}{t(
              'timelapse.to_gallery',
            )}{/if}
        </Button>
        <Button kind="danger" {busy} onclick={remove}>{t('timelapse.delete')}</Button>
      </div>
    {:else if items?.length}
      <div class="acts">
        <Button kind="gray" onclick={() => load(true)}>
          <Icon name="refresh" size={16} stroke={2.2} />{t('timelapse.refresh')}
        </Button>
      </div>
    {/if}
  {/snippet}
</Sheet>

<style>
  .grid {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
  }
  .grid button {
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
  .play {
    position: absolute;
    right: 8px;
    bottom: 8px;
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    background: rgb(0 0 0 / 55%);
    color: #fff;
  }
  .name {
    font-size: 15px;
    font-weight: 600;
  }
  .sub,
  .meta {
    font-size: 12px;
    color: var(--text-2);
  }
  .meta {
    text-align: center;
    margin: 8px 0 0;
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
  .working,
  .err,
  .empty {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-2);
    padding: 24px 0;
  }
  .player .working,
  .player .err {
    color: #ddd;
  }
  .err {
    color: var(--danger);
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
