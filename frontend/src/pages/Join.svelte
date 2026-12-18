<script>
  // Create an account with an invitation link: #/join/CODE
  import AuthShell from '../components/AuthShell.svelte';
  import Button from '../components/Button.svelte';
  import Field from '../components/Field.svelte';
  import { get, post } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { setUser } from '../lib/session.svelte.js';
  import { go } from '../lib/router.svelte.js';

  let { code } = $props();

  let check = $state(null);
  let username = $state('');
  let displayName = $state('');
  let password = $state('');
  let busy = $state(false);
  let error = $state('');

  $effect(() => {
    get(`/auth/invite/${encodeURIComponent(code)}`)
      .then((r) => (check = r))
      .catch(() => (check = { valid: false }));
  });

  async function submit(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      const r = await post('/auth/register', {
        username: username.trim(),
        password,
        display_name: displayName.trim(),
        code,
      });
      setUser(r.user);
      go('/', { replace: true });
    } catch (err) {
      error = errorText(err);
    } finally {
      busy = false;
    }
  }
</script>

{#if check === null}
  <AuthShell />
{:else if !check.valid}
  <AuthShell title={t('join.invalid_title')} text={t('errors.invite_invalid')}>
    <Button size="lg" full kind="secondary" onclick={() => go('/', { replace: true })}>{t('join.to_login')}</Button>
  </AuthShell>
{:else}
  <AuthShell title={t('join.title')} text={t('join.text', { name: check.instance_name })}>
    <form onsubmit={submit}>
      <Field
        label={t('fields.display_name')}
        hint={t('fields.display_name_hint')}
        bind:value={displayName}
        autocomplete="name"
        autofocus
      />
      <Field label={t('fields.username')} bind:value={username} autocomplete="username" required />
      <Field
        label={t('fields.password')}
        hint={t('fields.password_hint')}
        type="password"
        bind:value={password}
        autocomplete="new-password"
        required
        {error}
      />
      <Button size="lg" full type="submit" {busy}>{t('join.submit')}</Button>
    </form>
  </AuthShell>
{/if}
