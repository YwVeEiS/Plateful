<script>
  // Konten anderer Dienste: MakerWorld-Token (Bambu-Konto) für „Öffnen per Link“.
  // Der Token wird beim Sichern bei Bambu geprüft, liegt danach nur auf dem Server und wird nie wieder angezeigt.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import { get, put } from '../../lib/api.js';
  import { t, errorText, formatDate } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';

  // Android-App: Anmeldung bei MakerWorld in einem Fenster der App, die den Token selbst übernimmt (MainActivity)
  const android = /Plateful-Android\//.test(navigator.userAgent);

  let mw = $state(null);
  let token = $state('');
  let busy = $state('');

  get('/import/accounts')
    .then((r) => (mw = r.makerworld))
    .catch((e) => toast(errorText(e), { kind: 'error' }));

  async function save(e) {
    e?.preventDefault();
    if (!token.trim()) return;
    busy = 'save';
    try {
      const r = await put('/import/accounts/makerworld', { token: token.trim() });
      mw = r.makerworld;
      token = '';
      toast(r.makerworld.name ? t('accounts.connected_as', { name: r.makerworld.name }) : t('accounts.connected'));
    } catch (err) {
      toast(errorText(err), { kind: 'error', ms: 4500 });
    } finally {
      busy = '';
    }
  }

  async function remove() {
    busy = 'remove';
    try {
      mw = (await put('/import/accounts/makerworld', { token: '' })).makerworld;
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      busy = '';
    }
  }
</script>

<Page title={t('accounts.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <List header="MakerWorld" footer={t('accounts.mw_footer')}>
    <Row
      icon="globe"
      tint="#00ae42"
      title={mw?.connected ? t('accounts.mw_connected') : t('accounts.mw_not_connected')}
      subtitle={mw?.connected ? t('accounts.since', { date: formatDate(mw.updated_at) }) : t('accounts.mw_why')}
    />
    {#if mw?.connected}
      <Row title={t('accounts.disconnect')} danger onclick={remove} disabled={busy === 'remove'} />
    {/if}
  </List>

  {#if android}
    <div class="login">
      <Button href="plateful-app://makerworld-login">{t('accounts.mw_login')}</Button>
      <p class="warn">{t('accounts.mw_login_google')}</p>
    </div>
  {/if}

  <form class="form" onsubmit={save}>
    <Field
      label={mw?.connected ? t('accounts.mw_replace') : t('accounts.mw_token')}
      type="password"
      bind:value={token}
      autocomplete="off"
      hint={t('accounts.mw_how')}
    />
    <Button type="submit" busy={busy === 'save'} disabled={!token.trim()}>{t('accounts.check_save')}</Button>
  </form>
</Page>

<style>
  .login {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
    margin: 8px 0 20px;
  }
  .warn {
    margin: 0;
    font-size: 13px;
    color: var(--warning);
  }
  .form {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
    margin-top: 8px;
  }
  .form :global(.field) {
    width: 100%;
  }
</style>
