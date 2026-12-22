<script>
  // Rename a printer, change model (e.g. another nozzle), address/access code, remove it (admins only).
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Field from './Field.svelte';
  import { api, get, put } from '../lib/api.js';
  import Segmented from './Segmented.svelte';
  import Switch from './Switch.svelte';
  import Row from './Row.svelte';
  import List from './List.svelte';
  import ModelPicker from './ModelPicker.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { store, upsertPrinter, modelLabel, refreshCatalog } from '../lib/printers.svelte.js';
  import { isQidiModel, hasQidiBox } from '../lib/qidi.js';
  import { caps, modelCaps } from '../lib/printer.js';

  let { printer = $bindable(null) } = $props();

  let open = $state(false);
  let name = $state('');
  let host = $state('');
  let code = $state('');
  let saving = $state(false);
  let confirmDelete = $state(false);
  let error = $state('');
  let cams = $state([]);
  let model = $state('');
  let picking = $state(false);
  let ntype = $state('');
  let noz = $state(null); // GET /printers/:id/nozzle
  let power = $state(''); // own power while printing in W, '' = model default
  let adaptiveMesh = $state(true); // Klipper: probe the bed only where the first layer lies
  // the start G-code probes the bed with BED_MESH_CALIBRATE (catalog.capabilities of the model)
  const canMesh = $derived(!!printer && modelCaps(printer, model, store.catalog).bed_mesh);
  let autoStart = $state(false); // queue across printers: start the next fitting order once the plate is clear
  let lanes = $state(''); // Klipper: filament lanes set by hand, '' = automatic (lib/lanes.js)
  // Klipper with a filament changer Klipper doesn't report; not the U1: it reports its slots itself
  const canLanes = $derived(!!printer && modelCaps(printer, model, store.catalog).manual_lanes);

  const nozzleTypes = $derived([
    { value: '', label: t('nozzle.auto') },
    { value: 'brass', label: t('nozzle.brass') },
    { value: 'stainless_steel', label: t('nozzle.stainless_steel') },
    { value: 'hardened_steel', label: t('nozzle.hardened_steel') },
  ]);
  const mm = (d) => (d ? String(d).replace('.', t('nozzle.decimal')) : '');
  const nozzleNote = $derived(
    [
      noz?.reported?.diameter ? t('nozzle.reported', { d: mm(noz.reported.diameter) }) : '',
      !ntype ? autoText : '',
      t('nozzle.type_hint'),
    ]
      .filter(Boolean)
      .join(' '),
  );
  // what "Auto" means right now: reported by the printer, else from the profile
  const autoText = $derived.by(() => {
    if (!noz) return '';
    const rep = noz.reported?.type;
    if (rep) return t('nozzle.auto_reported', { type: t('nozzle.' + rep) });
    if (noz.profile?.type) return t('nozzle.auto_profile', { type: t('nozzle.' + noz.profile.type) });
    return '';
  });

  $effect(() => {
    if (printer) {
      name = printer.name;
      model = printer.model;
      picking = false;
      host = printer.host;
      code = '';
      error = '';
      confirmDelete = false;
      cams = [];
      ntype = printer.settings?.nozzle_type || '';
      power = printer.settings?.power_w ? String(printer.settings.power_w) : '';
      autoStart = !!printer.settings?.auto_start;
      adaptiveMesh = printer.settings?.adaptive_mesh !== false;
      lanes = printer.settings?.lanes ? String(printer.settings.lanes) : '';
      noz = null;
      get(`/printers/${printer.id}/nozzle`)
        .then((r) => (noz = r))
        .catch(() => {});
      get(`/printers/${printer.id}/cameras`)
        .then((r) => (cams = r.cameras))
        .catch(() => {});
      open = true;
    }
  });

  function close() {
    open = false;
    printer = null;
  }

  async function save(e) {
    e?.preventDefault();
    saving = true;
    error = '';
    try {
      const body = {};
      if (name.trim() && name.trim() !== printer.name) body.name = name.trim();
      if (host.trim() && host.trim() !== printer.host) body.host = host.trim();
      if (code.trim()) body.access_code = code.trim();
      if (model && model !== printer.model) body.model = model;
      if (ntype !== (printer.settings?.nozzle_type || '')) body.nozzle_type = ntype;
      const w = power.trim() ? Math.round(Number(power.trim().replace(',', '.'))) : 0;
      if (!Number.isFinite(w) || w < 0 || w > 3000) {
        error = t('printers.power_hint', { w: printer.power_w_default ?? 120 });
        return;
      }
      if (w !== (printer.settings?.power_w || 0)) body.power_w = w;
      if (autoStart !== !!printer.settings?.auto_start) body.auto_start = autoStart;
      if (canMesh && adaptiveMesh !== (printer.settings?.adaptive_mesh !== false)) body.adaptive_mesh = adaptiveMesh;
      if (canLanes) {
        const n = lanes.trim() ? Number(lanes.trim()) : 0;
        if (!Number.isInteger(n) || n < 0 || n > 16) {
          error = t('printers.lanes_hint');
          return;
        }
        if (n !== (printer.settings?.lanes || 0)) body.lanes = n;
      }
      if (Object.keys(body).length) upsertPrinter(await api(`/printers/${printer.id}`, { method: 'PATCH', body }));
      if (body.model) await refreshCatalog();
      const clean = cams
        .filter((c) => c.url.trim())
        .map((c) => ({ name: c.name.trim(), url: c.url.trim(), kind: c.kind }));
      upsertPrinter(await put(`/printers/${printer.id}/cameras`, { cameras: clean }));
      toast(t('common.saved'));
      close();
    } catch (err) {
      error = errorText(err);
    } finally {
      saving = false;
    }
  }

  async function remove() {
    saving = true;
    try {
      await api(`/printers/${printer.id}`, { method: 'DELETE' });
      store.printers = store.printers.filter((p) => p.id !== printer.id);
      close();
    } catch (err) {
      error = errorText(err);
    } finally {
      saving = false;
    }
  }
</script>

<Sheet bind:open title={printer?.name ?? ''} onclose={close}>
  {#if printer}
    {#if picking}
      <ModelPicker
        value={model}
        protocol={printer.protocol}
        onpick={(id) => {
          model = id;
          picking = false;
        }}
      />
      <Button kind="plain" full onclick={() => (picking = false)}>{t('common.back')}</Button>
    {:else if !confirmDelete}
      <form onsubmit={save}>
        {#if printer.serial}<p class="model">{printer.serial}</p>{/if}
        <List header={t('add.model')} footer={t('printers.model_hint')}>
          <Row title={modelLabel(model)} onclick={() => (picking = true)} chevron />
        </List>
        {#if noz?.suggest && model === printer.model}
          <div class="suggest">
            <p>{t('nozzle.mismatch', { reported: mm(noz.reported?.diameter), profile: mm(noz.profile?.diameter) })}</p>
            <Button kind="secondary" size="sm" onclick={() => (model = noz.suggest.model)}>
              {t('nozzle.switch', { model: noz.suggest.label })}
            </Button>
          </div>
        {/if}
        <p class="lbl">{t('nozzle.type')}</p>
        <Segmented options={nozzleTypes} bind:value={ntype} />
        <p class="note">{nozzleNote}</p>
        <Field
          label={t('printers.power_w')}
          hint={t('printers.power_hint', { w: printer.power_w_default ?? 120 })}
          bind:value={power}
          inputmode="numeric"
          placeholder={String(printer.power_w_default ?? 120)}
        />
        {#if canLanes && hasQidiBox(printer.state)}
          <p class="lbl">{t('qidi.lanes_box')}</p>
        {:else if canLanes}
          <Field label={t('printers.lanes')} hint={t('printers.lanes_hint')} bind:value={lanes} inputmode="numeric" />
        {/if}
        {#if canMesh}
          <List footer={t('printers.adaptive_mesh_hint')}>
            <Row title={t('printers.adaptive_mesh')}>
              {#snippet trailing()}<Switch bind:checked={adaptiveMesh} label={t('printers.adaptive_mesh')} />{/snippet}
            </Row>
          </List>
        {/if}
        <List footer={t('auto_start.hint')}>
          <Row title={t('auto_start.title')}>
            {#snippet trailing()}<Switch bind:checked={autoStart} label={t('auto_start.title')} />{/snippet}
          </Row>
        </List>
        <Field label={t('printers.name')} bind:value={name} required />
        <Field label={t('printers.host')} bind:value={host} required />
        {#if printer.protocol === 'bambu'}
          <Field
            label={t('printers.access_code')}
            hint={t('printers.access_code_keep')}
            bind:value={code}
            type="password"
          />
        {:else if printer.protocol === 'prusalink'}
          <Field
            label={t('add.prusa_password')}
            hint={t('printers.access_code_keep')}
            bind:value={code}
            type="password"
          />
        {:else if caps(printer).experimental === 'anycubic'}
          <p class="lbl">{t('anycubic.experimental')}</p>
        {:else if hasQidiBox(printer.state) || isQidiModel(printer.model)}
          <p class="lbl">{t('qidi.experimental')} {t('qidi.mapping_note')}</p>
        {/if}
        <p class="lbl">{t('detail.extra_cams')}</p>
        {#each cams as c, i}
          <div class="cam">
            <Field label={t('detail.cam_name')} bind:value={c.name} placeholder={t('detail.cam_n', { n: i + 2 })} />
            <Field label={t('detail.cam_url')} bind:value={c.url} placeholder="http://…/stream" />
            <Segmented
              options={[
                { value: 'mjpeg', label: 'MJPEG' },
                { value: 'snapshot', label: t('detail.cam_snapshot') },
              ]}
              bind:value={c.kind}
            />
            <Button kind="plain" size="sm" onclick={() => cams.splice(i, 1)}>{t('common.delete')}</Button>
          </div>
        {/each}
        {#if cams.length < 6}
          <Button kind="secondary" size="sm" onclick={() => cams.push({ name: '', url: '', kind: 'mjpeg' })}>
            {t('detail.add_cam')}
          </Button>
        {/if}
        <p class="note">{t('detail.cam_hint')}</p>
        {#if error}<p class="error">{error}</p>{/if}
        <Button type="submit" size="lg" full busy={saving}>{t('common.save')}</Button>
        <div class="del">
          <Button kind="danger" full onclick={() => (confirmDelete = true)}>{t('printers.delete')}</Button>
        </div>
      </form>
    {:else}
      <p class="text">{t('printers.delete_confirm', { name: printer.name })}</p>
      {#if error}<p class="error">{error}</p>{/if}
      <Button kind="danger" size="lg" full busy={saving} onclick={remove}>{t('printers.delete')}</Button>
      <Button kind="plain" full onclick={() => (confirmDelete = false)}>{t('common.cancel')}</Button>
    {/if}
  {/if}
</Sheet>

<style>
  .model {
    color: var(--text-2);
    font-size: 14px;
    margin: 0 4px 16px;
  }
  .error {
    color: var(--danger);
    font-size: 14px;
    margin: 0 4px 12px;
  }
  .lbl {
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
    margin: 8px 4px 8px;
  }
  .cam {
    padding: 12px;
    border-radius: var(--r);
    background: var(--fill);
    margin-bottom: 10px;
  }
  .note {
    font-size: 13px;
    color: var(--text-2);
    margin: 8px 4px 20px;
  }
  .suggest {
    padding: 12px;
    border-radius: var(--r);
    background: var(--fill);
    margin: -8px 0 16px;
    font-size: 14px;
  }
  .suggest p {
    margin: 0 0 10px;
  }
  .del {
    margin-top: 24px;
  }
  .text {
    font-size: 16px;
    color: var(--text-2);
    margin-bottom: 20px;
  }
</style>
