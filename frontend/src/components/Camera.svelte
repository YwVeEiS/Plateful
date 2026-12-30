<script>
  // A printer's camera image through the relay in the backend.
  // live: MJPEG stream read with fetch (lib/camstream.js), each frame decoded off-screen and then swapped in (no
  // flicker, no frame lag); a stuck stream greys the badge and reconnects. Fewer frames on mobile data. While the
  // stream brings no picture, still images fill in (grey badge) so the picture never goes dark.
  // Otherwise a still image every `every` seconds, preloaded before it replaces the old one; both only while visible.
  // A still that doesn't come within STILL_TIMEOUT_MS counts as failed: no endless spinner.
  import { onMount } from 'svelte';
  import Icon from './Icon.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { pickFps, backoff, readStream, STALL_MS, RECONNECT_MS, STILL_TIMEOUT_MS } from '../lib/camstream.js';

  let { printerId, cam = 'main', live = false, every = 6, fallback = '' } = $props();

  let el = $state();
  let src = $state('');
  let failed = $state(false);
  let loaded = $state(false);
  let stale = $state(false);
  let onStills = $state(false); // live view showing still images while the stream doesn't work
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
    let streamed = false; // a frame of the current attempt is on screen
    let stills = null; // stop function of the still-image fallback

    // still images while the stream brings nothing (old relay, refused by the browser, silent camera)
    function startStillsFallback() {
      if (stills || stop) return;
      stills = startStills(base, 2);
      onStills = true;
    }

    function stopStills() {
      stills?.();
      stills = null;
      onStills = false;
    }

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
        stopStills();
        streamed = true;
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
      if (quiet > STALL_MS) {
        if (loaded) stale = true;
        if (!streamed) startStillsFallback(); // open, but silent
      }
      if (quiet > RECONNECT_MS) ctl?.abort(); // silently stuck: open it again
    }, 1000);

    (async () => {
      while (!stop) {
        ctl = new AbortController();
        since = Date.now();
        streamed = false;
        try {
          // raw: octet-stream instead of multipart/x-mixed-replace, which WebKit's fetch rejects
          await readStream(`${base}/stream.mjpeg?fps=${fps}&raw=1`, { signal: ctl.signal, onFrame: show });
        } catch {
          /* gone or aborted: wait, then again */
        }
        if (stop) return;
        if (!streamed && !busy) startStillsFallback();
        if (loaded || busy)
          stale = true; // busy: a frame is still being decoded
        else if (!stills) failed = true;
        await new Promise((r) => setTimeout(r, backoff(tries++)));
      }
    })();

    return () => {
      stop = true;
      clearInterval(watch);
      ctl?.abort();
      stopStills();
    };
  }

  function startStills(base, every) {
    let stop = false;
    let inFlight = null; // one request at a time: a slow camera doesn't pile them up
    let deadline;
    const miss = () => {
      if (!stop && !loaded) failed = true; // a missed picture keeps the last one
    };
    const load = () => {
      if (inFlight) return;
      const url = `${base}/snapshot.jpg?t=${Date.now()}`;
      const img = (inFlight = new Image());
      const done = () => {
        clearTimeout(deadline);
        inFlight = null;
      };
      img.onload = () => {
        done();
        if (!stop) shown(url); // cached by now: the swap doesn't flicker
      };
      img.onerror = () => {
        done();
        miss();
      };
      deadline = setTimeout(() => {
        img.onload = img.onerror = null;
        img.src = ''; // give up on it (camera that never answers)
        done();
        miss();
      }, STILL_TIMEOUT_MS);
      img.src = url;
    };
    load();
    const id = setInterval(load, every * 1000);
    return () => {
      stop = true;
      clearInterval(id);
      clearTimeout(deadline);
      if (inFlight) inFlight.onload = inFlight.onerror = null;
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
  {#if live && loaded}<span class="badge" class:stale={stale || onStills} data-testid="cam-badge">LIVE</span>{/if}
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
