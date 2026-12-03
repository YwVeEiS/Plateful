<script>
  // Buttons: primary (accent, filled), secondary (tinted), plain (text only), danger.
  // size: lg (main action, full width at the bottom), md, sm.
  let {
    kind = 'primary',
    size = 'md',
    full = false,
    busy = false,
    disabled = false,
    type = 'button',
    href,
    onclick,
    children,
    ...rest
  } = $props();
</script>

{#if href}
  <a class="btn {kind} {size}" class:full {href} {...rest}>{@render children?.()}</a>
{:else}
  <button class="btn {kind} {size}" class:full class:busy {type} disabled={disabled || busy} {onclick} {...rest}>
    {#if busy}<span class="spinner" aria-hidden="true"></span>{/if}
    <span class="label">{@render children?.()}</span>
  </button>
{/if}

<style>
  .btn {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    border: 0;
    border-radius: var(--r);
    font-weight: 600;
    white-space: nowrap;
    transition:
      transform 0.12s var(--ease),
      background-color 0.2s,
      opacity 0.2s;
    -webkit-user-select: none;
    user-select: none;
    text-decoration: none;
  }
  .btn:active:not(:disabled) {
    transform: scale(0.97);
  }
  .btn:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .busy:disabled {
    opacity: 1;
  }
  .label {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .busy .label {
    opacity: 0.5;
  }
  .full {
    width: 100%;
  }

  .lg {
    min-height: 52px;
    padding: 0 24px;
    font-size: 17px;
    border-radius: var(--r);
  }
  .md {
    min-height: 44px;
    padding: 0 18px;
    font-size: 16px;
  }
  .sm {
    min-height: 32px;
    padding: 0 14px;
    font-size: 14px;
    border-radius: 999px;
  }

  .primary {
    background: var(--accent);
    color: var(--on-accent);
  }
  .primary:hover:not(:disabled) {
    background: var(--accent-press);
  }
  .secondary {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .secondary:hover:not(:disabled) {
    background: color-mix(in srgb, var(--accent) 22%, transparent);
  }
  .plain {
    background: transparent;
    color: var(--accent);
    padding-inline: 8px;
  }
  .plain:hover:not(:disabled) {
    opacity: 0.7;
  }
  .danger {
    background: color-mix(in srgb, var(--danger) 12%, transparent);
    color: var(--danger);
  }
  .gray {
    background: var(--fill);
    color: var(--text);
  }

  .spinner {
    position: absolute;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid currentColor;
    border-right-color: transparent;
    animation: spin 0.7s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
