<script>
  import AuthShell from '../components/AuthShell.svelte';
  import Button from '../components/Button.svelte';
  import Field from '../components/Field.svelte';
  import Switch from '../components/Switch.svelte';
  import { post } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { session, setUser } from '../lib/session.svelte.js';
  import { changeServerUrl, localModeUrl } from '../lib/nativeapp.js';

  // in the app (desktop, Android): without signing in, go to another server or into local mode
  const other = changeServerUrl();
  const local = localModeUrl();

  let username = $state('');
  let password = $state('');
  let remember = $state(true);
  let busy = $state(false);
  let error = $state('');

  async function submit(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      const r = await post('/auth/login', { username: username.trim(), password, remember });
      setUser(r.user);
    } catch (err) {
      error = errorText(err);
    } finally {
      busy = false;
    }
  }
</script>

<AuthShell title={session.app.instance_name} text={t('app.tagline')}>
  <form onsubmit={submit}>
    <Field label={t('fields.username')} bind:value={username} autocomplete="username" autofocus required />
    <Field
      label={t('fields.password')}
      type="password"
      bind:value={password}
      autocomplete="current-password"
      required
      {error}
    />
    <label class="remember">
      <span>{t('login.remember')}</span>
      <Switch bind:checked={remember} label={t('login.remember')} />
    </label>
    <Button size="lg" full type="submit" {busy}>{t('login.submit')}</Button>
  </form>
  {#snippet footer()}
    <p class="footnote">{t('login.no_account')}</p>
    {#if other}
      <p class="footnote app">
        <a href={other}>{t('login.other_server')}</a>
        {#if local}· <a href={local}>{t('login.local')}</a>{/if}
      </p>
    {/if}
  {/snippet}
</AuthShell>

<style>
  .app {
    margin-top: 8px;
  }
  .remember {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 4px 4px 20px;
    font-size: 16px;
  }
</style>
