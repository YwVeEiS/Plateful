<script>
  import Page from '../components/Page.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import Segmented from '../components/Segmented.svelte';
  import { session, logout, appVersion } from '../lib/session.svelte.js';
  import { deviceSwitch } from '../lib/nativeapp.js';
  import { routes, moreGroups } from './routes.js';
  import { moreEntries } from '../lib/routematch.js';

  // only in the app with a server (desktop, Android): slice on the server or on this device,
  // everything else still goes through the server
  const sw = deviceSwitch();
  let where = $state(sw?.on ? 'device' : 'server');
  const whereOpts = $derived([
    { value: 'server', label: t('more.mode_server') },
    { value: 'device', label: t('more.mode_device') },
  ]);
  function switchMode(v) {
    location.href = sw.url(v === 'device');
  }
</script>

<Page title={t('more.title')} narrow>
  <List>
    <Row href="#/more/account" chevron>
      <span class="me">
        <span class="avatar">{(session.user.display_name || '?').slice(0, 1).toUpperCase()}</span>
        <span class="who">
          <span class="headline">{session.user.display_name}</span>
          <span class="footnote">@{session.user.username} · {t(`account.role_${session.user.role}`)}</span>
        </span>
      </span>
    </Row>
  </List>

  <!-- entries from the page register (routes.js); the last group ends with "Sign out" -->
  {#each moreGroups as g, i (g.id)}
    {@const entries = moreEntries(routes, g.id, session.user)}
    {#if entries.length || i === moreGroups.length - 1}
      <List header={g.header ? t(g.header) : undefined}>
        {#each entries as r (r.path)}
          <Row icon={r.more.icon} tint={r.more.tint} title={t(r.more.label)} href={`#${r.path}`} />
        {/each}
        {#if i === moreGroups.length - 1}
          <Row title={t('more.logout')} danger onclick={logout} />
        {/if}
      </List>
    {/if}
    <!-- this device's slicing mode belongs to the settings, below their entries -->
    {#if g.id === 'settings' && sw}
      <List
        header={t('more.mode_title')}
        footer={sw.on ? t('more.mode_device_hint') : t('more.mode_server_hint', { host: location.host })}
      >
        <div class="pad">
          <Segmented options={whereOpts} bind:value={where} onchange={switchMode} label={t('more.mode_title')} />
        </div>
      </List>
    {/if}
  {/each}

  <p class="version caption">Plateful {appVersion}</p>
</Page>

<style>
  .pad {
    padding: 12px 16px;
  }
  .me {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 4px 0;
  }
  .avatar {
    display: grid;
    place-items: center;
    width: 56px;
    height: 56px;
    border-radius: 50%;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: 24px;
    font-weight: 700;
  }
  .who {
    display: flex;
    flex-direction: column;
  }
  .version {
    text-align: center;
  }
</style>
