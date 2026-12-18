<script>
  // Dialog: a sheet from the bottom on phones, centred on desktop (side: on the right edge, full height).
  // Closes with Esc, a click outside or "Close".
  import Name from './Name.svelte';
  import { t } from '../lib/i18n.svelte.js';

  let { open = $bindable(false), title = '', side = false, onclose, children, actions } = $props();

  let dialog = $state();

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  });

  function close() {
    open = false;
    onclose?.();
  }
</script>

<dialog
  bind:this={dialog}
  class:side
  onclose={() => open && close()}
  onclick={(e) => e.target === dialog && close()}
  aria-label={title}
>
  <div class="sheet">
    <header>
      <span class="grabber" aria-hidden="true"></span>
      <h2 class="headline"><Name name={title} lines={1} expand={false} /></h2>
      <button type="button" class="close" onclick={close}>{t('common.close')}</button>
    </header>
    <div class="body">{@render children?.()}</div>
    {#if actions}<footer>{@render actions()}</footer>{/if}
  </div>
</dialog>

<style>
  dialog {
    padding: 0;
    border: 0;
    background: transparent;
    color: inherit;
    max-width: none;
    max-height: none;
    width: 100%;
    height: 100%;
    margin: 0;
    display: flex;
    align-items: flex-end;
    justify-content: center;
  }
  dialog:not([open]) {
    display: none;
  }
  dialog::backdrop {
    background: var(--overlay);
    animation: fade var(--dur) ease;
  }
  .sheet {
    width: 100%;
    max-height: 92dvh;
    display: flex;
    flex-direction: column;
    background: var(--bg);
    border-radius: var(--r-lg) var(--r-lg) 0 0;
    box-shadow: var(--shadow-lg);
    padding-bottom: var(--safe-bottom);
    animation: up 0.36s var(--ease);
  }
  header {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 18px 96px 10px;
  }
  header .headline {
    margin: 0;
    min-width: 0;
    overflow: hidden;
  }
  .grabber {
    position: absolute;
    top: 6px;
    width: 36px;
    height: 5px;
    border-radius: 3px;
    background: var(--fill-2);
  }
  .close {
    position: absolute;
    right: 8px;
    border: 0;
    background: none;
    color: var(--accent);
    font-weight: 600;
    padding: 8px;
  }
  .body {
    overflow: auto;
    padding: 12px 20px 20px;
  }
  footer {
    padding: 0 20px 20px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  @media (min-width: 768px) {
    dialog {
      align-items: center;
    }
    .sheet {
      width: min(520px, 92vw);
      border-radius: var(--r-xl);
      padding-bottom: 0;
      animation: pop 0.3s var(--ease);
    }
    .grabber {
      display: none;
    }
    dialog.side {
      justify-content: flex-end;
      align-items: stretch;
    }
    dialog.side .sheet {
      width: min(440px, 92vw);
      max-height: none;
      border-radius: var(--r-xl) 0 0 var(--r-xl);
      animation: in-right 0.32s var(--ease);
    }
  }
  @keyframes in-right {
    from {
      transform: translateX(100%);
    }
  }
  @keyframes up {
    from {
      transform: translateY(100%);
    }
  }
  @keyframes pop {
    from {
      transform: scale(0.94);
      opacity: 0;
    }
  }
  @keyframes fade {
    from {
      opacity: 0;
    }
  }
</style>
