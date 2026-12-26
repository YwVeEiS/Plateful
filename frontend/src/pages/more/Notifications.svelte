<script>
  // Switch push notifications on and off for this device, choose kinds, send a test.
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Switch from '../../components/Switch.svelte';
  import Button from '../../components/Button.svelte';
  import { post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { pushSupport, pushStatus, enablePush, disablePush, savePrefs } from '../../lib/push.js';
  import { session } from '../../lib/session.svelte.js';

  // wish accounts (family mode) only hear about their wishes; admins also about new wishes
  const KINDS = $derived(
    session.user?.is_requester
      ? ['wish']
      : session.user?.is_admin
        ? ['finished', 'problem', 'paused', 'refill', 'queue', 'maintenance', 'first_layer', 'swap', 'wish']
        : ['finished', 'problem', 'paused', 'refill', 'queue', 'maintenance', 'first_layer', 'swap'],
  );
  // The Android app gets the messages itself (PrintWatch, /api/push/notices), not by Web Push
  const androidApp = navigator.userAgent.includes('Plateful-Android/');
  const support = androidApp ? 'android' : pushSupport();
  let on = $state(false);
  let loaded = $state(false);
  let busy = $state(false);
  let prefs = $state({ finished: true, problem: true, paused: true, queue: true, refill: true, wish: true });

  if (support === 'ok') {
    pushStatus()
      .then((s) => {
        on = s.subscribed;
        if (s.prefs) prefs = { ...prefs, ...s.prefs };
      })
      .catch(() => {})
      .finally(() => (loaded = true));
  } else loaded = true;

  async function toggle(v) {
    busy = true;
    try {
      if (v) await enablePush(prefs);
      else await disablePush();
      on = v;
    } catch (e) {
      on = !v;
      toast(e.code === 'push_denied' ? t('notify.denied') : errorText(e), { kind: 'error', ms: 4500 });
    } finally {
      busy = false;
    }
  }

  async function setPref(k, v) {
    prefs[k] = v;
    try {
      await savePrefs(prefs);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }

  // picture: like a hit of the failure detection (sample frame and buttons), admins only
  async function test(picture = false) {
    busy = true;
    try {
      await post('/push/test', picture ? { image: true } : undefined);
      toast(picture ? t('detect.test_picture_sent') : t('notify.test_sent'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }
</script>

<Page title={t('notify.title')} backTo="/more" backLabel={t('more.title')} narrow>
  {#if androidApp}
    <List footer={t('notify.android_hint')}>
      <Row icon="bell" tint="#ff3b30" title={t('notify.this_device')} value={t('notify.android_on')} />
      <Row title={t('notify.android_settings')} href="plateful-app://notification-settings" chevron />
    </List>
    {#if session.user?.is_admin}
      <Button kind="secondary" full {busy} onclick={() => test(true)}>{t('detect.test_picture')}</Button>
    {/if}
  {:else if support !== 'ok'}
    <List footer={t(`notify.${support}`)}>
      <Row icon="bell" tint="#ff3b30" title={t('notify.this_device')} value={t('notify.not_here')} />
    </List>
  {:else}
    <List footer={t('notify.hint')}>
      <Row icon="bell" tint="#ff3b30" title={t('notify.this_device')}>
        {#snippet trailing()}
          <Switch checked={on} disabled={busy || !loaded} label={t('notify.this_device')} onchange={toggle} />
        {/snippet}
      </Row>
    </List>
    {#if on}
      <List header={t('notify.kinds')}>
        {#each KINDS as k (k)}
          <Row title={t(`notify.kind_${k}`)}>
            {#snippet trailing()}
              <Switch checked={prefs[k]} label={t(`notify.kind_${k}`)} onchange={(v) => setPref(k, v)} />
            {/snippet}
          </Row>
        {/each}
      </List>
      <div class="tests">
        <Button kind="secondary" full {busy} onclick={() => test()}>{t('notify.test')}</Button>
        {#if session.user?.is_admin}
          <Button kind="gray" full {busy} onclick={() => test(true)}>{t('detect.test_picture')}</Button>
        {/if}
      </div>
    {/if}
  {/if}
</Page>

<style>
  .tests {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
</style>
