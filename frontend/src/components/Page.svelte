<script>
  // Page frame: large title (iOS style), optional back button and action on the right.
  // When scrolling, a narrow bar with the title appears at the top.
  // fit: on wide, tall enough screens the page fills the window and does not scroll (so the title stays
  // where it is), the page's own columns scroll inside themselves. Narrow screens scroll as usual.
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';
  import { back } from '../lib/router.svelte.js';
  import { t } from '../lib/i18n.svelte.js';

  let {
    title = '',
    backTo = '',
    backLabel = '',
    subtitle = '',
    narrow = false,
    wide = false,
    fit = false,
    actions,
    children,
  } = $props();

  let scrolled = $state(false);
  function onScroll() {
    scrolled = window.scrollY > 40;
  }
</script>

<svelte:window onscroll={onScroll} />

<div class="page" class:narrow class:wide class:fit>
  <div class="bar" class:show={scrolled || !!backTo}>
    <div class="bar-inner">
      <span class="bar-side">
        {#if backTo}
          <button type="button" class="back" onclick={() => back(backTo)}>
            <Icon name="chevron-left" size={22} stroke={2.4} />
            <span>{backLabel || t('common.back')}</span>
          </button>
        {/if}
      </span>
      <span class="bar-title" class:visible={scrolled}><Name name={title} lines={1} expand={false} /></span>
      <span class="bar-actions">
        {#if actions}{@render actions()}{/if}
      </span>
    </div>
  </div>

  <header class="head">
    <h1 class="large-title"><Name name={title} /></h1>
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
  /* large windows (Mac, desktop): print page, library etc. use the width */
  .page.wide {
    max-width: 1680px;
  }
  /* ultrawide: almost the whole width, the pages then spread their content over more columns */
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
    gap: 8px;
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
    white-space: nowrap;
  }
  /* both sides grow alike, so a short title sits in the middle; a long one only gets the space between
     them and is cut with … instead of running under the back button */
  .bar-side,
  .bar-actions {
    flex: 1 1 0;
    min-width: max-content;
    display: flex;
  }
  .bar-title {
    flex: 0 1 auto;
    min-width: 0;
    text-align: center;
    font-weight: 600;
    opacity: 0;
    transition: opacity 0.2s;
    pointer-events: none;
    overflow: hidden;
  }
  .bar-title.visible {
    opacity: 1;
  }
  .bar-actions {
    justify-content: flex-end;
    gap: 8px;
  }
  .head {
    padding: 4px 0 24px;
    overflow-wrap: anywhere;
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
  /* same breakpoint as the two-column print page: the page is exactly as tall as the window */
  @media (min-width: 900px) and (min-height: 520px) {
    .page.fit {
      display: flex;
      flex-direction: column;
      height: 100dvh;
      padding-bottom: 16px;
    }
    .page.fit .bar,
    .page.fit .head {
      flex: none;
    }
    .page.fit .content {
      flex: 1 1 0;
      min-height: 0;
      display: flex;
      flex-direction: column;
    }
  }
</style>
