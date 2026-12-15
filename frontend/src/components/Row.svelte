<script>
  // One row in a List: icon (coloured square), title, subtitle, value on the right, chevron.
  // Tappable with href/onclick. Content on the right via the snippet `trailing`.
  // Long titles (file and model names) take at most two lines (Name.svelte).
  import Icon from './Icon.svelte';
  import Name from './Name.svelte';

  let {
    icon = '',
    tint = 'var(--accent)',
    title = '',
    subtitle = '',
    value = '',
    href,
    onclick,
    chevron,
    danger = false,
    disabled = false,
    trailing,
    children,
  } = $props();

  const tappable = $derived(!!(href || onclick));
  const showChevron = $derived(chevron ?? !!href);
</script>

{#snippet content()}
  {#if icon}
    <span class="badge" style:background={tint}><Icon name={icon} size={18} stroke={2} /></span>
  {/if}
  <span class="main">
    {#if children}
      {@render children()}
    {:else}
      <span class="title" class:danger><Name name={title} /></span>
      {#if subtitle}<span class="subtitle">{subtitle}</span>{/if}
    {/if}
  </span>
  {#if value}<span class="value">{value}</span>{/if}
  {#if trailing}{@render trailing()}{/if}
  {#if showChevron}<Icon name="chevron-right" size={16} stroke={2.2} class="chev" />{/if}
{/snippet}

{#if href}
  <a class="row tappable" {href} class:disabled>{@render content()}</a>
{:else if onclick}
  <button type="button" class="row tappable" {onclick} {disabled}>{@render content()}</button>
{:else}
  <div class="row">{@render content()}</div>
{/if}

<style>
  .row {
    position: relative;
    display: flex;
    align-items: center;
    gap: 12px;
    width: 100%;
    min-height: 48px;
    padding: 10px 16px;
    background: none;
    border: 0;
    color: inherit;
    text-align: left;
    text-decoration: none;
  }
  /* separator starts at the text, like on iOS */
  .row:not(:last-child)::after {
    content: '';
    position: absolute;
    left: 16px;
    right: 0;
    bottom: 0;
    height: 0.5px;
    background: var(--separator);
  }
  .row:has(.badge):not(:last-child)::after {
    left: 58px;
  }
  .tappable {
    cursor: pointer;
    transition: background-color 0.15s;
  }
  .tappable:hover {
    background: color-mix(in srgb, var(--fill) 50%, transparent);
  }
  .tappable:active {
    background: var(--fill);
  }
  .disabled,
  .row:disabled {
    opacity: 0.45;
    pointer-events: none;
  }
  .badge {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 8px;
    color: #fff;
    flex: none;
  }
  .main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    /* inherited by everything a page puts into the row: long names wrap instead of widening it */
    overflow-wrap: anywhere;
  }
  .title {
    font-size: 17px;
    overflow-wrap: anywhere;
  }
  .title.danger {
    color: var(--danger);
  }
  .subtitle {
    font-size: 13px;
    color: var(--text-2);
    overflow: hidden;
    text-overflow: ellipsis;
    overflow-wrap: anywhere;
  }
  .value {
    color: var(--text-2);
    font-size: 16px;
    white-space: nowrap;
    min-width: 0;
    max-width: 50%;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row :global(.chev) {
    color: var(--text-3);
    margin-right: -4px;
  }
</style>
