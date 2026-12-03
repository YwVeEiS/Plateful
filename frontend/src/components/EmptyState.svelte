<script>
  // Empty screen with a large icon, title, sentence and an optional action.
  import Icon from './Icon.svelte';

  let { icon = 'cube', title = '', text = '', children } = $props();
</script>

<div class="empty">
  <div class="art"><Icon name={icon} size={44} stroke={1.5} /></div>
  <h2 class="title">{title}</h2>
  {#if text}<p class="text">{text}</p>{/if}
  {#if children}<div class="actions">{@render children()}</div>{/if}
</div>

<style>
  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    padding: 48px 24px;
    max-width: 420px;
    margin: 0 auto;
  }
  .art {
    display: grid;
    place-items: center;
    width: 88px;
    height: 88px;
    border-radius: 26px;
    background: var(--accent-soft);
    color: var(--accent);
    margin-bottom: 20px;
  }
  .title {
    font-size: 22px;
    margin-bottom: 8px;
  }
  .text {
    color: var(--text-2);
    font-size: 16px;
  }
  .actions {
    margin-top: 24px;
  }
</style>
