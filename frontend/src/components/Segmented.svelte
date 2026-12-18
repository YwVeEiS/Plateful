<script>
  // Segmented control (like UISegmentedControl): options = [{value, label}]
  let { options = [], value = $bindable(), onchange, label = '' } = $props();

  const index = $derived(
    Math.max(
      0,
      options.findIndex((o) => o.value === value),
    ),
  );

  function pick(v) {
    if (v === value) return;
    value = v;
    onchange?.(v);
  }
</script>

<div class="seg" role="radiogroup" aria-label={label} style:--n={options.length} style:--i={index}>
  <span class="thumb" aria-hidden="true"></span>
  {#each options as o (o.value)}
    <button
      type="button"
      role="radio"
      aria-checked={o.value === value}
      class:active={o.value === value}
      onclick={() => pick(o.value)}
    >
      {o.label}
    </button>
  {/each}
</div>

<style>
  .seg {
    position: relative;
    display: grid;
    grid-template-columns: repeat(var(--n), minmax(0, 1fr));
    padding: 2px;
    border-radius: 10px;
    background: var(--fill);
    min-height: 36px;
  }
  .thumb {
    position: absolute;
    top: 2px;
    bottom: 2px;
    left: 2px;
    width: calc((100% - 4px) / var(--n));
    transform: translateX(calc(var(--i) * 100%));
    border-radius: 8px;
    background: var(--surface-raised);
    box-shadow:
      0 3px 8px rgba(0, 0, 0, 0.12),
      0 1px 1px rgba(0, 0, 0, 0.06);
    transition: transform var(--dur) var(--ease);
  }
  button {
    position: relative;
    border: 0;
    background: none;
    font-size: 14px;
    font-weight: 500;
    padding: 6px 8px;
    color: var(--text);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  button.active {
    font-weight: 600;
  }
</style>
