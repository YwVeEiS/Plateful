<script>
  // "Add printer": searches the network on open, tap a hit or enter by hand.
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Field from './Field.svelte';
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Icon from './Icon.svelte';
  import Switch from './Switch.svelte';
  import ModelPicker from './ModelPicker.svelte';
  import { post } from '../lib/api.js';
  import { shortName } from '../lib/names.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { store, upsertPrinter, modelLabel, refreshCatalog } from '../lib/printers.svelte.js';
  import { isQidiModel } from '../lib/qidi.js';

  let { open = $bindable(false) } = $props();

  let searching = $state(false);
  let found = $state([]);
  let form = $state(null); // {name, model, host, serial, access_code}
  let saving = $state(false);
  let error = $state('');
  let picking = $state(false);
  let picked = $state(null); // entry from the picker (label, protocol) until the catalog knows the model

  const formProtocol = $derived(
    form ? (picked?.id === form.model ? picked.protocol : store.catalog?.models?.[form.model]?.protocol) : null,
  );
  const isBambu = $derived(formProtocol === 'bambu');
  const isPrusa = $derived(formProtocol === 'prusalink');
  const isAnycubic = $derived(formProtocol === 'anycubic');
  const isQidi = $derived(formProtocol === 'moonraker' && isQidiModel(form?.model));
  let rinkhals = $state(false); // Anycubic with the Rinkhals firmware: reached over Moonraker instead of LAN Mode
  const formLabel = $derived(form?.model ? (picked?.id === form.model ? picked.label : modelLabel(form.model)) : '');

  $effect(() => {
    if (open) {
      form = null;
      error = '';
      picking = false;
      picked = null;
      rinkhals = false;
      search();
    }
  });

  async function search() {
    searching = true;
    try {
      found = (await post('/printers/discover')).found;
    } catch (e) {
      found = [];
      toast(errorText(e), { kind: 'error' });
    } finally {
      searching = false;
    }
  }

  function pick(f) {
    error = '';
    form = {
      name: f.name || modelLabel(f.model),
      model: f.model || null,
      host: f.host,
      serial: f.serial || '',
      access_code: '',
      protocol: f.protocol || null,
    };
    picking = !f.model; // a printer Plateful can't tell the model of: choose it first
  }

  function manual() {
    error = '';
    form = { name: '', model: 'snapmaker_u1', host: '', serial: '', access_code: '' };
  }

  async function save(e) {
    e?.preventDefault();
    saving = true;
    error = '';
    try {
      const body = { name: form.name.trim() || formLabel, model: form.model, host: form.host.trim() };
      if (isBambu) {
        body.serial = form.serial.trim();
        body.access_code = form.access_code.trim();
      } else if (isPrusa) {
        body.access_code = form.access_code.trim();
      } else if (isAnycubic && rinkhals) {
        body.protocol = 'moonraker';
      }
      const p = await post('/printers', body);
      await refreshCatalog();
      upsertPrinter(p);
      toast(t('add.added', { name: shortName(p.name) }));
      open = false;
    } catch (err) {
      error = errorText(err);
    } finally {
      saving = false;
    }
  }

  function subtitle(f) {
    const parts = [f.model ? modelLabel(f.model) : f.model_code || f.printer_type || '', f.host];
    if (f.known) parts.push(t('add.known'));
    else if (f.lan_mode === false) parts.push(t('add.cloud'));
    return parts.filter(Boolean).join(' · ');
  }
</script>

<Sheet bind:open title={t('add.title')}>
  {#if !form}
    <List header={searching ? t('add.searching') : t('add.found')}>
      {#if searching && !found.length}
        <Row><span class="searching"><span class="spin"></span>{t('add.searching')}</span></Row>
      {:else if !found.length}
        <Row title={t('add.none_found')} />
      {/if}
      {#each found as f (f.host + (f.serial || ''))}
        <Row
          icon="printer"
          title={f.name || modelLabel(f.model)}
          subtitle={subtitle(f)}
          disabled={f.known}
          onclick={() => pick(f)}
          chevron
        />
      {/each}
    </List>
    <div class="row-btns">
      <Button kind="secondary" busy={searching} onclick={search}>
        <Icon name="refresh" size={17} stroke={2} />{t('add.search_again')}
      </Button>
      <Button kind="plain" onclick={manual}>{t('add.manual')}</Button>
    </div>
  {:else if picking}
    <ModelPicker
      value={form.model}
      protocol={form.protocol}
      onpick={(id, m) => {
        form.model = id;
        picked = m;
        picking = false;
      }}
    />
    <Button kind="plain" full onclick={() => (form.model ? (picking = false) : (form = null))}>
      {t('common.back')}
    </Button>
  {:else}
    <form onsubmit={save}>
      <List header={t('add.model')} footer={t('add.model_hint')}>
        <Row title={formLabel} onclick={() => (picking = true)} chevron />
      </List>
      <Field label={t('printers.name')} bind:value={form.name} placeholder={formLabel} />
      <Field label={t('printers.host')} hint={t('add.host_hint')} bind:value={form.host} required inputmode="decimal" />
      {#if isBambu}
        <Field label={t('add.serial')} hint={t('add.serial_hint')} bind:value={form.serial} required />
        <Field
          label={t('printers.access_code')}
          hint={t('add.access_code_hint')}
          bind:value={form.access_code}
          type="password"
          required
        />
        <p class="note">{t('add.lan_note')}</p>
      {:else if isPrusa}
        <Field
          label={t('add.prusa_password')}
          hint={t('add.prusa_password_hint')}
          bind:value={form.access_code}
          type="password"
          required
        />
      {:else if isAnycubic}
        <List footer={t('anycubic.rinkhals_hint')}>
          <Row title={t('anycubic.rinkhals')}>
            {#snippet trailing()}<Switch bind:checked={rinkhals} label={t('anycubic.rinkhals')} />{/snippet}
          </Row>
        </List>
        {#if !rinkhals}
          <p class="note">{t('anycubic.lan_note')}</p>
          <p class="note">{t('anycubic.experimental')}</p>
        {/if}
      {:else if isQidi}
        <p class="note">{t('qidi.experimental')}</p>
        <p class="note">{t('qidi.mapping_note')}</p>
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
      <Button type="submit" size="lg" full busy={saving} disabled={!form.model}>{t('add.connect')}</Button>
      <Button kind="plain" full onclick={() => (form = null)}>{t('common.back')}</Button>
    </form>
  {/if}
</Sheet>

<style>
  .row-btns {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    margin-top: -12px;
  }
  .searching {
    display: flex;
    align-items: center;
    gap: 10px;
    color: var(--text-2);
  }
  .spin {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .lbl {
    display: block;
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
    padding: 0 0 6px 4px;
  }
  .select {
    width: 100%;
    height: 50px;
    padding: 0 14px;
    margin-bottom: 16px;
    border-radius: var(--r);
    border: 0;
    background: var(--surface);
    box-shadow: inset 0 0 0 1px var(--separator);
    font-size: 17px;
  }
  .note {
    font-size: 13px;
    color: var(--text-2);
    margin: -4px 4px 16px;
  }
  .error {
    color: var(--danger);
    font-size: 14px;
    margin: 0 4px 12px;
  }
  form :global(.btn.plain) {
    margin-top: 6px;
  }
</style>
