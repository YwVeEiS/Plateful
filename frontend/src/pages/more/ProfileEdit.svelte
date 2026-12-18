<script>
  // One own profile: change values against the system profile (every change is saved right away),
  // rename, delete. The default values apply to the printer chosen above.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Sheet from '../../components/Sheet.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import FieldList from '../../components/FieldList.svelte';
  import { get, put, del } from '../../lib/api.js';
  import { go } from '../../lib/router.svelte.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';

  let { profileId } = $props();

  const GROUPS = {
    filament: ['temperature', 'cooling', 'flow', 'material'],
    process: ['quality', 'strength', 'speed', 'support', 'other'],
  };

  let p = $state(null);
  let error = $state(null);
  let model = $state(null);
  let values = $state({});
  let name = $state('');
  let removing = $state(false);
  let showOther = $state(false);

  $effect(() => {
    const q = model ? `?model=${encodeURIComponent(model)}` : '';
    let gone = false;
    get(`/profiles/${profileId}${q}`)
      .then((r) => {
        if (gone) return;
        p = r;
        values = { ...r.set };
        name = r.name;
        if (!model) model = r.model;
      })
      .catch((e) => !gone && (error = e));
    return () => (gone = true);
  });

  const modelOpts = $derived((p?.models ?? []).map((m) => ({ value: m.id, label: m.label })));

  function label(f) {
    return p.kind === 'filament' ? t(`profiles.f.${f.key}`) : t(`adv.f.${f.key}`);
  }
  function groupLabel(g) {
    return p.kind === 'filament' ? t(`profiles.group.${g}`) : t(`adv.group.${g}`);
  }

  async function save(key, value) {
    try {
      await put(`/profiles/${profileId}`, { values: { [key]: value } });
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
      const r = await get(`/profiles/${profileId}?model=${encodeURIComponent(model)}`).catch(() => null);
      if (r) values = { ...r.set };
    }
  }

  async function rename() {
    const n = name.trim();
    if (!n || n === p.name) return;
    try {
      await put(`/profiles/${profileId}`, { name: n });
      p.name = n;
      toast(t('profiles.saved'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
      name = p.name;
    }
  }

  async function remove() {
    removing = false;
    try {
      await del(`/profiles/${profileId}`);
      go('/more/profiles');
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
</script>

<Page
  title={p?.name ?? t('profiles.title')}
  subtitle={p ? t(`profiles.${p.kind}`) : ''}
  backTo="/more/profiles"
  backLabel={t('profiles.title')}
  narrow
>
  {#if error}
    <p class="note">{errorText(error)}</p>
  {:else if p}
    {#if p.editable}
      <form class="name" onsubmit={(e) => (e.preventDefault(), rename())}>
        <Field label={t('profiles.name')} bind:value={name} onblur={rename} />
      </form>
    {:else}
      <p class="note">{t('profiles.readonly', { name: p.owner || '?' })}</p>
    {/if}

    {#if modelOpts.length > 1}
      <List header={t('profiles.preview_for')}>
        <div class="pad"><Segmented options={modelOpts} bind:value={model} label={t('profiles.preview_for')} /></div>
      </List>
    {/if}
    <p class="note">
      {t('profiles.base_used', { name: p.base })}
      {#if p.fallback}<br />{t('profiles.fallback', { name: p.inherits })}{/if}
    </p>

    {#if p.kind === 'machine'}
      <p class="note">{t('profiles.machine_hint')}</p>
    {:else}
      <FieldList
        groups={GROUPS[p.kind]}
        fields={p.fields}
        defaults={p.defaults}
        bind:values
        {label}
        {groupLabel}
        disabled={!p.editable}
        onset={save}
      />
    {/if}

    {#if p.other.length}
      <List footer={showOther ? t('profiles.other_hint') : ''}>
        <Row
          title={t('profiles.other', { n: p.other.length })}
          onclick={() => (showOther = !showOther)}
          chevron={!showOther}
        />
        {#if showOther}
          <p class="keys">{p.other.join(', ')}</p>
        {/if}
      </List>
    {/if}

    {#if p.editable}
      <List>
        <Row title={t('profiles.delete')} danger onclick={() => (removing = true)} />
      </List>
    {/if}
  {/if}
</Page>

<Sheet open={removing} title={p?.name ?? ''} onclose={() => (removing = false)}>
  <p class="text">{t('profiles.delete_confirm')}</p>
  {#snippet actions()}
    <Button kind="danger" size="lg" full onclick={remove}>{t('common.delete')}</Button>
  {/snippet}
</Sheet>

<style>
  .name {
    margin-bottom: 20px;
  }
  .note {
    color: var(--text-2);
    font-size: 14px;
    margin: 0 4px 20px;
  }
  .pad {
    padding: 12px 16px;
  }
  .keys {
    margin: 0;
    padding: 10px 16px 14px;
    font-family: ui-monospace, monospace;
    font-size: 12px;
    color: var(--text-2);
    word-break: break-word;
  }
  .text {
    margin: 0 4px 16px;
  }
</style>
