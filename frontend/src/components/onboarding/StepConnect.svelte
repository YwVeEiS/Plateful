<script>
  // Step 2: connect the picked printer. Klipper/U1 needs nothing; Bambu needs the access code (with instructions
  // for LAN and developer mode first if the search saw LAN mode off); Prusa needs the PrusaLink password.
  // Adding checks the connection right away (POST /api/printers), errors come with clear texts (errors.bambu_*).
  import Button from '../Button.svelte';
  import Field from '../Field.svelte';
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import ModelPicker from '../ModelPicker.svelte';
  import { post } from '../../lib/api.js';
  import { shortName } from '../../lib/names.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { store, upsertPrinter, modelLabel, refreshCatalog } from '../../lib/printers.svelte.js';
  import { connectKind, validAccessCode } from '../../lib/onboarding.js';

  let { hit, onconnected, onback } = $props();

  // svelte-ignore state_referenced_locally
  let form = $state({
    name: hit.name || '',
    model: hit.model || null,
    host: hit.host || '',
    serial: hit.serial || '',
    code: '',
  });
  let picked = $state(null); // entry from the picker until the catalog knows the model
  // svelte-ignore state_referenced_locally
  let picking = $state(!hit.model);
  let lanOk = $state(false);
  let busy = $state(false);
  let error = $state('');

  const protocol = $derived(
    (picked?.id === form.model ? picked.protocol : store.catalog?.models?.[form.model]?.protocol) ||
      hit.protocol ||
      null,
  );
  const label = $derived(form.model ? (picked?.id === form.model ? picked.label : modelLabel(form.model)) : '');
  const kind = $derived(connectKind({ protocol, lan_mode: hit.lan_mode }));
  const showLan = $derived(kind === 'bambu_lan' && !lanOk);
  const showAnycubicLan = $derived(kind === 'anycubic_lan' && !lanOk);
  const needsCode = $derived(kind === 'bambu' || kind === 'bambu_lan');

  async function connect(e) {
    e?.preventDefault();
    error = '';
    if (needsCode && !validAccessCode(form.code)) return (error = t('onboarding.code_invalid'));
    busy = true;
    try {
      const body = { name: form.name.trim() || label, model: form.model, host: form.host.trim() };
      if (needsCode) {
        body.serial = form.serial.trim();
        body.access_code = form.code.trim();
      } else if (kind === 'prusa') {
        body.access_code = form.code.trim();
      }
      const p = await post('/printers', body);
      await refreshCatalog();
      upsertPrinter(p);
      toast(t('onboarding.connected', { name: shortName(p.name) }));
      onconnected(p.id);
    } catch (err) {
      error = errorText(err);
    } finally {
      busy = false;
    }
  }
</script>

<h2 class="ob-title">{showLan || showAnycubicLan ? t('onboarding.lan_title') : t('onboarding.connect_title')}</h2>

{#if picking}
  <p class="ob-text">{t('onboarding.choose_model')}</p>
  <ModelPicker
    value={form.model}
    protocol={hit.protocol}
    onpick={(id, m) => {
      form.model = id;
      picked = m;
      picking = false;
    }}
  />
  <div class="ob-actions">
    <Button kind="plain" full onclick={() => (form.model ? (picking = false) : onback())}>{t('common.back')}</Button>
  </div>
{:else if showLan}
  <p class="ob-text">{t('onboarding.lan_text')}</p>
  <img class="ob-img" src="onboarding/bambu-lan.svg" alt={t('onboarding.lan_img')} width="280" height="180" />
  <ol class="steps">
    {#each ['lan_1', 'lan_2', 'lan_3', 'lan_4'] as k (k)}<li>{t(`onboarding.${k}`)}</li>{/each}
  </ol>
  <div class="ob-actions">
    <Button size="lg" full onclick={() => (lanOk = true)}>{t('onboarding.lan_done')}</Button>
    <Button kind="plain" full onclick={onback}>{t('common.back')}</Button>
  </div>
{:else if showAnycubicLan}
  <p class="ob-text">{t('anycubic.lan_text')}</p>
  <ol class="steps">
    {#each ['lan_1', 'lan_2', 'lan_3'] as k (k)}<li>{t(`anycubic.${k}`)}</li>{/each}
  </ol>
  <div class="ob-actions">
    <Button size="lg" full onclick={() => (lanOk = true)}>{t('onboarding.lan_done')}</Button>
    <Button kind="plain" full onclick={onback}>{t('common.back')}</Button>
  </div>
{:else}
  <p class="ob-text">
    {kind === 'prusa'
      ? t('onboarding.connect_text_prusa')
      : needsCode
        ? t('onboarding.connect_text_bambu')
        : kind.startsWith('anycubic')
          ? t('anycubic.connect_text')
          : t('onboarding.connect_text_none')}
  </p>
  <form onsubmit={connect}>
    <List header={t('onboarding.model')}>
      <Row title={label} onclick={() => (picking = true)} chevron />
    </List>
    <Field label={t('printers.name')} bind:value={form.name} placeholder={label} maxlength="60" />
    {#if hit.manual}
      <Field label={t('printers.host')} hint={t('add.host_hint')} bind:value={form.host} required inputmode="decimal" />
    {/if}
    {#if needsCode}
      <img class="ob-img" src="onboarding/bambu-code.svg" alt={t('onboarding.code_img')} width="280" height="180" />
      <p class="ob-note">{t('onboarding.code_where')}</p>
      <Field label={t('onboarding.code_title')} bind:value={form.code} maxlength="8" autocomplete="off" required />
      {#if hit.serial}
        <p class="ob-note">{t('onboarding.serial_prefilled')}</p>
      {:else}
        <Field label={t('add.serial')} hint={t('add.serial_hint')} bind:value={form.serial} required />
      {/if}
    {:else if kind === 'prusa'}
      <img
        class="ob-img"
        src="onboarding/prusa-password.svg"
        alt={t('onboarding.prusa_img')}
        width="280"
        height="180"
      />
      <p class="ob-note">{t('onboarding.prusa_where')}</p>
      <Field label={t('add.prusa_password')} bind:value={form.code} type="password" required />
    {/if}
    {#if error}<p class="ob-error" role="alert">{error}</p>{/if}
    <div class="ob-actions">
      <Button type="submit" size="lg" full {busy} disabled={!form.model}>
        {busy ? t('onboarding.connecting') : t('onboarding.connect')}
      </Button>
      <Button
        kind="plain"
        full
        onclick={() => (kind === 'bambu_lan' || kind === 'anycubic_lan' ? (lanOk = false) : onback())}
      >
        {t('common.back')}
      </Button>
    </div>
  </form>
{/if}

<style>
  .steps {
    margin: 0 0 8px;
    padding-left: 22px;
    color: var(--text);
  }
  .steps li + li {
    margin-top: 6px;
  }
</style>
