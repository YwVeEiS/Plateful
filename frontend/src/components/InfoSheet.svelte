<script>
  // Explanation of one setting in plain language (texts in locales/<lang>/explain.js, key = Orca key):
  // what it does, when to change it, what more/less does, one example. `group` names the section,
  // because some labels repeat (e.g. "Infill" under walls and under speed). base = where the texts are
  // (purpose.help for the basic settings of PrintSetup).
  import Sheet from './Sheet.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { explainParts } from '../lib/explain.js';

  let { open = $bindable(false), key = null, title = '', group = '', base = 'explain.f' } = $props();

  const parts = $derived(key ? explainParts(key, t, base) : []);
</script>

<Sheet bind:open {title}>
  <div class="info" data-explain={key}>
    {#if group}<p class="group">{group}</p>{/if}
    {#each parts as p (p.part)}
      <section class:example={p.part === 'example'}>
        <h3>{t(`explain.${p.part}`)}</h3>
        <p>{p.text}</p>
      </section>
    {/each}
  </div>
</Sheet>

<style>
  .info {
    display: flex;
    flex-direction: column;
    gap: 14px;
    max-width: 60ch;
  }
  .group {
    margin: 0;
    color: var(--text-2);
    font-size: 13px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.02em;
  }
  section h3 {
    margin: 0 0 4px;
    font-size: 15px;
    font-weight: 600;
  }
  section p {
    margin: 0;
    font-size: 15px;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  .example {
    padding: 12px 14px;
    border-radius: 12px;
    background: var(--fill);
  }
</style>
