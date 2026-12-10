<script>
  import Nav from './components/Nav.svelte';
  import Icon from './components/Icon.svelte';
  import Button from './components/Button.svelte';
  import Setup from './pages/Setup.svelte';
  import Login from './pages/Login.svelte';
  import Join from './pages/Join.svelte';
  import Reset from './pages/Reset.svelte';
  import Printers from './pages/Printers.svelte';
  import Print from './pages/Print.svelte';
  import PrinterDetail from './pages/PrinterDetail.svelte';
  import Notifications from './pages/more/Notifications.svelte';
  import Tokens from './pages/more/Tokens.svelte';
  import Accounts from './pages/more/Accounts.svelte';
  import Spools from './pages/more/Spools.svelte';
  import Stats from './pages/more/Stats.svelte';
  import Profiles from './pages/more/Profiles.svelte';
  import ProfileEdit from './pages/more/ProfileEdit.svelte';
  import Library from './pages/Library.svelte';
  import Search from './pages/Search.svelte';
  import More from './pages/More.svelte';
  import Account from './pages/more/Account.svelte';
  import Appearance from './pages/more/Appearance.svelte';
  import Users from './pages/more/Users.svelte';
  import Instance from './pages/more/Instance.svelte';
  import About from './pages/more/About.svelte';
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

  // banner only after a few seconds without a connection (short reload pauses go unnoticed)
  let now = $state(Date.now());
  $effect(() => {
    const id = setInterval(() => (now = Date.now()), 1000);
    return () => clearInterval(id);
  });
  const offline = $derived(!!session.user && live.everConnected && !live.connected && live.offlineSince && now - live.offlineSince > 4000);

  const top = $derived(route.parts[0] ?? '');
  const sub = $derived(route.parts[1] ?? '');

  // admin pages only for admins
  $effect(() => {
    if (session.user && top === 'more' && (sub === 'users' || sub === 'instance') && !session.user.is_admin) {
      go('/more', { replace: true });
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
    {#if top === ''}
      <Printers />
    {:else if top === 'print'}
      <Print />
    {:else if top === 'printer' && sub}
      {#key sub}<PrinterDetail printerId={Number(sub)} />{/key}
    {:else if top === 'search'}
      {#key `${route.query.q}|${route.query.order}`}<Search />{/key}
    {:else if top === 'library'}
      <Library />
    {:else if top === 'more' && sub === 'account'}
      <Account />
    {:else if top === 'more' && sub === 'notifications'}
      <Notifications />
    {:else if top === 'more' && sub === 'tokens'}
      <Tokens />
    {:else if top === 'more' && sub === 'accounts'}
      <Accounts />
    {:else if top === 'more' && sub === 'spools'}
      <Spools />
    {:else if top === 'more' && sub === 'stats'}
      <Stats />
    {:else if top === 'more' && sub === 'profiles' && route.parts[2]}
      {#key route.parts[2]}<ProfileEdit profileId={Number(route.parts[2])} />{/key}
    {:else if top === 'more' && sub === 'profiles'}
      <Profiles />
    {:else if top === 'more' && sub === 'appearance'}
      <Appearance />
    {:else if top === 'more' && sub === 'users'}
      <Users />
    {:else if top === 'more' && sub === 'instance'}
      <Instance />
    {:else if top === 'more' && sub === 'about'}
      <About />
    {:else if top === 'more'}
      <More />
    {:else}
      <Printers />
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
