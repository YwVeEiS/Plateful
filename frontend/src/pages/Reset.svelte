<script>
  // Set a new password with a one-time link: #/reset/TOKEN
  import AuthShell from '../components/AuthShell.svelte';
  import Button from '../components/Button.svelte';
  import Field from '../components/Field.svelte';
  import { post } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { go } from '../lib/router.svelte.js';
  import { loadSession } from '../lib/session.svelte.js';

  let { token } = $props();
  let password = $state('');
  let busy = $state(false);
  let error = $state('');
  let done = $state(false);

  async function submit(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      await post('/auth/reset', { token, password });
      done = true;
      await loadSession(); // the reset ends all sessions of the account, also a signed-in one here
    } catch (err) {
      error = errorText(err);
    } finally {
      busy = false;
    }
  }
</script>

{#if done}
  <AuthShell title={t('reset.title')} text={t('reset.done')}>
    <Button size="lg" full onclick={() => go('/', { replace: true })}>{t('join.to_login')}</Button>
  </AuthShell>
{:else}
  <AuthShell title={t('reset.title')} text={t('reset.text')}>
    <form onsubmit={submit}>
      <Field
        label={t('fields.password_new')}
        hint={t('fields.password_hint')}
        type="password"
        bind:value={password}
        autocomplete="new-password"
        autofocus
        required
        {error}
      />
      <Button size="lg" full type="submit" {busy}>{t('reset.submit')}</Button>
    </form>
  </AuthShell>
{/if}
