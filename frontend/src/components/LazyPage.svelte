<script>
  // A page from its own chunk (lib/lazy.svelte.js): splash while it loads, then the page.
  // A failed chunk (older deploy) reloads the app once; if that does not help, an error with "Retry".
  import Icon from './Icon.svelte';
  import Button from './Button.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { reloadOnce } from '../lib/lazy.svelte.js';
  import { bootDone } from '../lib/boot.js';

  let { page, props = {} } = $props();

  let failed = $state(false);
  $effect(() => {
    failed = false;
    page.load().catch((e) => {
      if (!reloadOnce(e)) failed = true;
    });
  });

  const Page = $derived(page.component);

  // the first page (or its error) is there: the start splash from index.html can go
  $effect(() => {
    if (Page || failed) bootDone();
  });
</script>

{#if Page}
  <Page {...props} />
{:else if failed}
  <div class="splash">
    <Icon name="wifi-off" size={44} stroke={1.6} />
    <p class="subhead">{t('errors.network')}</p>
    <Button kind="secondary" onclick={() => location.reload()}>{t('common.retry')}</Button>
  </div>
{:else}
  <!-- shown only if loading takes a moment, so quick page changes don't flash -->
  <div class="splash wait"><img src="icon.svg" alt="" width="64" height="64" /></div>
{/if}

<style>
  .splash {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 16px;
    padding: 24px;
    text-align: center;
    color: var(--text-2);
  }
  .wait {
    animation: appear 0.2s 0.15s both;
  }
  .splash img {
    border-radius: 15px;
    animation: breathe 1.6s ease-in-out infinite;
  }
  @keyframes appear {
    from {
      opacity: 0;
    }
  }
  @keyframes breathe {
    50% {
      transform: scale(0.94);
      opacity: 0.7;
    }
  }
</style>
