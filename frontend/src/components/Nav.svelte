<script>
  // Navigation: phone = bar at the bottom, desktop/tablet = bar on the left.
  import Icon from './Icon.svelte';
  import { route } from '../lib/router.svelte.js';
  import { session, appVersion } from '../lib/session.svelte.js';
  import { t } from '../lib/i18n.svelte.js';

  import { wishStore, loadWishSummary, showWishesNav } from '../lib/wishes.svelte.js';

  // wish accounts (family mode): wishes, finding models, library, more; admins see "Wishes" once there are any
  const items = $derived(
    session.user?.is_requester
      ? [
          { id: 'wishes', path: '/wishes', icon: 'sparkles' },
          { id: 'find', path: '/print', icon: 'search' },
          { id: 'library', path: '/library', icon: 'library' },
          { id: 'more', path: '/more', icon: 'more' },
        ]
      : [
          { id: 'printers', path: '/', icon: 'printer' },
          { id: 'print', path: '/print', icon: 'cube' },
          ...(showWishesNav(session.user) ? [{ id: 'wishes', path: '/wishes', icon: 'sparkles', badge: true }] : []),
          { id: 'library', path: '/library', icon: 'library' },
          { id: 'more', path: '/more', icon: 'more' },
        ],
  );
  const badge = $derived(session.user?.is_admin ? wishStore.open : 0);

  $effect(() => {
    if (session.user) loadWishSummary();
  });

  const active = $derived(route.parts[0] === 'search' ? 'print' : (route.parts[0] ?? ''));
  function isActive(item) {
    return item.path === '/' ? active === '' : active === item.path.slice(1);
  }
</script>

<nav class="tabbar" aria-label="Navigation" style:--tabs={items.length}>
  {#each items as item (item.id)}
    <a href={`#${item.path}`} class:active={isActive(item)} aria-current={isActive(item) ? 'page' : undefined}>
      <span class="ico">
        <Icon name={item.icon} size={26} stroke={isActive(item) ? 2.1 : 1.7} />
        {#if item.badge && badge}<span class="badge" aria-label={t('wishes.open_n', { n: badge })}>{badge}</span>{/if}
      </span>
      <span>{t(`nav.${item.id}`)}</span>
    </a>
  {/each}
</nav>

<aside class="sidebar" aria-label="Navigation">
  <div class="brand">
    <img src="icon.svg" alt="" width="30" height="30" />
    <span title={session.app.instance_name}>{session.app.instance_name}</span>
  </div>
  <div class="items">
    {#each items as item (item.id)}
      <a href={`#${item.path}`} class:active={isActive(item)} aria-current={isActive(item) ? 'page' : undefined}>
        <Icon name={item.icon} size={22} />
        <span>{t(`nav.${item.id}`)}</span>
        {#if item.badge && badge}<span class="badge side" aria-label={t('wishes.open_n', { n: badge })}>
            {badge}
          </span>{/if}
      </a>
    {/each}
  </div>
  <a class="me" href="#/more/account">
    <span class="avatar">{(session.user?.display_name || '?').slice(0, 1).toUpperCase()}</span>
    <span class="who">
      <span class="name">{session.user?.display_name}</span>
      <span class="caption">Plateful {appVersion}</span>
    </span>
  </a>
</aside>

<style>
  /* phone: bar at the bottom */
  .tabbar {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 20;
    display: grid;
    grid-template-columns: repeat(var(--tabs, 4), minmax(0, 1fr));
    height: calc(var(--tabbar-h) + var(--safe-bottom));
    padding-bottom: var(--safe-bottom);
    background: var(--bar);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    backdrop-filter: saturate(180%) blur(20px);
    border-top: 0.5px solid var(--separator);
  }
  .tabbar a {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
    color: var(--text-3);
    font-size: 10.5px;
    font-weight: 500;
    letter-spacing: 0;
  }
  .tabbar a.active {
    color: var(--accent);
  }

  .sidebar {
    display: none;
  }

  /* Desktop/Tablet: Leiste links */
  @media (min-width: 768px) {
    .tabbar {
      display: none;
    }
    .sidebar {
      position: fixed;
      top: 0;
      bottom: 0;
      left: 0;
      width: var(--sidebar-w);
      display: flex;
      flex-direction: column;
      padding: calc(20px + var(--safe-top)) 12px 16px;
      background: var(--bar);
      -webkit-backdrop-filter: saturate(180%) blur(20px);
      backdrop-filter: saturate(180%) blur(20px);
      border-right: 0.5px solid var(--separator);
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 0 10px 24px;
      font-family: var(--font-display);
      font-weight: 700;
      font-size: 19px;
    }
    .brand img {
      border-radius: 8px;
    }
    .brand span {
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .items {
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .items a {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 9px 12px;
      border-radius: var(--r-sm);
      color: var(--text);
      font-size: 16px;
      font-weight: 500;
      transition: background-color 0.15s;
    }
    .items a :global(svg) {
      color: var(--accent);
    }
    .items a:hover {
      background: var(--fill);
    }
    .items a.active {
      background: var(--accent);
      color: var(--on-accent);
    }
    .items a.active :global(svg) {
      color: inherit;
    }
    .me {
      margin-top: auto;
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 10px;
      border-radius: var(--r);
      color: var(--text);
    }
    .me:hover {
      background: var(--fill);
    }
    .avatar {
      display: grid;
      place-items: center;
      width: 34px;
      height: 34px;
      border-radius: 50%;
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 700;
    }
    .who {
      display: flex;
      flex-direction: column;
      min-width: 0;
    }
    .name {
      font-weight: 600;
      font-size: 15px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }
  .ico {
    position: relative;
    display: grid;
  }
  .badge {
    position: absolute;
    top: -4px;
    right: -10px;
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    border-radius: 9px;
    background: var(--danger);
    color: #fff;
    font-size: 11.5px;
    font-weight: 700;
    line-height: 18px;
    text-align: center;
  }
  .badge.side {
    position: static;
    margin-left: auto;
  }
</style>
