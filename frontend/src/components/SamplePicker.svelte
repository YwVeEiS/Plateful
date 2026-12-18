<script>
  // Test models that come with the slicer (3DBenchy, calibration cubes …): pick one, it is stored like an upload
  // and the normal print flow follows.
  import Sheet from './Sheet.svelte';
  import Icon from './Icon.svelte';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { post } from '../lib/api.js';
  import { go } from '../lib/router.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { sampleGroups, watchKey } from '../lib/learnmodels.js';
  import { session } from '../lib/session.svelte.js';
  import { isExpert } from '../lib/hints.js';

  let { open = $bindable(false), models = [] } = $props();

  let busy = $state(null); // id being taken
  let noThumb = $state({});
  // B9: models marked "learn" come first, in the group "For learning", with what to watch for
  // experienced mode (lib/hints.js): one list without the learning group and its notes
  const groups = $derived(isExpert(session.user?.settings) ? { learn: [], other: models } : sampleGroups(models));

  async function take(m) {
    if (busy) return;
    busy = m.id;
    try {
      const f = await post(`/samples/${encodeURIComponent(m.id)}`);
      open = false;
      go(`/print/${f.id}`);
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
    } finally {
      busy = null;
    }
  }
</script>

{#snippet grid(list, learn)}
  {#if list.length}
    <ul class="grid">
      {#each list as m (m.id)}
        <li>
          <button type="button" class="card" onclick={() => take(m)} disabled={!!busy} aria-busy={busy === m.id}>
            <span class="thumb">
              {#if noThumb[m.id]}
                <Icon name="cube" size={36} stroke={1.4} />
              {:else}
                <img
                  src={`/api/samples/${encodeURIComponent(m.id)}/thumb.png`}
                  alt=""
                  loading="lazy"
                  onerror={() => (noThumb[m.id] = true)}
                />
              {/if}
              {#if busy === m.id}<span class="spinner" aria-hidden="true"></span>{/if}
            </span>
            <span class="text">
              <span class="name">{m.title}</span>
              <span class="desc">{t(`samples.desc.${m.id}`)}</span>
              {#if learn}<span class="watch"><b>{t('learnmodels.watch_label')}</b> {t(watchKey(m.id))}</span>{/if}
              <span class="src">{m.source} · {m.license || t('samples.unknown_license')}</span>
            </span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}
{/snippet}

<Sheet bind:open title={t('samples.title')}>
  <p class="hint caption">{t('samples.hint')}</p>
  {#if groups.learn.length}
    <h3 class="group">{t('learnmodels.group')}</h3>
    <p class="hint caption">{t('learnmodels.group_text')}</p>
    {@render grid(groups.learn, true)}
    {#if groups.other.length}<h3 class="group">{t('learnmodels.more')}</h3>{/if}
  {/if}
  {@render grid(groups.other, false)}
</Sheet>

<style>
  .hint {
    color: var(--text-2);
    margin: 0 0 14px;
  }
  .group {
    font-size: 15px;
    font-weight: 600;
    margin: 18px 0 6px;
  }
  .group:first-of-type {
    margin-top: 0;
  }
  .grid + .group {
    margin-top: 20px;
  }
  .watch {
    font-size: 13px;
    color: var(--text-2);
  }
  .watch b {
    font-weight: 600;
    color: var(--text);
  }
  .grid {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
  }
  .card {
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    padding: 0;
    border: 0;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    color: inherit;
    text-align: left;
    overflow: hidden;
    cursor: pointer;
    transition: transform 0.15s var(--ease);
  }
  .card:active:not(:disabled) {
    transform: scale(0.98);
  }
  .card:disabled {
    cursor: default;
  }
  .card:disabled:not([aria-busy='true']) {
    opacity: 0.6;
  }
  .thumb {
    position: relative;
    display: grid;
    place-items: center;
    aspect-ratio: 4 / 3;
    background: var(--fill);
    color: var(--text-3);
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: contain;
    padding: 8px;
  }
  .spinner {
    position: absolute;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 3px solid color-mix(in srgb, var(--accent) 25%, transparent);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .text {
    display: flex;
    flex-direction: column;
    gap: 3px;
    padding: 10px 12px 12px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .name {
    font-weight: 600;
  }
  .desc {
    font-size: 13px;
    color: var(--text-2);
  }
  .src {
    font-size: 12px;
    color: var(--text-3);
    overflow-wrap: anywhere;
  }
</style>
