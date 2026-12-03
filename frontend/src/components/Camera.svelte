<script>
  // A printer's camera image through the relay in the backend.
  // live: MJPEG stream (detail page), otherwise a still image every `every` seconds, only while visible.
  import { onMount } from 'svelte';
  import Icon from './Icon.svelte';
  import { t } from '../lib/i18n.svelte.js';

  let { printerId, cam = 'main', live = false, every = 6, fallback = '' } = $props();

  let el = $state();
  let src = $state('');
  let failed = $state(false);
  let loaded = $state(false);
  let visible = $state(false);
  let pageVisible = $state(document.visibilityState === 'visible');

  const base = $derived(`/api/printers/${printerId}/cameras/${encodeURIComponent(cam)}`);

  onMount(() => {
    const io = new IntersectionObserver((e) => (visible = e[0].isIntersecting), { rootMargin: '100px' });
    io.observe(el);
    const vis = () => (pageVisible = document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', vis);
    return () => {
      io.disconnect();
      document.removeEventListener('visibilitychange', vis);
    };
  });

  $effect(() => {
    const on = visible && pageVisible;
    if (!on) {
      if (live) src = ''; // close the stream so the relay can go to sleep
      return;
    }
    failed = false;
    if (live) {
      src = `${base}/stream.mjpeg?t=${Date.now()}`;
      return;
    }
    const load = () => (src = `${base}/snapshot.jpg?t=${Date.now()}`);
    load();
    const id = setInterval(load, every * 1000);
    return () => clearInterval(id);
  });

  function onError() {
    failed = true;
    loaded = false;
    if (live && visible) setTimeout(() => (src = `${base}/stream.mjpeg?t=${Date.now()}`), 5000);
  }
</script>

<div class="cam" bind:this={el} class:live>
  {#if src}
    <img {src} alt="" onload={() => ((loaded = true), (failed = false))} onerror={onError} class:hidden={!loaded} />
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
  {#if live && loaded}<span class="badge">LIVE</span>{/if}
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
  }
</style>
