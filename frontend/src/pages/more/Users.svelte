<script>
  // Admin: create invitations, manage accounts.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import Icon from '../../components/Icon.svelte';
  import { get, post, put, del } from '../../lib/api.js';
  import { t, errorText, formatDate } from '../../lib/i18n.svelte.js';
  import { session } from '../../lib/session.svelte.js';
  import { toast, copyText } from '../../lib/ui.svelte.js';

  let users = $state([]);
  let invites = $state([]);

  // new invitation
  let inviteOpen = $state(false);
  let note = $state('');
  let role = $state('user');
  let days = $state(7);
  let creating = $state(false);

  // finished link (invitation or password reset)
  let linkOpen = $state(false);
  let linkTitle = $state('');
  let linkText = $state('');
  let link = $state('');

  // chosen account
  let selected = $state(null);
  let userOpen = $state(false);
  // your own account: only the reset link (role, disable and delete are for other accounts)
  const own = $derived(selected?.id === session.user.id);

  const baseUrl = `${location.origin}${location.pathname}`;

  async function load() {
    try {
      [users, invites] = await Promise.all([get('/admin/users'), get('/admin/invites')]);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
  $effect(() => {
    load();
  });

  const openInvites = $derived(invites.filter((i) => i.valid));

  async function createInvite(e) {
    e.preventDefault();
    creating = true;
    try {
      const r = await post('/admin/invites', { note, role, days });
      inviteOpen = false;
      showLink(
        t('users.invite_link'),
        t('users.invite_link_text', { days: days === 1 ? t('users.day_one') : t('users.days', { n: days }) }),
        `${baseUrl}#/join/${r.code}`,
      );
      note = '';
      await load();
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      creating = false;
    }
  }

  function showLink(title, text, url) {
    linkTitle = title;
    linkText = text;
    link = url;
    linkOpen = true;
  }

  async function copyLink() {
    if (await copyText(link)) toast(t('common.copied'));
  }

  async function shareLink() {
    try {
      await navigator.share({ title: linkTitle, url: link });
    } catch {
      /* abgebrochen */
    }
  }

  async function removeInvite(code) {
    await del(`/admin/invites/${encodeURIComponent(code)}`);
    await load();
  }

  function openUser(u) {
    selected = u;
    userOpen = true;
  }

  async function patchUser(body) {
    try {
      await put(`/admin/users/${selected.id}`, body);
      userOpen = false;
      await load();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  async function resetLink() {
    try {
      const r = await post(`/admin/users/${selected.id}/reset`);
      userOpen = false;
      showLink(
        t('users.reset_link'),
        own ? t('users.reset_own_text') : t('users.reset_text', { name: selected.display_name || selected.username }),
        `${baseUrl}#/reset/${r.token}`,
      );
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  async function deleteUser() {
    if (!confirm(t('users.delete_confirm', { name: selected.username }))) return;
    try {
      await del(`/admin/users/${selected.id}`);
      userOpen = false;
      await load();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
</script>

<Page title={t('users.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <div class="cta">
    <Button size="lg" full onclick={() => (inviteOpen = true)}>
      <Icon name="plus" size={20} stroke={2.4} />
      {t('users.invite')}
    </Button>
  </div>

  {#if openInvites.length}
    <List header={t('users.invites')}>
      {#each openInvites as i (i.code)}
        <Row
          icon="link"
          tint="#34c759"
          title={i.note || i.code}
          subtitle={`${t(`account.role_${i.role}`)} · ${t('users.expires', { date: formatDate(i.expires_at) })}`}
        >
          {#snippet trailing()}
            <button
              class="icon-btn"
              title={t('common.copy')}
              onclick={() => showLink(t('users.invite_link'), '', `${baseUrl}#/join/${i.code}`)}
            >
              <Icon name="link" size={20} />
            </button>
            <button class="icon-btn danger" title={t('common.delete')} onclick={() => removeInvite(i.code)}>
              <Icon name="trash" size={20} />
            </button>
          {/snippet}
        </Row>
      {/each}
    </List>
  {/if}

  <List header={t('users.accounts')}>
    {#each users as u (u.id)}
      <Row onclick={() => openUser(u)} chevron>
        <span class="user">
          <span class="avatar" class:off={u.disabled}>{(u.display_name || u.username).slice(0, 1).toUpperCase()}</span>
          <span class="who">
            <span>
              {u.display_name || u.username}
              {#if u.id === session.user.id}<span class="tag">{t('users.you')}</span>{/if}
              {#if u.role === 'admin'}<span class="tag accent">{t('account.role_admin')}</span>{/if}
              {#if u.role === 'requester'}<span class="tag">{t('account.role_requester')}</span>{/if}
              {#if u.disabled}<span class="tag red">{t('users.disabled')}</span>{/if}
            </span>
            <span class="footnote">
              @{u.username} · {u.last_login
                ? t('users.last_login', { date: formatDate(u.last_login) })
                : t('users.never')}
            </span>
          </span>
        </span>
      </Row>
    {/each}
  </List>
</Page>

<Sheet bind:open={inviteOpen} title={t('users.invite')}>
  <form onsubmit={createInvite}>
    <Field label={t('users.invite_note')} hint={t('users.invite_note_hint')} bind:value={note} maxlength="200" />
    <p class="label">{t('users.invite_role')}</p>
    <Segmented
      bind:value={role}
      label={t('users.invite_role')}
      options={[
        { value: 'requester', label: t('account.role_requester') },
        { value: 'user', label: t('account.role_user') },
        { value: 'admin', label: t('account.role_admin') },
      ]}
    />
    <p class="footnote hint">{t(`users.role_${role}_hint`)}</p>
    <p class="label">{t('users.invite_days')}</p>
    <Segmented
      bind:value={days}
      label={t('users.invite_days')}
      options={[1, 7, 30].map((n) => ({ value: n, label: n === 1 ? t('users.day_one') : t('users.days', { n }) }))}
    />
    <div class="submit"><Button size="lg" full type="submit" busy={creating}>{t('users.invite_create')}</Button></div>
  </form>
</Sheet>

<Sheet bind:open={linkOpen} title={linkTitle}>
  {#if linkText}<p class="subhead">{linkText}</p>{/if}
  <div class="link mono">{link}</div>
  <div class="link-actions">
    <Button size="lg" full onclick={copyLink}><Icon name="copy" size={20} />{t('common.copy')}</Button>
    {#if navigator.share}
      <Button size="lg" full kind="secondary" onclick={shareLink}>{t('common.share')}</Button>
    {/if}
  </div>
</Sheet>

<Sheet bind:open={userOpen} title={selected?.display_name || selected?.username || ''}>
  {#if selected && own}
    <p class="subhead">{t('users.reset_own_hint')}</p>
    <List>
      <Row icon="key" tint="#ff9500" title={t('users.reset_link')} onclick={resetLink} />
    </List>
  {:else if selected}
    <List>
      {#if selected.role !== 'admin'}
        <Row icon="shield" tint="#007aff" title={t('users.make_admin')} onclick={() => patchUser({ role: 'admin' })} />
      {/if}
      {#if selected.role !== 'user'}
        <Row icon="person" tint="#8e8e93" title={t('users.make_user')} onclick={() => patchUser({ role: 'user' })} />
      {/if}
      {#if selected.role !== 'requester'}
        <Row
          icon="sparkles"
          tint="#ff9500"
          title={t('users.make_requester')}
          onclick={() => patchUser({ role: 'requester' })}
        />
      {/if}
      <Row icon="key" tint="#ff9500" title={t('users.reset_link')} onclick={resetLink} />
      <Row
        icon="lock"
        tint="#8e8e93"
        title={selected.disabled ? t('users.enable') : t('users.disable')}
        onclick={() => patchUser({ disabled: !selected.disabled })}
      />
    </List>
    <List>
      <Row title={t('users.delete')} danger onclick={deleteUser} />
    </List>
  {/if}
</Sheet>

<style>
  .cta {
    margin-bottom: 28px;
  }
  .user {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .avatar {
    display: grid;
    place-items: center;
    width: 38px;
    height: 38px;
    border-radius: 50%;
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 700;
    flex: none;
  }
  .avatar.off {
    background: var(--fill);
    color: var(--text-3);
  }
  .who {
    display: flex;
    flex-direction: column;
  }
  .tag {
    display: inline-block;
    margin-left: 6px;
    padding: 1px 7px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    background: var(--fill);
    color: var(--text-2);
    vertical-align: 2px;
  }
  .tag.accent {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .tag.red {
    background: color-mix(in srgb, var(--danger) 14%, transparent);
    color: var(--danger);
  }
  .icon-btn {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 0;
    border-radius: 50%;
    background: none;
    color: var(--accent);
  }
  .icon-btn:hover {
    background: var(--fill);
  }
  .icon-btn.danger {
    color: var(--danger);
  }
  .label {
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
    margin: 4px 4px 6px;
  }
  .hint {
    margin: 6px 4px 16px;
  }
  .submit {
    margin-top: 24px;
  }
  .link {
    margin: 16px 0;
    padding: 14px 16px;
    border-radius: var(--r);
    background: var(--surface);
    word-break: break-all;
    -webkit-user-select: all;
    user-select: all;
  }
  .link-actions {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .link-actions :global(.btn) {
    gap: 8px;
  }
</style>
