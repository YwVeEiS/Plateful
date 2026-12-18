<script>
  // Material guide (B4): signpost by need, then one card per material with use, strengths, weaknesses and the
  // guide values from lib/materials.js (temperatures, plate, enclosure, drying, AMS). ?m=PETG opens at that card.
  import { onMount, tick } from 'svelte';
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { GUIDE, NEEDS, facts, guideKey } from '../../lib/materialguide.js';

  let { focus = '' } = $props();

  const cards = GUIDE.map(facts);
  let lit = $state(null);

  const range = ([low, high]) => t('materials.temp_range', { low, high });
  const plateNames = (ps) => ps.map((p) => t(`print.plates.${p}`)).join(', ');
  const anchor = (key) => `mat-${key.replace(/[^A-Za-z0-9]/g, '')}`;

  async function show(key, smooth = true) {
    await tick();
    document.getElementById(anchor(key))?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
    lit = key;
    setTimeout(() => lit === key && (lit = null), 1600);
  }

  onMount(() => {
    const key = guideKey(focus);
    if (key) show(key, false);
  });
</script>

<Page title={t('materials.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <p class="intro">{t('materials.intro')}</p>

  <List header={t('materials.signpost')}>
    {#each NEEDS as n (n.id)}
      <Row onclick={() => show(n.pick[0])} chevron>
        <span class="need"><span>{t(`materials.need_${n.id}`)}</span><strong>{n.pick.join(' · ')}</strong></span>
      </Row>
    {/each}
  </List>

  <List header={t('materials.jump')}>
    <div class="chips">
      {#each GUIDE as k (k)}
        <button type="button" class="chip" onclick={() => show(k)}>{k}</button>
      {/each}
    </div>
  </List>

  {#each cards as f (f.key)}
    <div class="mat" class:lit={lit === f.key} id={anchor(f.key)}>
      <List header={f.key}>
        <div class="text">
          <p><b>{t('materials.use')}:</b> {t(`materials.m.${f.key}.use`)}</p>
          <p><b>{t('materials.pros')}:</b> {t(`materials.m.${f.key}.pros`)}</p>
          <p><b>{t('materials.cons')}:</b> {t(`materials.m.${f.key}.cons`)}</p>
        </div>
        <Row>
          <span class="mtext"><span>{t('materials.nozzle')}</span></span>
          {#snippet trailing()}<span class="val">{range(f.nozzle)}</span>{/snippet}
        </Row>
        <Row>
          <span class="mtext"><span>{t('materials.bed')}</span></span>
          {#snippet trailing()}<span class="val">{range(f.bed)}</span>{/snippet}
        </Row>
        <Row>
          <span class="mtext">
            <span>{t('materials.plates')}</span>
            <small>{plateNames(f.plates.good)}</small>
            {#if f.plates.glue.length}<small>
                {t('materials.plates_glue', { plates: plateNames(f.plates.glue) })}
              </small>{/if}
            {#if f.plates.avoid.length}<small class="avoid">
                {t('materials.plates_avoid', { plates: plateNames(f.plates.avoid) })}
              </small>{/if}
          </span>
        </Row>
        <Row>
          <span class="mtext"><span>{t('materials.enclosure')}</span></span>
          {#snippet trailing()}<span class="val">{t(`materials.enclosure_${f.enclosure}`)}</span>{/snippet}
        </Row>
        <Row>
          <span class="mtext">
            <span>{t('materials.dry')}</span>
            <small>{t(`materials.dry_${f.dryNeed}`)}</small>
          </span>
          {#snippet trailing()}<span class="val">
              {t('materials.dry_value', { temp: f.dry[0], hours: f.dry[1] })}
            </span>{/snippet}
        </Row>
        <Row>
          <span class="mtext"><span>{t('materials.ams')}</span></span>
          {#snippet trailing()}<span class="val">{t(f.ams ? 'materials.ams_yes' : 'materials.ams_no')}</span>{/snippet}
        </Row>
      </List>
    </div>
  {/each}

  <p class="note">{t('materials.note')}</p>
</Page>

<style>
  .intro,
  .note {
    margin: 0 16px 24px;
    color: var(--text-2);
    font-size: 15px;
  }
  .note {
    font-size: 13px;
  }
  .need {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 2px 12px;
    font-size: 17px;
  }
  .need strong {
    font-weight: 600;
    color: var(--accent);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 12px 16px;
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
  .mat {
    scroll-margin-top: 64px;
    border-radius: var(--r);
    transition: box-shadow 0.4s;
  }
  .mat.lit :global(.card) {
    box-shadow: 0 0 0 2px var(--accent);
  }
  .text {
    padding: 12px 16px;
    font-size: 15px;
    border-bottom: 0.5px solid var(--separator);
  }
  .text p {
    margin: 0 0 6px;
  }
  .text p:last-child {
    margin: 0;
  }
  .mtext {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .mtext small {
    font-size: 13px;
    color: var(--text-2);
  }
  .mtext small.avoid {
    color: var(--danger);
  }
  .mtext > span {
    font-size: 17px;
  }
  .val {
    color: var(--text-2);
    font-size: 17px;
    text-align: right;
  }
</style>
