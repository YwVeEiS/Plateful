<script>
  import Nav from './components/Nav.svelte';
  import Icon from './components/Icon.svelte';
  import Button from './components/Button.svelte';
  import Setup from './pages/Setup.svelte';
  import Login from './pages/Login.svelte';
  import Join from './pages/Join.svelte';
  import Reset from './pages/Reset.svelte';
  import { routes } from './pages/routes.js';
  import { matchRoute, allowed, fallbackPath } from './lib/routematch.js';
  import { route, go } from './lib/router.svelte.js';
  import { session, loadSession } from './lib/session.svelte.js';
  import { live, connectLive, disconnectLive } from './lib/live.svelte.js';
  import { toasts } from './lib/ui.svelte.js';
  import { t, errorText } from './lib/i18n.svelte.js';

  loadSession();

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
  const offline = $derived(!!session.user && live.everConnected && !live.connected && live.offlineSince && now - live.offlineSince > 4000);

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
  <Join code={route.parts[1]} />
{:else if top === 'reset' && route.parts[1]}
  <Reset token={route.parts[1]} />
{:else if session.setupNeeded && !session.user}
  <Setup />
{:else if !session.user}
  <Login />
{:else}
  <Nav />
  <main class="main">
    {#if page && allowed(page.route, session.user)}
      {#key pageKey}
        {@const Page = page.route.component}
        <Page {...page.route.props?.(page.params, route.query)} />
      {/key}
    {/if}
  </main>
{/if}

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
