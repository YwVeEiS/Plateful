<script>
  let { checked = $bindable(false), onchange, label = '', disabled = false } = $props();
</script>

<button
  type="button"
  role="switch"
  aria-checked={checked}
  aria-label={label}
  class="switch"
  class:on={checked}
  {disabled}
  onclick={() => {
    checked = !checked;
    onchange?.(checked);
  }}
>
  <span class="knob"></span>
</button>

<style>
  .switch {
    position: relative;
    width: 51px;
    height: 31px;
    flex: none;
    border: 0;
    border-radius: 999px;
    background: var(--fill-2);
    transition: background-color 0.25s;
    padding: 0;
  }
  .switch.on {
    background: var(--success);
  }
  .knob {
    position: absolute;
    top: 2px;
    left: 2px;
    width: 27px;
    height: 27px;
    border-radius: 50%;
    background: #fff;
    box-shadow:
      0 3px 8px rgba(0, 0, 0, 0.15),
      0 1px 1px rgba(0, 0, 0, 0.16);
    transition: transform var(--dur) var(--ease);
  }
  .on .knob {
    transform: translateX(20px);
  }
  .switch:disabled {
    opacity: 0.5;
  }
</style>
