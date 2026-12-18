<script>
  // Picks a printer model: every printer the slicer knows (one entry per nozzle size) and the imported
  // printer profiles. Shown inline (search field and list); onpick(id, entry) when one is chosen.
  import Field from './Field.svelte';
  import List from './List.svelte';
  import Row from './Row.svelte';
  import { get } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { loadMachines } from '../lib/printers.svelte.js';

  let { value = null, protocol = null, onpick } = $props();

  let all = $state(null);
  let error = $state('');
  let q = $state('');

  $effect(() => {
    loadMachines()
      .then((m) => (all = m))
      .catch((e) => (error = errorText(e)));
  });

  const LIMIT = 60;
  const VENDORS = { BBL: 'Bambu Lab' }; // profile folder names that aren't brand names
  const words = $derived(q.toLowerCase().split(/\s+/).filter(Boolean));
  const hits = $derived.by(() => {
    if (!all) return [];
    const list = all.filter((m) => !protocol || m.protocol === protocol);
    if (!words.length) return list.filter((m) => m.own || m.id === value || !m.id.startsWith('orca:'));
    return list.filter((m) => {
      const text = `${m.vendor} ${m.label} ${m.nozzle}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
  });
  // QIDI Max4: Snapmaker Orca has no profile for it yet, point to the profile import
  const max4Missing = $derived(
    !!all &&
      words.some((w) => w.includes('qidi') || w.includes('max4')) &&
      !all.some((m) => /qidi.*max\s*4/i.test(`${m.vendor} ${m.label}`)),
  );
  const groups = $derived.by(() => {
    const out = [];
    for (const m of hits.slice(0, LIMIT)) {
      const key = m.own ? t('add.own_profiles') : (VENDORS[m.vendor] ?? m.vendor);
      let g = out.find((x) => x.key === key);
      if (!g) out.push((g = { key, items: [] }));
      g.items.push(m);
    }
    return out;
  });
</script>

<Field label={t('add.model_search')} bind:value={q} placeholder={t('add.model_search_ph')} autofocus />
{#if error}
  <p class="err">{error}</p>
{:else if !all}
  <p class="muted"><span class="spin"></span></p>
{:else}
  {#if !words.length}<p class="muted">{t('add.model_search_hint')}</p>{/if}
  {#each groups as g (g.key)}
    <List header={g.key}>
      {#each g.items as m (m.id)}
        <Row
          title={m.own ? m.label : m.model}
          subtitle={m.nozzle ? t('add.nozzle', { n: m.nozzle }) : ''}
          onclick={() => onpick?.(m.id, m)}
        >
          {#snippet trailing()}
            {#if m.id === value}<span class="tick">✓</span>{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
  {/each}
  {#if words.length && !hits.length}<p class="muted">{t('add.model_none')}</p>{/if}
  {#if max4Missing}<p class="muted">{t('qidi.max4_note')}</p>{/if}
  {#if hits.length > LIMIT}<p class="muted">{t('add.model_more', { n: hits.length - LIMIT })}</p>{/if}
{/if}

<style>
  .muted,
  .err {
    font-size: 13px;
    color: var(--text-2);
    margin: -4px 4px 16px;
  }
  .err {
    color: var(--danger);
  }
  .tick {
    color: var(--accent);
    font-weight: 700;
  }
  .spin {
    display: inline-block;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    border: 2px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
