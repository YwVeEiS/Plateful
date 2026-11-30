<script>
  // Seitenrahmen: großer Titel (iOS-Stil), optional Zurück-Knopf und Aktion rechts.
  // Beim Scrollen erscheint oben eine schmale Leiste mit dem Titel.
  import Icon from './Icon.svelte';
  import { back } from '../lib/router.svelte.js';
  import { t } from '../lib/i18n.svelte.js';

  let { title = '', backTo = '', backLabel = '', subtitle = '', narrow = false, wide = false, actions, children } = $props();

  let scrolled = $state(false);
  function onScroll() {
    scrolled = window.scrollY > 40;
  }
</script>

<svelte:window onscroll={onScroll} />

<div class="page" class:narrow class:wide>
  <div class="bar" class:show={scrolled || !!backTo}>
    <div class="bar-inner">
      {#if backTo}
        <button type="button" class="back" onclick={() => back(backTo)}>
          <Icon name="chevron-left" size={22} stroke={2.4} />
          <span>{backLabel || t('common.back')}</span>
        </button>
      {/if}
      <span class="bar-title" class:visible={scrolled}>{title}</span>
      <span class="bar-actions">{#if actions}{@render actions()}{/if}</span>
    </div>
  </div>

  <header class="head">
    <h1 class="large-title">{title}</h1>
    {#if subtitle}<p class="subhead">{subtitle}</p>{/if}
  </header>

  <div class="content">{@render children?.()}</div>
</div>

<style>
  .page {
    max-width: 960px;
    margin: 0 auto;
    padding: 0 var(--page-x) calc(var(--tabbar-h) + var(--safe-bottom) + 32px);
  }
  .page.narrow {
    max-width: 680px;
  }
  /* große Fenster (Mac, Desktop): Druckseite, Bibliothek usw. nutzen die Breite */
  .page.wide {
    max-width: 1680px;
  }
  /* Ultrawide: fast die ganze Breite, die Seiten verteilen ihren Inhalt dann auf mehr Spalten */
  @media (min-width: 2000px) {
    .page.wide {
      max-width: 3400px;
    }
  }
  .bar {
    position: sticky;
    top: 0;
    z-index: 10;
    margin: 0 calc(-1 * var(--page-x));
    padding: var(--safe-top) var(--page-x) 0;
    height: calc(48px + var(--safe-top));
    background: transparent;
    transition: background-color 0.2s;
  }
  .bar.show {
    background: var(--bar);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    backdrop-filter: saturate(180%) blur(20px);
  }
  .bar-inner {
    position: relative;
    display: flex;
    align-items: center;
    height: 48px;
  }
  .back {
    display: flex;
    align-items: center;
    gap: 2px;
    margin-left: -8px;
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 17px;
    padding: 8px 8px 8px 0;
    z-index: 1;
  }
  .bar-title {
    position: absolute;
    left: 50%;
    transform: translateX(-50%);
    font-weight: 600;
    opacity: 0;
    transition: opacity 0.2s;
    pointer-events: none;
    white-space: nowrap;
  }
  .bar-title.visible {
    opacity: 1;
  }
  .bar-actions {
    margin-left: auto;
    display: flex;
    gap: 8px;
  }
  .head {
    padding: 4px 0 24px;
  }
  .head .subhead {
    margin-top: 4px;
  }
  @media (min-width: 768px) {
    .page {
      padding-bottom: 48px;
      --page-x: 40px;
    }
    .head {
      padding-top: 16px;
    }
  }
</style>
