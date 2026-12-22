<script>
  // ⓘ after a basic setting (quality, strength, supports, brim, build plate): opens its explanation
  // (InfoSheet, texts in locales/<lang>/purpose.js under purpose.help.<key>). The sheet is only created on first tap.
  // Not shown in experienced mode (lib/hints.js).
  import Icon from './Icon.svelte';
  import InfoSheet from './InfoSheet.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { isExpert } from '../lib/hints.js';

  let { key, title } = $props();
  let open = $state(false);
  let used = $state(false);

  function show(e) {
    e.preventDefault();
    e.stopPropagation();
    used = true;
    open = true;
  }
</script>

{#if !isExpert(session.user?.settings)}<button
    class="help"
    type="button"
    onclick={show}
    aria-label={t('explain.open', { name: title })}
    data-help={key}
  >
    <Icon name="info" size={16} stroke={2} />
  </button>
  {#if used}<InfoSheet bind:open {key} {title} base="purpose.help" />{/if}{/if}

<style>
  .help {
    display: inline-flex;
    vertical-align: -3px;
    margin: -10px -6px -10px 0;
    padding: 10px 6px;
    border: 0;
    background: none;
    color: var(--text-2);
  }
  .help:hover {
    color: var(--accent);
  }
</style>
