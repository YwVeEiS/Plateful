<script>
  import Nav from './components/Nav.svelte';
  import Icon from './components/Icon.svelte';
  import Button from './components/Button.svelte';
  import LazyPage from './components/LazyPage.svelte';
  import { routes, Printers, Setup, Login, Join, Reset } from './pages/routes.js';
  import { matchRoute, allowed, fallbackPath, segments } from './lib/routematch.js';
  import { warm } from './lib/lazy.svelte.js';
  import { bootDone } from './lib/boot.js';
  import { route, go } from './lib/router.svelte.js';
  import { session, loadSession } from './lib/session.svelte.js';
  import { live, connectLive, disconnectLive } from './lib/live.svelte.js';
  import { toasts } from './lib/ui.svelte.js';
  import { t, errorText } from './lib/i18n.svelte.js';

  loadSession();

  // no session because the server did not answer: the start splash gives way to the message with "Retry"
  // (otherwise LazyPage removes it once the first page is there)
  $effect(() => {
    if (session.loaded && session.error && !session.user) bootDone();
  });

  // pages are separate chunks: the printer list (start page) loads alongside the session
  if (!location.hash.replace(/^#\/?/, '')) Printers.load().catch(() => {});

  // live channel only for signed-in accounts
  $effect(() => {
    if (session.user) connectLive();
    else disconnectLive();
  });

  // banner only after a few seconds without a connection (short reload pauses go unnoticed);
  // the clock only ticks while the connection is down
  let now = $state(Date.now());
  $effect(() => {
    if (live.connected) return;
    now = Date.now();
    const id = setInterval(() => (now = Date.now()), 1000);
    return () => clearInterval(id);
  });
  const offline = $derived(
    !!session.user && live.everConnected && !live.connected && live.offlineSince && now - live.offlineSince > 4000,
  );

  const top = $derived(route.parts[0] ?? '');

  // page from the register (pages/routes.js)
  const page = $derived(matchRoute(routes, route.parts));
  const pageKey = $derived(page && `${page.route.path}|${page.route.key?.(page.params, route.query) ?? ''}`);

  // pages with a role (admin) only for that role; wish accounts only on their pages
  $effect(() => {
    if (session.user && page && !allowed(page.route, session.user)) {
      go(fallbackPath(page.route, session.user), { replace: true });
    }
  });

  // after sign-in, warm the tab pages in idle moments
  $effect(() => {
    const user = session.user;
    if (!user) return;
    for (const path of ['/', '/print', '/library', '/more']) {
      const r = matchRoute(routes, segments(path))?.route;
      if (r && allowed(r, user)) warm(r.component);
    }
  });

  // a finger or pointer on an in-app link: start loading its page
  function preloadLink(e) {
    const a = e.target.closest?.('a[href^="#/"]');
    if (!a) return;
    const parts = a.getAttribute('href').slice(1).split('?')[0].split('/').filter(Boolean);
    matchRoute(routes, parts)
      ?.route.component.load()
      .catch(() => {});
  }

  // page change: scroll to the top
  $effect(() => {
    route.path;
    window.scrollTo(0, 0);
  });
</script>

{#if !session.loaded}
  <div class="splash"><img src="icon.svg" alt="" width="64" height="64" /></div>
{:else if session.error && !session.user}
  <div class="splash">
    <Icon name="wifi-off" size={44} stroke={1.6} />
    <p class="subhead">{errorText(session.error)}</p>
    <Button kind="secondary" onclick={loadSession}>{t('common.retry')}</Button>
  </div>
{:else if top === 'join' && route.parts[1]}
  <LazyPage page={Join} props={{ code: route.parts[1] }} />
{:else if top === 'reset' && route.parts[1]}
  <LazyPage page={Reset} props={{ token: route.parts[1] }} />
{:else if session.setupNeeded && !session.user}
  <LazyPage page={Setup} />
{:else if !session.user}
  <LazyPage page={Login} />
{:else}
  <Nav />
  <main class="main">
    {#if page && allowed(page.route, session.user)}
      {#key pageKey}
        <LazyPage page={page.route.component} props={page.route.props?.(page.params, route.query)} />
      {/key}
    {/if}
  </main>
{/if}

<svelte:document onpointerover={preloadLink} ontouchstart={preloadLink} />

{#if offline || live.updating}
  <div class="banner" class:info={live.updating} role="status">
    {#if live.updating}
      {t('live.updating')}
    {:else}
      <Icon name="wifi-off" size={16} stroke={2} />
      {t('live.offline')} · {t('live.reconnecting')}
    {/if}
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each toasts as toast (toast.id)}
    <div class="toast" class:error={toast.kind === 'error'}>{toast.text}</div>
  {/each}
</div>

<style>
  .splash {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 16px;
    padding: 24px;
    text-align: center;
    color: var(--text-2);
  }
  .splash img {
    border-radius: 15px;
    animation: breathe 1.6s ease-in-out infinite;
  }
  @keyframes breathe {
    50% {
      transform: scale(0.94);
      opacity: 0.7;
    }
  }
  .main {
    min-height: 100dvh;
    max-width: 100vw;
    min-width: 0;
  }
  @media (min-width: 768px) {
    .main {
      margin-left: var(--sidebar-w);
    }
  }
  .banner {
    position: fixed;
    top: calc(8px + var(--safe-top));
    left: 50%;
    transform: translateX(-50%);
    z-index: 50;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 16px;
    border-radius: 999px;
    background: var(--warning);
    color: #1d1d1f;
    font-size: 14px;
    font-weight: 600;
    box-shadow: var(--shadow);
    white-space: nowrap;
  }
  .banner.info {
    background: var(--accent);
    color: var(--on-accent);
  }
  .toasts {
    position: fixed;
    left: 0;
    right: 0;
    bottom: calc(var(--tabbar-h) + var(--safe-bottom) + 16px);
    z-index: 60;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    pointer-events: none;
  }
  @media (min-width: 768px) {
    .toasts {
      bottom: 24px;
      left: var(--sidebar-w);
    }
  }
  .toast {
    padding: 10px 18px;
    border-radius: 999px;
    background: color-mix(in srgb, var(--text) 88%, transparent);
    color: var(--bg);
    font-size: 15px;
    font-weight: 500;
    max-width: calc(100vw - 32px);
    overflow-wrap: anywhere;
    text-align: center;
    box-shadow: var(--shadow-lg);
    animation: toast-in 0.3s var(--ease);
  }
  .toast.error {
    background: var(--danger);
    color: #fff;
  }
  @keyframes toast-in {
    from {
      transform: translateY(12px);
      opacity: 0;
    }
  }
</style>
