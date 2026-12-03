<script>
  // Colour dots to pick the accent colour. allowDefault: first dot = "like the installation".
  import Icon from './Icon.svelte';
  import { ACCENTS } from '../lib/session.svelte.js';
  import { t } from '../lib/i18n.svelte.js';

  let { value = $bindable(''), allowDefault = false, defaultAccent = 'blue', onchange } = $props();

  // fixed colour values for the dots (independent of the currently active accent colour)
  const SWATCH = {
    blue: '#007aff',
    indigo: '#5856d6',
    purple: '#af52de',
    pink: '#ff2d55',
    red: '#ff3b30',
    orange: '#ff9500',
    yellow: '#f5b800',
    green: '#34c759',
    teal: '#30b0c7',
    graphite: '#8e8e93',
  };

  function pick(v) {
    value = v;
    onchange?.(v);
  }
</script>

<div class="picker" role="radiogroup">
  {#if allowDefault}
    <button
      type="button"
      role="radio"
      aria-checked={value === ''}
      class="dot multi"
      style:--c={SWATCH[defaultAccent]}
      title={t('appearance.accent_default')}
      onclick={() => pick('')}
    >
      {#if value === ''}<Icon name="check" size={16} stroke={3} />{/if}
    </button>
  {/if}
  {#each ACCENTS as a (a)}
    <button
      type="button"
      role="radio"
      aria-checked={value === a}
      aria-label={t(`accents.${a}`)}
      title={t(`accents.${a}`)}
      class="dot"
      style:--c={SWATCH[a]}
      onclick={() => pick(a)}
    >
      {#if value === a}<Icon name="check" size={16} stroke={3} />{/if}
    </button>
  {/each}
</div>

<style>
  .picker {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    padding: 14px 16px;
  }
  .dot {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: 50%;
    border: 0;
    padding: 0;
    background: var(--c);
    color: #fff;
    transition: transform 0.15s var(--ease);
  }
  .dot:active {
    transform: scale(0.9);
  }
  .dot[aria-checked='true'] {
    box-shadow:
      0 0 0 2px var(--surface),
      0 0 0 4px var(--c);
  }
  .multi {
    background: conic-gradient(#ff3b30, #ff9500, #f5b800, #34c759, #30b0c7, #007aff, #af52de, #ff2d55, #ff3b30);
  }
</style>
