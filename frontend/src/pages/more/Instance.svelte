<script>
  // Admin: name, default language and accent colour of the installation.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Field from '../../components/Field.svelte';
  import Button from '../../components/Button.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import AccentPicker from '../../components/AccentPicker.svelte';
  import { put, post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { session, applyLook } from '../../lib/session.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';

  let name = $state(session.app.instance_name);
  let busy = $state(false);
  let spoolman = $state(session.app.spoolman_url || '');
  let perKg = $state(String(session.app.price_per_kg ?? 20).replace('.', ','));
  let currency = $state(session.app.currency || 'EUR');

  function spoolValues() {
    const n = Number(perKg.replace(',', '.'));
    return {
      spoolman_url: spoolman.trim(),
      price_per_kg: Number.isFinite(n) ? n : 20,
      currency: currency.trim().toUpperCase(),
    };
  }
  const spoolDirty = $derived.by(() => {
    const v = spoolValues();
    return (
      v.spoolman_url !== (session.app.spoolman_url || '') ||
      v.price_per_kg !== session.app.price_per_kg ||
      v.currency !== session.app.currency
    );
  });

  // electricity price for the estimated power cost (statistics, print page)
  let perKwh = $state(String(session.app.price_per_kwh ?? 0.35).replace('.', ','));
  const kwhValue = $derived(Number(perKwh.replace(',', '.')));
  const kwhOk = $derived(perKwh.trim() !== '' && Number.isFinite(kwhValue) && kwhValue >= 0 && kwhValue <= 100);
  const kwhDirty = $derived(kwhOk && kwhValue !== session.app.price_per_kwh);

  let detUrl = $state(session.app.detect_url || '');
  let detToken = $state('');
  let detBase = $state(session.app.detect_base || '');
  let testing = $state(false);
  const detDirty = $derived(
    detUrl.trim() !== (session.app.detect_url || '') ||
      detBase.trim() !== (session.app.detect_base || '') ||
      !!detToken.trim(),
  );

  async function saveDetect() {
    const v = { detect_url: detUrl.trim(), detect_base: detBase.trim() };
    if (detToken.trim()) v.detect_token = detToken.trim();
    await save(v);
    detToken = '';
    detUrl = session.app.detect_url || '';
    detBase = session.app.detect_base || '';
  }

  // README section "AI failure detection" (Docker Compose profile `detect`)
  const guideUrl = `${import.meta.env.VITE_SOURCE_URL || 'https://github.com/YwVeEiS/Plateful'}#ai-failure-detection-obico-ml-api`;

  async function testDetect() {
    testing = true;
    try {
      const r = await post('/detect/test');
      toast(r.image ? t('detect.test_image', { score: String(r.score).replace('.', ',') }) : t('detect.test_ok'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      testing = false;
    }
  }

  async function save(values) {
    busy = true;
    try {
      session.app = await put('/admin/settings', values);
      name = session.app.instance_name;
      spoolman = session.app.spoolman_url || '';
      applyLook();
      toast(t('common.saved'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }
</script>

<Page title={t('instance.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <form
    onsubmit={(e) => {
      e.preventDefault();
      save({ instance_name: name });
    }}
  >
    <Field label={t('instance.name')} hint={t('setup.instance_name_hint')} bind:value={name} maxlength="40" />
    <div class="save">
      <Button type="submit" kind="secondary" {busy} disabled={name === session.app.instance_name}>
        {t('common.save')}
      </Button>
    </div>
  </form>

  <List header={t('instance.default_language')} footer={t('instance.default_language_hint')}>
    <div class="pad">
      <Segmented
        value={session.app.default_language}
        label={t('instance.default_language')}
        onchange={(v) => save({ default_language: v })}
        options={[
          { value: 'auto', label: t('appearance.language_auto') },
          { value: 'de', label: 'Deutsch' },
          { value: 'en', label: 'English' },
        ]}
      />
    </div>
  </List>

  <List header={t('instance.accent')}>
    <AccentPicker value={session.app.accent} onchange={(v) => save({ accent: v })} />
  </List>

  <List header={t('instance.spools_header')} footer={t('instance.spools_footer')}>
    <form
      class="pad fields"
      onsubmit={(e) => {
        e.preventDefault();
        save(spoolValues());
      }}
    >
      <Field
        label={t('instance.spoolman_url')}
        hint={t('instance.spoolman_hint')}
        bind:value={spoolman}
        type="url"
        placeholder="http://192.168.1.10:7912"
      />
      <div class="two">
        <Field label={t('instance.price_per_kg')} inputmode="decimal" bind:value={perKg} />
        <Field label={t('instance.currency')} bind:value={currency} maxlength="3" />
      </div>
      <div class="save inline">
        <Button type="submit" kind="secondary" {busy} disabled={!spoolDirty}>{t('common.save')}</Button>
      </div>
    </form>
  </List>

  <List header={t('instance.power_header')} footer={t('instance.power_footer')}>
    <form
      class="pad fields"
      onsubmit={(e) => {
        e.preventDefault();
        if (kwhOk) save({ price_per_kwh: kwhValue });
      }}
    >
      <Field label={t('instance.price_per_kwh')} inputmode="decimal" bind:value={perKwh} />
      <div class="save inline">
        <Button type="submit" kind="secondary" {busy} disabled={!kwhDirty}>{t('common.save')}</Button>
      </div>
    </form>
  </List>

  <List header={t('detect.settings_header')} footer={t('detect.settings_footer')}>
    <form
      class="pad fields"
      onsubmit={(e) => {
        e.preventDefault();
        saveDetect();
      }}
    >
      <Field label={t('detect.url')} bind:value={detUrl} type="url" placeholder="http://192.168.1.10:3333" />
      <Field
        label={t('detect.token')}
        bind:value={detToken}
        type="password"
        autocomplete="off"
        placeholder={session.app.detect_token_set ? t('detect.token_set') : ''}
      />
      <Field
        label={t('detect.base')}
        hint={t('detect.base_hint')}
        bind:value={detBase}
        type="url"
        placeholder="http://192.168.1.10:8321"
      />
      <a class="guide" href={guideUrl} target="_blank" rel="noopener">{t('detect.setup_guide')}</a>
      <p class="hint">{t('detect.setup_guide_hint')}</p>
      <div class="save inline">
        {#if session.app.detect_url}
          <Button kind="gray" busy={testing} onclick={testDetect}>{t('detect.test')}</Button>
        {/if}
        <Button type="submit" kind="secondary" {busy} disabled={!detDirty}>{t('common.save')}</Button>
      </div>
    </form>
  </List>
</Page>

<style>
  .save {
    display: flex;
    justify-content: flex-end;
    margin: -4px 0 28px;
  }
  .pad {
    padding: 12px 16px;
  }
  .fields {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .two {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
    gap: 12px;
  }
  .guide {
    font-size: 15px;
    color: var(--accent);
    text-decoration: none;
    overflow-wrap: anywhere;
  }
  .hint {
    margin: -8px 0 0;
    font-size: 13px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .save.inline {
    margin: 0;
    gap: 8px;
  }
</style>
