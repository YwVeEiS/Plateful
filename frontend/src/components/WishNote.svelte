<script>
  // On the print page when printing an approved wish (#/print/<id>?wish=<wish>): who wished, colours, copies, note.
  import Icon from './Icon.svelte';
  import { get } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';

  let { id } = $props();
  let wish = $state(null);

  $effect(() => {
    get(`/wishes/${id}`)
      .then((w) => (wish = w))
      .catch(() => (wish = null));
  });
</script>

{#if wish}
  <div class="wish" role="note">
    <Icon name="sparkles" size={20} stroke={2} />
    <div class="text">
      <strong>{t('wishes.banner', { name: wish.from })}</strong>
      <span class="sub">
        {#if wish.copies > 1}{t('wishes.copies_n', { n: wish.copies })} ·
        {/if}
        {#if wish.colors.length}
          {#each wish.colors as c, i (i)}<i style:background={c.color} title={c.material}></i>{/each}
        {:else}
          {t('wishes.color_any')}
        {/if}
      </span>
      {#if wish.note}<span class="note">„{wish.note}“</span>{/if}
    </div>
  </div>
{/if}

<style>
  .wish {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    margin-bottom: 14px;
    padding: 12px 14px;
    border-radius: var(--r);
    background: var(--accent-soft);
    color: var(--accent);
    min-width: 0;
  }
  .text strong {
    overflow-wrap: anywhere;
  }
  .text {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
    color: var(--text);
  }
  .sub {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px;
    font-size: 14px;
    color: var(--text-2);
  }
  .sub i {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 18%, transparent);
  }
  .note {
    font-size: 14px;
    overflow-wrap: anywhere;
  }
</style>
