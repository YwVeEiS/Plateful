<script>
  import Page from '../components/Page.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import Segmented from '../components/Segmented.svelte';
  import { session, logout, appVersion } from '../lib/session.svelte.js';
  import { deviceSwitch } from '../lib/nativeapp.js';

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

  {#if sw}
    <List header={t('more.mode_title')} footer={sw.on ? t('more.mode_device_hint') : t('more.mode_server_hint', { host: location.host })}>
      <div class="pad"><Segmented options={whereOpts} bind:value={where} onchange={switchMode} label={t('more.mode_title')} /></div>
    </List>
  {/if}

  <List header={t('more.section_you')}>
    <Row icon="paintbrush" tint="#5856d6" title={t('more.appearance')} href="#/more/appearance" />
    <Row icon="bell" tint="#ff3b30" title={t('more.notifications')} href="#/more/notifications" />
    <Row icon="key" tint="#ff9500" title={t('more.tokens')} href="#/more/tokens" />
    <Row icon="link" tint="#00ae42" title={t('more.accounts')} href="#/more/accounts" />
  </List>

  <List header={t('more.section_workshop')}>
    <Row icon="printer" tint="#30b0c7" title={t('more.printers')} href="#/" />
    <Row icon="spool" tint="#ff9500" title={t('more.spools')} href="#/more/spools" />
    <Row icon="gauge" tint="#af52de" title={t('more.stats')} href="#/more/stats" />
    <Row icon="sliders" tint="#34c759" title={t('more.profiles')} href="#/more/profiles" />
  </List>

  {#if session.user.is_admin}
    <List header={t('more.section_admin')}>
      <Row icon="people" tint="#007aff" title={t('more.users')} href="#/more/users" />
      <Row icon="gear" tint="#8e8e93" title={t('more.instance')} href="#/more/instance" />
    </List>
  {/if}

  <List>
    <Row icon="info" tint="#8e8e93" title={t('more.about')} href="#/more/about" />
    <Row title={t('more.logout')} danger onclick={logout} />
  </List>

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
