<script>
  // Access tokens for other programs (home automation, MCP server). Shown only once.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import Icon from '../../components/Icon.svelte';
  import { get, post, del } from '../../lib/api.js';
  import { t, errorText, formatDate } from '../../lib/i18n.svelte.js';
  import { toast, copyText } from '../../lib/ui.svelte.js';

  let tokens = $state([]);
  let name = $state('');
  let busy = $state(false);
  let created = $state(null);
  let removing = $state(null);

  async function load() {
    try {
      tokens = (await get('/tokens')).tokens;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
  load();

  async function create(e) {
    e.preventDefault();
    busy = true;
    try {
      created = await post('/tokens', { name: name.trim() });
      name = '';
      load();
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  async function remove() {
    const tk = removing;
    removing = null;
    try {
      await del(`/tokens/${tk.id}`);
      load();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  async function copy() {
    if (await copyText(created.token)) toast(t('common.copied'));
  }
</script>

<Page title={t('tokens.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <p class="intro">{t('tokens.intro')}</p>
  <form onsubmit={create}>
    <Field label={t('tokens.name')} hint={t('tokens.name_hint')} bind:value={name} required />
    <Button type="submit" full {busy} disabled={!name.trim()}>{t('tokens.create')}</Button>
  </form>

  {#if tokens.length}
    <div class="list">
      <List header={t('tokens.existing')}>
        {#each tokens as tk (tk.id)}
          <Row
            icon="key"
            tint="#ff9500"
            title={tk.name}
            subtitle={`${tk.prefix}… · ${tk.last_used ? t('tokens.used', { date: formatDate(tk.last_used, { time: true }) }) : t('tokens.unused')}`}
          >
            {#snippet trailing()}
              <button type="button" class="x" aria-label={t('common.delete')} onclick={() => (removing = tk)}>
                <Icon name="trash" size={18} />
              </button>
            {/snippet}
          </Row>
        {/each}
      </List>
    </div>
  {/if}
</Page>

<Sheet open={!!created} title={created?.name ?? ''} onclose={() => (created = null)}>
  <p class="text">{t('tokens.once')}</p>
  <code class="token">{created?.token}</code>
  {#snippet actions()}
    <Button size="lg" full onclick={copy}><Icon name="copy" size={18} />{t('common.copy')}</Button>
  {/snippet}
</Sheet>

<Sheet open={!!removing} title={removing?.name ?? ''} onclose={() => (removing = null)}>
  <p class="text">{t('tokens.delete_confirm')}</p>
  {#snippet actions()}
    <Button kind="danger" size="lg" full onclick={remove}>{t('common.delete')}</Button>
  {/snippet}
</Sheet>

<style>
  .intro {
    color: var(--text-2);
    margin: 0 4px 20px;
  }
  .list {
    margin-top: 28px;
  }
  .x {
    border: 0;
    background: none;
    color: var(--danger);
    padding: 6px;
  }
  .text {
    color: var(--text-2);
    margin-bottom: 12px;
  }
  .token {
    display: block;
    padding: 12px;
    border-radius: var(--r);
    background: var(--fill);
    font-family: var(--mono);
    font-size: 13px;
    word-break: break-all;
    user-select: all;
  }
</style>
