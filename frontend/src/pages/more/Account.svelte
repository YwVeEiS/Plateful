<script>
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import { post, put } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { session } from '../../lib/session.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';

  let displayName = $state(session.user.display_name);
  let savingName = $state(false);

  let pwOpen = $state(false);
  let oldPw = $state('');
  let newPw = $state('');
  let pwBusy = $state(false);
  let pwError = $state('');

  async function saveName(e) {
    e.preventDefault();
    savingName = true;
    try {
      const r = await put('/me/profile', { display_name: displayName });
      session.user = { ...session.user, display_name: r.user.display_name };
      displayName = r.user.display_name;
      toast(t('common.saved'));
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      savingName = false;
    }
  }

  async function changePassword(e) {
    e.preventDefault();
    pwBusy = true;
    pwError = '';
    try {
      await post('/me/password', { old_password: oldPw, new_password: newPw });
      pwOpen = false;
      oldPw = newPw = '';
      toast(t('account.password_changed'));
    } catch (err) {
      pwError = errorText(err);
    } finally {
      pwBusy = false;
    }
  }
</script>

<Page title={t('account.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <form onsubmit={saveName}>
    <Field
      label={t('fields.display_name')}
      hint={t('fields.display_name_hint')}
      bind:value={displayName}
      maxlength="40"
    />
    <div class="save">
      <Button type="submit" kind="secondary" busy={savingName} disabled={displayName === session.user.display_name}>
        {t('common.save')}
      </Button>
    </div>
  </form>

  <List>
    <Row title={t('fields.username')} value={session.user.username} />
    <Row title={t('account.title')} value={t(`account.role_${session.user.role}`)} />
  </List>

  <List>
    <Row icon="key" tint="#8e8e93" title={t('account.password')} onclick={() => (pwOpen = true)} chevron />
  </List>
</Page>

<Sheet bind:open={pwOpen} title={t('account.password')}>
  <form onsubmit={changePassword}>
    <Field
      label={t('fields.password_old')}
      type="password"
      bind:value={oldPw}
      autocomplete="current-password"
      required
    />
    <Field
      label={t('fields.password_new')}
      hint={t('fields.password_hint')}
      type="password"
      bind:value={newPw}
      autocomplete="new-password"
      required
      error={pwError}
    />
    <Button size="lg" full type="submit" busy={pwBusy}>{t('common.save')}</Button>
  </form>
</Sheet>

<style>
  .save {
    display: flex;
    justify-content: flex-end;
    margin: -4px 0 28px;
  }
</style>
