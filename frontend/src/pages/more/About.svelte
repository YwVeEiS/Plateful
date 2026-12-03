<script>
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { session, appVersion } from '../../lib/session.svelte.js';
  import { changeServerUrl } from '../../lib/nativeapp.js';

  const changeServer = changeServerUrl();
  // address of the source code (AGPL): set at build time via VITE_SOURCE_URL
  const sourceUrl = import.meta.env.VITE_SOURCE_URL || 'https://github.com/YwVeEiS/Plateful';
</script>

<Page title={t('about.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <div class="hero">
    <img src="icon.svg" alt="" width="88" height="88" />
    <h2 class="title">Plateful</h2>
    <p class="subhead">{t('about.text')}</p>
  </div>
  <List>
    <Row title={t('about.version_app')} value={appVersion} />
    <Row title={t('about.version_server')} value={session.serverVersion ?? '–'} />
    <Row title={t('about.server')} value={location.host} />
  </List>
  {#if changeServer}
    <List>
      <Row icon="globe" tint="#30b0c7" title={t('about.change_server')} href={changeServer} chevron />
    </List>
  {/if}
  <List>
    {#if sourceUrl}
      <Row icon="code" tint="#1d1d1f" title={t('about.source')} href={sourceUrl} chevron />
    {/if}
  </List>
</Page>

<style>
  .hero {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 8px;
    padding: 8px 16px 32px;
  }
  .hero img {
    border-radius: 22px;
    margin-bottom: 8px;
  }
</style>
