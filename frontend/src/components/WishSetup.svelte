<script>
  // Family mode: "Wish" instead of the print page (#/print/<id> for wish accounts). 3D preview, colours from what
  // is loaded right now (only colour dots and material, no printer names) or "any colour", copies, note.
  import Page from './Page.svelte';
  import ModelView from './ModelView.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import EmptyState from './EmptyState.svelte';
  import Segmented from './Segmented.svelte';
  import { get, post } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { go } from '../lib/router.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { sameColor } from '../lib/wishes.svelte.js';

  let { fileId } = $props();

  let file = $state(null);
  let loadError = $state(null);
  let colors = $state([]); // loaded right now
  let mode = $state('any'); // any | pick
  let picked = $state([]);
  let copies = $state(1);
  let note = $state('');
  let sending = $state(false);

  $effect(() => {
    get(`/files/${fileId}`)
      .then((f) => (file = f))
      .catch((e) => (loadError = e));
  });
  get('/catalog/colors')
    .then((r) => (colors = r.colors))
    .catch(() => (colors = []));

  const name = $derived(file?.name?.replace(/\.(stl|3mf|obj)$/i, '') ?? '');
  // as many colours as the model has (3MF with colours), at least one
  const maxColors = $derived(Math.max(1, file?.analysis?.filaments?.length ?? 1));
  const modeOpts = $derived([
    { value: 'any', label: t('wishes.color_any') },
    { value: 'pick', label: t('wishes.color_pick') },
  ]);

  function toggle(c) {
    const i = picked.findIndex((p) => sameColor(p, c));
    if (i >= 0) picked = picked.filter((_, j) => j !== i);
    else if (picked.length < maxColors) picked = [...picked, c];
    else picked = [...picked.slice(1), c];
  }

  async function send() {
    if (!file || sending) return;
    sending = true;
    try {
      await post('/wishes', {
        file_id: fileId,
        colors: mode === 'pick' ? picked : [],
        copies,
        note: note.trim(),
      });
      toast(t('wishes.sent'));
      go('/wishes');
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
    } finally {
      sending = false;
    }
  }
</script>

<Page title={name || t('wishes.wish_title')} backTo="/print" backLabel={t('nav.find')} wide>
  {#if loadError}
    <EmptyState icon="cube" title={errorText(loadError)} />
  {:else if !file}
    <p class="loading subhead">{t('common.loading')}</p>
  {:else}
    <div class="layout">
      <div class="view">
        <ModelView
          url={`/api/files/${fileId}/model`}
          sceneUrl={`/api/files/${fileId}/scene?plate=${file.analysis?.plates?.[0]?.index ?? 1}`}
          ext={file.ext}
          colors={mode === 'pick' ? picked.map((c) => c.color) : []}
          placeholder={`/api/files/${fileId}/thumb.png`}
        />
      </div>
      <div class="form">
        <section>
          <h2 class="h">{t('wishes.colors')}</h2>
          <Segmented options={modeOpts} bind:value={mode} label={t('wishes.colors')} />
          {#if mode === 'pick'}
            {#if colors.length}
              <p class="footnote hint">
                {maxColors > 1 ? t('wishes.color_hint_n', { n: maxColors }) : t('wishes.color_hint')}
              </p>
              <div class="dots" role="group" aria-label={t('wishes.colors')}>
                {#each colors as c (c.color + c.material)}
                  {@const on = picked.some((p) => sameColor(p, c))}
                  <button
                    type="button"
                    class="dot"
                    class:on
                    aria-pressed={on}
                    onclick={() => toggle(c)}
                    title={c.material}
                  >
                    <i style:background={c.color}></i>
                    <span>{c.material || '–'}</span>
                  </button>
                {/each}
              </div>
            {:else}
              <p class="footnote hint">{t('wishes.no_colors')}</p>
            {/if}
          {/if}
        </section>

        <section>
          <h2 class="h">{t('wishes.copies')}</h2>
          <div class="stepper">
            <button
              type="button"
              onclick={() => (copies = Math.max(1, copies - 1))}
              disabled={copies <= 1}
              aria-label={t('wishes.less')}
            >
              −
            </button>
            <span class="n" aria-live="polite">{copies}</span>
            <button
              type="button"
              onclick={() => (copies = Math.min(20, copies + 1))}
              disabled={copies >= 20}
              aria-label={t('wishes.more')}
            >
              +
            </button>
          </div>
        </section>

        <section>
          <label class="h" for="wish-note">{t('wishes.note')}</label>
          <textarea id="wish-note" rows="3" maxlength="500" placeholder={t('wishes.note_hint')} bind:value={note}
          ></textarea>
        </section>

        <Button
          size="lg"
          full
          busy={sending}
          disabled={mode === 'pick' && colors.length > 0 && !picked.length}
          onclick={send}
        >
          <Icon name="sparkles" size={20} stroke={2} />{t('wishes.send')}
        </Button>
        <p class="footnote hint">{t('wishes.send_hint')}</p>
      </div>
    </div>
  {/if}
</Page>

<style>
  .loading {
    display: grid;
    place-items: center;
    min-height: 40vh;
  }
  .layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 20px;
  }
  @media (min-width: 900px) {
    .layout {
      grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
      align-items: start;
    }
  }
  .view {
    min-width: 0;
    height: min(56vh, 520px);
    border-radius: var(--r);
    overflow: hidden;
    background: var(--surface);
  }
  .form {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 22px;
  }
  .form :global(.btn) {
    gap: 8px;
  }
  .h {
    display: block;
    font-size: 15px;
    font-weight: 600;
    margin: 0 4px 8px;
  }
  .hint {
    margin: 8px 4px 0;
  }
  .dots {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 10px;
  }
  .dot {
    display: flex;
    align-items: center;
    gap: 8px;
    max-width: 100%;
    padding: 6px 12px 6px 6px;
    border: 2px solid transparent;
    border-radius: 999px;
    background: var(--surface);
    color: var(--text);
    font-size: 14px;
  }
  .dot span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .dot.on {
    border-color: var(--accent);
  }
  .dot i {
    flex: none;
    width: 24px;
    height: 24px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 18%, transparent);
  }
  .stepper {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px;
    border-radius: 999px;
    background: var(--surface);
  }
  .stepper button {
    width: 40px;
    height: 40px;
    border: 0;
    border-radius: 50%;
    background: var(--fill);
    color: var(--text);
    font-size: 22px;
    line-height: 1;
  }
  .stepper button:disabled {
    opacity: 0.4;
  }
  .stepper .n {
    min-width: 40px;
    text-align: center;
    font-size: 18px;
    font-weight: 600;
  }
  textarea {
    width: 100%;
    box-sizing: border-box;
    padding: 12px 14px;
    border: 0;
    border-radius: var(--r);
    background: var(--surface);
    color: var(--text);
    font: inherit;
    resize: vertical;
  }
</style>
