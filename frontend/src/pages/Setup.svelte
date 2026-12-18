<script>
  // Setup wizard on the very first start: welcome → language → account → appearance → done.
  // "Set up a printer" continues in the setup assistant (components/onboarding/, #/setup).
  import AuthShell from '../components/AuthShell.svelte';
  import Button from '../components/Button.svelte';
  import Field from '../components/Field.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import Icon from '../components/Icon.svelte';
  import AccentPicker from '../components/AccentPicker.svelte';
  import { post } from '../lib/api.js';
  import { t, errorText, setLanguage, detect } from '../lib/i18n.svelte.js';
  import { session, setUser, applyLook } from '../lib/session.svelte.js';
  import { go } from '../lib/router.svelte.js';

  const TOTAL = 3;
  let step = $state(0); // 0 welcome, 1 language, 2 account, 3 appearance, 4 done
  let language = $state('auto');
  let username = $state('');
  let displayName = $state('');
  let password = $state('');
  let instanceName = $state('Plateful');
  let accent = $state('blue');
  let busy = $state(false);
  let error = $state('');
  let doneUser = null;

  function chooseLanguage(l) {
    language = l;
    setLanguage(l);
  }

  function nextFromAccount(e) {
    e.preventDefault();
    error = '';
    if (!/^[A-Za-z0-9._-]{2,32}$/.test(username.trim())) return (error = t('errors.username_invalid'));
    if (password.length < 8) return (error = t('errors.password_short', { min: 8 }));
    step = 3;
  }

  function previewAccent(a) {
    accent = a;
    applyLook({ accent: a });
  }

  async function finish() {
    busy = true;
    error = '';
    try {
      const r = await post('/auth/setup', {
        username: username.trim(),
        password,
        display_name: displayName.trim(),
        instance_name: instanceName.trim(),
        language,
        accent,
      });
      session.app = { instance_name: instanceName.trim() || 'Plateful', default_language: language, accent };
      doneUser = r.user;
      step = 4;
    } catch (e) {
      error = errorText(e);
      if (e.code === 'username_invalid' || e.code === 'password_short') step = 2;
    } finally {
      busy = false;
    }
  }
</script>

{#if step === 0}
  <AuthShell title={t('setup.welcome_title')} text={t('setup.welcome_text')}>
    <Button size="lg" full onclick={() => (step = 1)}>{t('setup.start')}</Button>
  </AuthShell>
{:else if step === 1}
  <AuthShell icon={false} title={t('setup.language_title')} text={t('setup.language_text')}>
    <p class="step caption">{t('setup.step', { n: 1, total: TOTAL })}</p>
    <List>
      {#each [['auto', `${t('appearance.language_auto')} (${detect('auto') === 'de' ? 'Deutsch' : 'English'})`], ['de', 'Deutsch'], ['en', 'English']] as [code, label] (code)}
        <Row title={label} onclick={() => chooseLanguage(code)}>
          {#snippet trailing()}
            {#if language === code}<span class="check"><Icon name="check" size={20} stroke={2.4} /></span>{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
    <Button size="lg" full onclick={() => (step = 2)}>{t('common.next')}</Button>
  </AuthShell>
{:else if step === 2}
  <AuthShell icon={false} title={t('setup.account_title')} text={t('setup.account_text')}>
    <p class="step caption">{t('setup.step', { n: 2, total: TOTAL })}</p>
    <form onsubmit={nextFromAccount}>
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
      <Button size="lg" full type="submit">{t('common.next')}</Button>
    </form>
    <div class="back"><Button kind="plain" onclick={() => (step = 1)}>{t('common.back')}</Button></div>
  </AuthShell>
{:else if step === 3}
  <AuthShell icon={false} title={t('setup.look_title')} text={t('setup.look_text')}>
    <p class="step caption">{t('setup.step', { n: 3, total: TOTAL })}</p>
    <Field
      label={t('setup.instance_name')}
      hint={t('setup.instance_name_hint')}
      bind:value={instanceName}
      maxlength="40"
    />
    <List header={t('appearance.accent')}>
      <AccentPicker value={accent} onchange={previewAccent} />
    </List>
    {#if error}<p class="error">{error}</p>{/if}
    <Button size="lg" full {busy} onclick={finish}>{t('setup.finish')}</Button>
    <div class="back"><Button kind="plain" onclick={() => (step = 2)}>{t('common.back')}</Button></div>
  </AuthShell>
{:else}
  <AuthShell title={t('setup.done_title')} text={t('setup.done_text')}>
    <Button
      size="lg"
      full
      onclick={() => {
        go('/setup', { replace: true });
        setUser(doneUser);
      }}
    >
      {t('setup.setup_printer')}
    </Button>
    <div class="back"><Button kind="plain" onclick={() => setUser(doneUser)}>{t('setup.open')}</Button></div>
  </AuthShell>
{/if}

<style>
  .step {
    text-align: center;
    margin: -20px 0 16px;
  }
  .check {
    color: var(--accent);
  }
  .back {
    display: flex;
    justify-content: center;
    margin-top: 8px;
  }
  .error {
    color: var(--danger);
    font-size: 14px;
    margin-bottom: 12px;
  }
</style>
