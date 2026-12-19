<script>
  // Print setup: plates of a 3MF project. Tap shows a plate, the tick adds it to the same run.
  import Icon from '../Icon.svelte';
  import List from '../List.svelte';
  import Name from '../Name.svelte';
  import { t } from '../../lib/i18n.svelte.js';

  let { draft: d } = $props();
</script>

<List header={t('print.plate')} footer={t('print.plates_hint')}>
  <div class="plates">
    {#each d.plates as p (p.index)}
      {@const on = p.index === d.plate || d.morePlates.includes(p.index)}
      <div class="platewrap">
        <button
          type="button"
          class="plate"
          class:sel={p.index === d.plate}
          class:also={on && p.index !== d.plate}
          onclick={() => d.showPlate(p.index)}
        >
          {#if p.thumbnail}<img src={`/api/files/${d.fileId}/plates/${p.index}.png`} alt="" />{/if}
          <span class="plname">
            <Name name={p.name || t('print.plate_n', { n: p.index })} lines={1} keep={3} />
          </span>
        </button>
        <button
          type="button"
          class="pcheck"
          class:on
          role="checkbox"
          aria-checked={on}
          aria-label={t('print.plate_include', { n: p.index })}
          onclick={() => d.togglePlate(p.index)}
        >
          {#if on}<Icon name="check" size={13} stroke={3} />{/if}
        </button>
      </div>
    {/each}
  </div>
</List>

<style>
  .plates {
    display: flex;
    gap: 10px;
    overflow-x: auto;
    padding: 12px;
  }
  .plate {
    flex: none;
    width: 96px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 6px;
    border-radius: var(--r);
    border: 2px solid transparent;
    background: var(--fill);
    color: inherit;
    font-size: 12px;
  }
  .plname {
    max-width: 100%;
    min-width: 0;
  }
  /* without a picture the name is at the top: keep it clear of the tick */
  .plate:not(:has(img)) .plname {
    align-self: stretch;
    padding-right: 22px;
  }
  .platewrap {
    position: relative;
    flex: none;
  }
  .pcheck {
    position: absolute;
    top: 4px;
    right: 4px;
    width: 22px;
    height: 22px;
    display: grid;
    place-items: center;
    padding: 0;
    border-radius: 50%;
    border: 1.5px solid var(--text-3, #8e8e93);
    background: var(--surface);
    color: #fff;
  }
  .pcheck.on {
    border-color: var(--accent);
    background: var(--accent);
  }
  .plate.also {
    border-color: var(--accent-soft);
  }
  .plate.sel {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .plate img {
    width: 80px;
    height: 80px;
    object-fit: contain;
  }
</style>
