<script>
  // Purpose chips over the basic settings (B8): Decor · Functional part · Quick test · Outdoors. A chip only
  // sets the existing values (lib/purpose.js); it is lit while the values still match. One sentence says what
  // it set; "Outdoors" suggests ASA when the material isn't ASA. Not shown in experienced mode (lib/hints.js).
  import { t } from '../lib/i18n.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { isExpert } from '../lib/hints.js';
  import { PURPOSES, matches, applyPurpose, changes, suggestMaterial } from '../lib/purpose.js';

  let { basic = $bindable(), withQuality = true, types = [] } = $props();
  let chosen = $state(null);

  const ids = Object.keys(PURPOSES);
  const active = $derived(
    chosen && matches(chosen, basic, withQuality)
      ? chosen
      : (ids.find((id) => matches(id, basic, withQuality)) ?? null),
  );
  const sets = $derived(
    active
      ? changes(active, t, withQuality)
          .map((c) => t(`purpose.change.${c.key}`, c.params))
          .join(', ')
      : '',
  );
  const material = $derived(active ? suggestMaterial(active, types) : null);

  // the decor extras only while the values still match decor (changed by hand → gone)
  $effect(() => {
    if (basic.finish && !matches('decor', basic, withQuality)) delete basic.finish;
  });

  function pick(id) {
    chosen = id;
    applyPurpose(id, basic, withQuality);
  }
</script>

{#if !isExpert(session.user?.settings)}
  <div class="purpose">
    <span class="title" id="purpose-title">{t('purpose.title')}</span>
    <div class="chips" role="group" aria-labelledby="purpose-title">
      {#each ids as id (id)}
        <button
          type="button"
          class="chip"
          class:on={active === id}
          aria-pressed={active === id}
          data-purpose={id}
          onclick={() => pick(id)}
        >
          {t(`purpose.p.${id}`)}
        </button>
      {/each}
    </div>
    {#if active}
      <p class="note" aria-live="polite">{t('purpose.sets', { list: sets })}</p>
      {#if material}<p class="note tip" data-material={material}>{t('purpose.material', { m: material })}</p>{/if}
    {/if}
  </div>
{/if}

<style>
  .purpose {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .title {
    font-size: 13px;
    color: var(--text-2);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .chip {
    border: 0;
    border-radius: 999px;
    padding: 6px 12px;
    background: var(--fill);
    color: var(--text);
    font: inherit;
    font-size: 15px;
    cursor: pointer;
  }
  .chip.on {
    background: var(--accent);
    color: var(--on-accent, #fff);
    font-weight: 600;
  }
  .note {
    margin: 0;
    font-size: 13px;
    line-height: 1.35;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .tip {
    color: var(--text);
  }
</style>
