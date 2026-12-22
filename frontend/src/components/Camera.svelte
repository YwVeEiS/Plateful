<script>
  // A printer's camera image through the relay in the backend.
  // live: MJPEG stream read with fetch (lib/camstream.js), each frame decoded off-screen and then swapped in (no
  // flicker, no frame lag); a stuck stream greys the badge and reconnects. Fewer frames on mobile data.
  // Otherwise a still image every `every` seconds, preloaded before it replaces the old one; both only while visible.
  import { onMount } from 'svelte';
  import Icon from './Icon.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { pickFps, backoff, readStream, STALL_MS, RECONNECT_MS } from '../lib/camstream.js';

  let { printerId, cam = 'main', live = false, every = 6, fallback = '' } = $props();

  let el = $state();
  let src = $state('');
  let failed = $state(false);
  let loaded = $state(false);
  let stale = $state(false);
  let visible = $state(false);
  let pageVisible = $state(document.visibilityState === 'visible');
  let blobUrl = ''; // object URL on screen (live), freed when the next frame replaces it

  const base = $derived(`/api/printers/${printerId}/cameras/${encodeURIComponent(cam)}`);

  onMount(() => {
    const io = new IntersectionObserver((e) => (visible = e[0].isIntersecting), { rootMargin: '100px' });
    io.observe(el);
    const vis = () => (pageVisible = document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', vis);
    return () => {
      io.disconnect();
      document.removeEventListener('visibilitychange', vis);
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  });

  function shown(url) {
    src = url;
    loaded = true;
    failed = false;
    stale = false;
  }

  // the stream closes while hidden (the relay can go to sleep); the last frame stays until the next one comes
  $effect(() => {
    if (!(visible && pageVisible)) return;
    return live ? startLive(base) : startStills(base, every);
  });

  function startLive(base) {
    const fps = pickFps();
    let stop = false;
    let ctl = null;
    let tries = 0;
    let since = Date.now(); // last frame or (re)connect
    let pending = null;
    let busy = false;

    async function show(bytes) {
      pending = bytes; // only the newest frame matters
      if (busy) return;
      busy = true;
      while (pending && !stop) {
        const url = URL.createObjectURL(new Blob([pending], { type: 'image/jpeg' }));
        pending = null;
        try {
          const img = new Image();
          img.src = url;
          await img.decode();
        } catch {
          URL.revokeObjectURL(url);
          continue;
        }
        if (stop) {
          URL.revokeObjectURL(url);
          break;
        }
        const old = blobUrl;
        blobUrl = url;
        shown(url);
        if (old) setTimeout(() => URL.revokeObjectURL(old), 1000); // after the <img> has switched
        since = Date.now();
        tries = 0;
      }
      busy = false;
    }

    const watch = setInterval(() => {
      const quiet = Date.now() - since;
      if (loaded && quiet > STALL_MS) stale = true;
      if (quiet > RECONNECT_MS) ctl?.abort(); // silently stuck: open it again
    }, 1000);

    (async () => {
      while (!stop) {
        ctl = new AbortController();
        since = Date.now();
        try {
          await readStream(`${base}/stream.mjpeg?fps=${fps}`, { signal: ctl.signal, onFrame: show });
        } catch {
          /* gone or aborted: wait, then again */
        }
        if (stop) return;
        if (loaded || busy)
          stale = true; // busy: a frame is still being decoded
        else failed = true;
        await new Promise((r) => setTimeout(r, backoff(tries++)));
      }
    })();

    return () => {
      stop = true;
      clearInterval(watch);
      ctl?.abort();
    };
  }

  function startStills(base, every) {
    let stop = false;
    const load = () => {
      const url = `${base}/snapshot.jpg?t=${Date.now()}`;
      const img = new Image();
      img.onload = () => !stop && shown(url); // cached by now: the swap doesn't flicker
      img.onerror = () => {
        if (!stop && !loaded) failed = true; // a missed picture keeps the last one
      };
      img.src = url;
    };
    load();
    const id = setInterval(load, every * 1000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }
</script>

<div class="cam" bind:this={el} class:live>
  {#if src}
    <img {src} alt="" class:hidden={!loaded} />
  {/if}
  {#if !loaded}
    {#if fallback}
      <img src={fallback} alt="" class="fallback" />
    {:else}
      <div class="placeholder">
        {#if failed}
          <Icon name="camera" size={28} stroke={1.6} />
          <span>{t('printers.camera_off')}</span>
        {:else}
          <span class="spin"></span>
        {/if}
      </div>
    {/if}
  {/if}
  {#if live && loaded}<span class="badge" class:stale data-testid="cam-badge">LIVE</span>{/if}
</div>

<style>
  .cam {
    position: relative;
    width: 100%;
    aspect-ratio: 16 / 9;
    background: #111;
    overflow: hidden;
    border-radius: var(--r);
  }
  .cam.live {
    border-radius: var(--r-lg);
  }
  img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  img.hidden {
    opacity: 0;
  }
  .fallback {
    object-fit: contain;
    padding: 8%;
    background: var(--fill);
  }
  .placeholder {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 6px;
    color: #9a9aa0;
    font-size: 13px;
  }
  .spin {
    width: 22px;
    height: 22px;
    border-radius: 50%;
    border: 2px solid #9a9aa0;
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .badge {
    position: absolute;
    top: 10px;
    left: 10px;
    padding: 2px 8px;
    border-radius: 6px;
    background: rgba(255, 59, 48, 0.9);
    color: #fff;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    transition: background 0.3s;
  }
  .badge.stale {
    background: rgba(120, 120, 128, 0.85);
  }
</style>
