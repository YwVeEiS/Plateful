<script>
  // Family mode: print wishes. Wish accounts see their own (status, progress, the admin's message) and can take
  // back an open one; admins see everyone's and approve (→ print page with ?wish=) or decline with a message.
  import Page from '../components/Page.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Button from '../components/Button.svelte';
  import Icon from '../components/Icon.svelte';
  import Name from '../components/Name.svelte';
  import Sheet from '../components/Sheet.svelte';
  import { get, post } from '../lib/api.js';
  import { t, errorText, formatDate } from '../lib/i18n.svelte.js';
  import { go } from '../lib/router.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { session } from '../lib/session.svelte.js';
  import { wishStore, ACTIVE } from '../lib/wishes.svelte.js';
  import { every } from '../lib/every.js';

  const admin = $derived(!!session.user?.is_admin);
  let wishes = $state(null);
  let error = $state(null);
  let busy = $state(0);
  let noThumb = $state({});
  let declining = $state(null);
  let declineNote = $state('');

  async function load() {
    try {
      wishes = (await get('/wishes')).wishes;
      error = null;
    } catch (e) {
      error = e;
    }
  }

  // live: every change of a wish (wishStore.version) reloads the list
  $effect(() => {
    wishStore.version;
    load();
  });

  // while something prints: refresh now and then for the percentage (wish accounts get no printer events)
  $effect(() => {
    if (!wishes?.some((w) => w.status === 'printing')) return;
    return every(load, 20000, { immediate: false });
  });

  const open = $derived((wishes ?? []).filter((w) => w.status === 'open'));
  const running = $derived((wishes ?? []).filter((w) => ACTIVE.includes(w.status) && w.status !== 'open'));
  const closed = $derived((wishes ?? []).filter((w) => !ACTIVE.includes(w.status)));
  const groups = $derived(
    [
      { id: 'open', title: t('wishes.group_open'), items: open },
      { id: 'running', title: t('wishes.group_running'), items: running },
      { id: 'closed', title: t('wishes.group_closed'), items: closed },
    ].filter((g) => g.items.length),
  );

  const stem = (n) => (n || '').replace(/\.(stl|3mf|obj)$/i, '');

  function statusText(w) {
    if (w.status === 'printing' && w.progress != null)
      return t('wishes.printing_pct', { pct: Math.round(w.progress * 100) });
    return t(`wishes.status.${w.status}`);
  }

  // approve: the wisher hears about it right away, the print page then links the job it creates
  async function approve(w) {
    busy = w.id;
    try {
      if (w.status === 'open') await post(`/wishes/${w.id}/approve`, {});
      go(`/print/${w.file_id}?wish=${w.id}`);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = 0;
    }
  }

  async function decline(e) {
    e?.preventDefault?.();
    const w = declining;
    if (!w) return;
    busy = w.id;
    try {
      await post(`/wishes/${w.id}/decline`, { note: declineNote.trim() });
      declining = null;
      declineNote = '';
      await load();
    } catch (err) {
      toast(errorText(err), { kind: 'error' });
    } finally {
      busy = 0;
    }
  }

  async function takeBack(w) {
    busy = w.id;
    try {
      await post(`/wishes/${w.id}/cancel`);
      await load();
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = 0;
    }
  }
</script>

<Page title={t('wishes.title')} narrow>
  {#snippet actions()}
    {#if !admin}
      <Button size="sm" href="#/print"><Icon name="plus" size={16} stroke={2.4} />{t('wishes.new')}</Button>
    {/if}
  {/snippet}

  {#if error && !wishes}
    <EmptyState icon="wifi-off" title={errorText(error)} />
  {:else if wishes && !wishes.length}
    <EmptyState
      icon="sparkles"
      title={t('wishes.empty_title')}
      text={admin ? t('wishes.empty_admin') : t('wishes.empty_text')}
    >
      {#if !admin}
        <Button href="#/print">{t('wishes.new')}</Button>
      {/if}
    </EmptyState>
  {:else if wishes}
    {#each groups as g (g.id)}
      <h2 class="group">{g.title}</h2>
      <ul class="list">
        {#each g.items as w (w.id)}
          <li class="card" data-status={w.status}>
            <div class="top">
              <span class="thumb">
                {#if !w.file_id || noThumb[w.id]}
                  <Icon name="cube" size={30} stroke={1.4} />
                {:else}
                  <img
                    src={`/api/files/${w.file_id}/thumb.png`}
                    alt=""
                    loading="lazy"
                    onerror={() => (noThumb[w.id] = true)}
                  />
                {/if}
              </span>
              <span class="text">
                <span class="name"><Name name={stem(w.name)} /></span>
                <span class="sub">
                  {#if admin}{t('wishes.from', { name: w.from })} ·
                  {/if}{formatDate(w.created_at)}
                  {#if w.copies > 1}
                    · {t('wishes.copies_n', { n: w.copies })}{/if}
                </span>
                <span class="colors">
                  {#if w.colors.length}
                    {#each w.colors as c, i (i)}
                      <i style:background={c.color} title={c.material}></i>
                    {/each}
                  {:else}
                    <span class="sub">{t('wishes.color_any')}</span>
                  {/if}
                </span>
              </span>
              <span class="status">{statusText(w)}</span>
            </div>
            {#if w.status === 'printing' && w.progress != null}
              <div
                class="bar"
                role="progressbar"
                aria-valuenow={Math.round(w.progress * 100)}
                aria-valuemin="0"
                aria-valuemax="100"
              >
                <span style:width={`${Math.round(w.progress * 100)}%`}></span>
              </div>
            {/if}
            {#if w.note}<p class="note">„{w.note}“</p>{/if}
            {#if w.decision_note}
              <p class="answer"><Icon name="person" size={15} stroke={2} />{w.decision_note}</p>
            {/if}
            {#if admin && ['open', 'approved'].includes(w.status)}
              <div class="acts">
                {#if w.file_id}
                  <Button size="sm" busy={busy === w.id} onclick={() => approve(w)}>
                    {w.status === 'open' ? t('wishes.approve') : t('wishes.print')}
                  </Button>
                {/if}
                <Button size="sm" kind="secondary" onclick={() => ((declining = w), (declineNote = ''))}>
                  {t('wishes.decline')}
                </Button>
              </div>
            {:else if !admin && w.status === 'open'}
              <div class="acts">
                <Button size="sm" kind="secondary" busy={busy === w.id} onclick={() => takeBack(w)}>
                  {t('wishes.take_back')}
                </Button>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/each}
  {/if}
</Page>

<Sheet
  open={!!declining}
  title={declining ? t('wishes.decline_title', { name: stem(declining.name) }) : ''}
  onclose={() => (declining = null)}
>
  <form onsubmit={decline}>
    <label class="label" for="decline-note">{t('wishes.decline_note')}</label>
    <textarea id="decline-note" rows="3" maxlength="300" placeholder={t('wishes.decline_hint')} bind:value={declineNote}
    ></textarea>
  </form>
  {#snippet actions()}
    <Button size="lg" full kind="danger" busy={!!declining && busy === declining.id} onclick={decline}>
      {t('wishes.decline')}
    </Button>
  {/snippet}
</Sheet>

<style>
  .group {
    margin: 22px 4px 8px;
    font-size: 15px;
    font-weight: 600;
    color: var(--text-2);
  }
  .group:first-of-type {
    margin-top: 0;
  }
  .list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .card {
    min-width: 0;
    padding: 12px;
    border-radius: var(--r);
    background: var(--surface);
  }
  .top {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
  }
  .thumb {
    flex: none;
    display: grid;
    place-items: center;
    width: 56px;
    height: 56px;
    border-radius: var(--r-sm);
    background: var(--fill);
    color: var(--text-3);
    overflow: hidden;
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .text {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .name {
    font-weight: 600;
  }
  .sub {
    font-size: 13px;
    color: var(--text-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .colors {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-top: 2px;
  }
  .colors i {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 18%, transparent);
  }
  .status {
    flex: none;
    max-width: 40%;
    padding: 3px 9px;
    border-radius: 999px;
    background: var(--fill);
    color: var(--text-2);
    font-size: 12.5px;
    font-weight: 600;
    text-align: center;
  }
  [data-status='open'] .status {
    background: color-mix(in srgb, var(--warning) 22%, transparent);
    color: var(--text);
  }
  [data-status='approved'] .status,
  [data-status='queued'] .status,
  [data-status='printing'] .status {
    background: var(--accent-soft);
    color: var(--accent);
  }
  [data-status='done'] .status {
    background: color-mix(in srgb, var(--success, #34c759) 18%, transparent);
    color: var(--success, #34c759);
  }
  [data-status='declined'] .status {
    background: color-mix(in srgb, var(--danger) 14%, transparent);
    color: var(--danger);
  }
  .bar {
    height: 6px;
    margin-top: 10px;
    border-radius: 3px;
    background: var(--fill);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .note,
  .answer {
    margin: 10px 2px 0;
    font-size: 14px;
    overflow-wrap: anywhere;
  }
  .note {
    color: var(--text-2);
  }
  .answer {
    display: flex;
    gap: 6px;
    align-items: flex-start;
  }
  .acts {
    display: flex;
    gap: 8px;
    margin-top: 12px;
  }
  .label {
    display: block;
    font-size: 14px;
    font-weight: 500;
    color: var(--text-2);
    margin: 4px 4px 6px;
  }
  textarea {
    width: 100%;
    box-sizing: border-box;
    padding: 12px 14px;
    border: 0;
    border-radius: var(--r);
    background: var(--fill);
    color: var(--text);
    font: inherit;
    resize: vertical;
  }
</style>
