<script>
  // Eingabefeld mit Beschriftung darüber und Hinweis darunter. Passwortfelder mit „Anzeigen“.
  import { t } from '../lib/i18n.svelte.js';

  let {
    label = '',
    hint = '',
    value = $bindable(''),
    type = 'text',
    autocomplete = 'off',
    placeholder = '',
    required = false,
    autofocus = false,
    error = '',
    id = `f${Math.random().toString(36).slice(2, 8)}`,
    ...rest
  } = $props();

  let reveal = $state(false);
  const inputType = $derived(type === 'password' && reveal ? 'text' : type);

  function focusOnMount(node) {
    if (autofocus && matchMedia('(hover: hover)').matches) node.focus();
  }
</script>

<div class="field" class:has-error={!!error}>
  {#if label}<label for={id}>{label}</label>{/if}
  <div class="box">
    <input
      {id}
      type={inputType}
      bind:value
      {autocomplete}
      {placeholder}
      {required}
      autocapitalize="off"
      spellcheck="false"
      use:focusOnMount
      {...rest}
    />
    {#if type === 'password'}
      <button type="button" class="reveal" onclick={() => (reveal = !reveal)}>
        {reveal ? t('common.hide') : t('common.show')}
      </button>
    {/if}
  </div>
  {#if error}
    <p class="error">{error}</p>
  {:else if hint}
    <p class="hint">{hint}</p>
  {/if}
</div>

<style>
  .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-bottom: 16px;
  }
  label {
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
    padding-left: 4px;
  }
  .box {
    display: flex;
    align-items: center;
    background: var(--surface);
    border-radius: var(--r);
    box-shadow: inset 0 0 0 1px var(--separator);
    transition: box-shadow 0.15s;
  }
  .box:focus-within {
    box-shadow: inset 0 0 0 2px var(--accent);
  }
  .has-error .box {
    box-shadow: inset 0 0 0 2px var(--danger);
  }
  input {
    flex: 1;
    min-width: 0;
    height: 50px;
    padding: 0 16px;
    border: 0;
    background: none;
    outline: none;
    font-size: 17px;
  }
  input::placeholder {
    color: var(--text-3);
  }
  .reveal {
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 14px;
    font-weight: 500;
    padding: 0 14px;
    height: 50px;
  }
  .hint,
  .error {
    font-size: 13px;
    padding-left: 4px;
    color: var(--text-2);
  }
  .error {
    color: var(--danger);
  }
</style>
