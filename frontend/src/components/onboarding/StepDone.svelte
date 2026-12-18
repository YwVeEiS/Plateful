<script>
  // Step 6: done. Turn on notifications (same flow as More → Notifications), a word about the apps and,
  // if the ML API is configured, a link to the failure detection of the printer.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Button from '../Button.svelte';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { go } from '../../lib/router.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { pushSupport, pushStatus, enablePush } from '../../lib/push.js';

  let { printer = null, push = false, detect = false } = $props();

  const androidApp = navigator.userAgent.includes('Plateful-Android/');
  const support = androidApp ? 'android' : pushSupport();
  let pushOn = $state(false);
  let busy = $state(false);

  if (support === 'ok')
    pushStatus()
      .then((s) => (pushOn = s.subscribed))
      .catch(() => {});

  async function turnOn() {
    busy = true;
    try {
      await enablePush({ finished: true, problem: true, paused: true, queue: true, refill: true });
      pushOn = true;
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }
</script>

<img class="ob-img done-icon" src="icon.svg" alt="" width="72" height="72" />
<h2 class="ob-title">{t('onboarding.done_title')}</h2>
<p class="ob-text">{t('onboarding.done_text')}</p>

<List
  header={t('onboarding.push_title')}
  footer={support === 'android'
    ? t('onboarding.push_android')
    : support === 'ok' && push
      ? t('onboarding.push_text')
      : t('onboarding.push_unsupported')}
>
  {#if support === 'ok' && push}
    {#if pushOn}
      <Row icon="bell" tint="#ff3b30" title={t('onboarding.push_enabled')} />
    {:else}
      <Row icon="bell" tint="#ff3b30" title={t('onboarding.push_on')} onclick={busy ? undefined : turnOn} chevron />
    {/if}
  {:else}
    <Row icon="bell" tint="#ff3b30" title={t('more.notifications')} href="#/more/notifications" chevron />
  {/if}
</List>

{#if !androidApp}
  <div class="tip">
    <h3>{t('onboarding.apps_title')}</h3>
    <p>{t('onboarding.apps_text')}</p>
  </div>
{/if}

{#if detect && printer}
  <div class="tip">
    <h3>{t('onboarding.detect_title')}</h3>
    <p>{t('onboarding.detect_text')}</p>
    <Button kind="secondary" href={`#/printer/${printer.id}`}>{t('onboarding.detect_setup')}</Button>
  </div>
{/if}

<div class="ob-actions">
  <Button size="lg" full onclick={() => go('/')}>{t('onboarding.finish')}</Button>
</div>

<style>
  .done-icon {
    width: 72px;
    border-radius: 16px;
    margin-bottom: 12px;
  }
  .tip {
    padding: 14px 16px;
    border-radius: var(--r-lg);
    background: var(--fill);
    margin-bottom: 16px;
  }
  .tip h3 {
    font-size: 15px;
    margin: 0 0 4px;
  }
  .tip p {
    margin: 0 0 8px;
    color: var(--text-2);
    font-size: 14px;
  }
  .tip p:last-child {
    margin: 0;
  }
</style>
