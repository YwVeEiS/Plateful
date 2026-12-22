<script>
  // Tools for painting (below the model view). Commands go through viewer.paintAct(…) to lib/painter.js.
  // tools: the printer's tools/AMS slots; colorOf(toolIndex) → filament number for painting (creates it if needed).
  import { t } from '../lib/i18n.svelte.js';
  import { onColor } from '../lib/printers.svelte.js';
  import Icon from './Icon.svelte';

  let { viewer, tools = [], baseTool = null, colorOf, canUndo = false } = $props();

  let layer = $state('color'); // color | supports | seam
  let tool = $state('brush'); // brush | fill | erase
  let size = $state(3);
  let pick = $state(null); // chosen tool/slot for the colour
  let mark = $state(1); // 1 enforce, 2 block

  function act(name, ...args) {
    return viewer?.paintAct(name, ...args);
  }

  // initial colour: the first tool that isn't the base colour
  $effect(() => {
    if (pick == null && tools.length) {
      const other = tools.find((x) => x.index !== baseTool);
      choose((other ?? tools[0]).index);
    }
  });

  function choose(idx) {
    pick = idx;
    if (layer === 'color') {
      const n = colorOf?.(idx);
      if (n) act('setState', n);
    }
  }

  function setLayer(l) {
    layer = l;
    act('setLayer', l);
    if (l === 'color') choose(pick);
    else act('setState', mark);
  }

  function setMark(m) {
    mark = m;
    act('setState', m);
  }

  function setTool(x) {
    tool = x;
    act('setTool', x);
  }

  $effect(() => {
    act('setRadius', size);
  });
</script>

<div class="panel">
  <div class="tabs three">
    <button type="button" class:on={layer === 'color'} onclick={() => setLayer('color')}>{t('paint.color')}</button>
    <button type="button" class:on={layer === 'supports'} onclick={() => setLayer('supports')}>
      {t('paint.supports')}
    </button>
    <button type="button" class:on={layer === 'seam'} onclick={() => setLayer('seam')}>{t('paint.seam')}</button>
  </div>

  {#if layer === 'color'}
    <div class="swatches" role="radiogroup" aria-label={t('paint.color')}>
      {#each tools as tl (tl.index)}
        <button
          type="button"
          class="sw"
          class:on={pick === tl.index}
          role="radio"
          aria-checked={pick === tl.index}
          title={`${tl.type || '?'}${tl.sub_type ? ` ${tl.sub_type}` : ''}`}
          style:background={tl.color || 'var(--fill)'}
          style:color={onColor(tl.color)}
          onclick={() => choose(tl.index)}
        >
          {tl.label === 'ext' ? 'E' : tl.label}
        </button>
      {/each}
    </div>
  {:else}
    <div class="tabs two">
      <button type="button" class:on={mark === 1} onclick={() => setMark(1)}>
        <i class="dot" style:background={layer === 'seam' ? '#0a84ff' : '#30d158'}></i>{t('paint.enforce')}
      </button>
      <button type="button" class:on={mark === 2} onclick={() => setMark(2)}>
        <i class="dot" style:background={layer === 'seam' ? '#ff9f0a' : '#ff453a'}></i>{t('paint.block')}
      </button>
    </div>
  {/if}

  <div class="tabs three">
    <button type="button" class:on={tool === 'brush'} onclick={() => setTool('brush')}>{t('paint.brush')}</button>
    <button type="button" class:on={tool === 'fill'} onclick={() => setTool('fill')}>{t('paint.fill')}</button>
    <button type="button" class:on={tool === 'erase'} onclick={() => setTool('erase')}>{t('paint.erase')}</button>
  </div>

  {#if tool !== 'fill'}
    <label class="size">
      <span>{t('paint.size')}</span>
      <input type="range" min="0.5" max="20" step="0.5" bind:value={size} />
      <span class="val">{String(size).replace('.', ',')} mm</span>
    </label>
  {/if}

  <p class="hint">
    {tool === 'fill' ? t('paint.fill_hint') : t('paint.hint')}{layer === 'supports'
      ? ` ${t('paint.supports_hint')}`
      : ''}
  </p>

  <div class="foot">
    <button type="button" class="link" onclick={() => act('undo')} disabled={!canUndo}>
      <Icon name="undo" size={16} stroke={2} />{t('paint.undo')}
    </button>
    <button type="button" class="link" onclick={() => act('clear', layer)}>{t('paint.clear')}</button>
  </div>
</div>

<style>
  .panel {
    margin-top: 10px;
    padding: 12px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .tabs {
    display: grid;
    gap: 4px;
    padding: 3px;
    border-radius: 10px;
    background: var(--fill);
  }
  .tabs.three {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .tabs.two {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .tabs button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    border: 0;
    border-radius: 8px;
    padding: 6px 4px;
    background: none;
    font-size: 14px;
    color: var(--text-2);
  }
  .tabs button.on {
    background: var(--surface);
    color: var(--text);
    box-shadow: var(--shadow-sm);
  }
  .dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
  }
  .swatches {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .sw {
    width: 40px;
    height: 40px;
    border-radius: 50%;
    border: 0;
    font-size: 13px;
    font-weight: 600;
    box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.15);
  }
  .sw.on {
    box-shadow:
      0 0 0 2px var(--surface),
      0 0 0 4px var(--accent);
  }
  .size {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 10px;
    font-size: 14px;
    color: var(--text-2);
  }
  .size input {
    width: 100%;
    accent-color: var(--accent);
  }
  .val {
    min-width: 52px;
    text-align: right;
    font-variant-numeric: tabular-nums;
    color: var(--text);
  }
  .hint {
    margin: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .foot {
    display: flex;
    justify-content: space-between;
  }
  .link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    border: 0;
    background: none;
    color: var(--accent);
    font-size: 14px;
    padding: 4px;
  }
  .link:disabled {
    opacity: 0.4;
  }
</style>
