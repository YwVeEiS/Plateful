<script>
  // Printer page → look at the first layer (B7, backend/app/firstlayer.py). Never automatic: the account setting
  // (Help & notes) switches it on for own prints, here it's switched per print while the first layer is printing.
  // After layer 1 the camera frame comes (live event + notification): banner, and a sheet with the frame, three
  // comparison pictures (too high / good / too low) and "Looks bad" → cancel the print? and what helps.
  import List from './List.svelte';
  import Row from './Row.svelte';
  import Switch from './Switch.svelte';
  import Sheet from './Sheet.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import { get, post, put } from '../lib/api.js';
  import { t, errorText } from '../lib/i18n.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import { every } from '../lib/every.js';
  import { live, onLive } from '../lib/live.svelte.js';
  import { route } from '../lib/router.svelte.js';

  let { printerId, status = '' } = $props();

  const SAMPLES = ['too_high', 'good', 'too_low'];
  const seenKey = (job) => `plateful-firstlayer-${job}`;

  let info = $state(null); // {job_id, on, shot, open}
  let open = $state(false);
  let bad = $state(false); // second page: "Looks bad"
  let sure = $state(false); // second tap on "cancel"
  let busy = $state('');
  let seen = $state(false);
  let autoOpened = 0; // job whose sheet opened by itself (notification link, live event)

  async function load(openIt = false) {
    try {
      const d = await get(`/printers/${printerId}/firstlayer`);
      info = d;
      seen = !!d.shot && localStorage.getItem(seenKey(d.shot.job_id)) === '1';
      const linked = Number(route.query.firstlayer);
      if (d.shot && autoOpened !== d.shot.job_id && (openIt || linked === d.shot.job_id)) {
        autoOpened = d.shot.job_id;
        show();
      }
    } catch {
      /* next try */
    }
  }

  $effect(() => {
    status;
    load();
  });
  $effect(() =>
    onLive((msg) => {
      if (msg.type === 'first_layer' && msg.printer_id === printerId) load(true);
      else if (msg.type === 'hello') load();
    }),
  );
  $effect(() => {
    if (!live.connected) return every(() => load(), 15000, { immediate: false });
  });

  function show() {
    bad = false;
    sure = false;
    open = true;
  }

  function markSeen() {
    if (!info?.shot) return;
    localStorage.setItem(seenKey(info.shot.job_id), '1');
    seen = true;
  }

  async function toggle(on) {
    const job = info?.job_id;
    if (!job) return;
    info = { ...info, on };
    try {
      await put(`/jobs/${job}/firstlayer`, { on });
    } catch (e) {
      info = { ...info, on: !on };
      toast(errorText(e), { kind: 'error' });
    }
  }

  function looksGood() {
    markSeen();
    open = false;
    toast(t('firstlayer.good_toast'));
  }

  async function cancel() {
    if (!sure) {
      sure = true;
      return;
    }
    busy = 'cancel';
    try {
      await post(`/printers/${printerId}/action`, { action: 'cancel' });
      markSeen();
      open = false;
      toast(t('firstlayer.cancelled'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = '';
      sure = false;
    }
  }

  function keepPrinting() {
    markSeen();
    open = false;
  }

  const printing = $derived(['printing', 'paused'].includes(status));
</script>

{#if info?.job_id && printing}
  {#if info.shot && !seen}
    <section class="banner">
      {#if info.shot.image_url}
        <button type="button" class="thumb" onclick={show} aria-label={t('firstlayer.open')}>
          <img src={info.shot.image_url} alt={t('firstlayer.picture')} />
        </button>
      {/if}
      <div class="txt">
        <strong>
          <Icon name="layers" size={16} stroke={2.2} />
          {info.shot.image_url ? t('firstlayer.ready') : t('firstlayer.ready_no_camera')}
        </strong>
        <Button kind="secondary" size="sm" onclick={show}>{t('firstlayer.open')}</Button>
      </div>
    </section>
  {:else if info.open}
    <List>
      <Row title={t('firstlayer.switch')} subtitle={info.on ? t('firstlayer.waiting') : t('firstlayer.switch_hint')}>
        {#snippet trailing()}
          <Switch checked={info.on} label={t('firstlayer.switch')} onchange={toggle} />
        {/snippet}
      </Row>
    </List>
  {/if}
{/if}

<Sheet bind:open title={bad ? t('firstlayer.bad_title') : t('firstlayer.title')}>
  {#if !bad}
    {#if info?.shot?.image_url}
      <img class="frame" src={info.shot.image_url} alt={t('firstlayer.picture')} />
    {:else}
      <p class="sheet-text">{t('firstlayer.no_picture')}</p>
    {/if}
    <h3>{t('firstlayer.compare')}</h3>
    <div class="samples">
      {#each SAMPLES as s (s)}
        <figure class:good={s === 'good'}>
          <img src={`firstlayer/${s}.svg`} alt="" />
          <figcaption><strong>{t(`firstlayer.${s}`)}</strong><span>{t(`firstlayer.${s}_text`)}</span></figcaption>
        </figure>
      {/each}
    </div>
  {:else}
    <p class="sheet-text">{t('firstlayer.bad_text')}</p>
    <ul class="tips">
      <li>{t('firstlayer.tip_bed')}</li>
      <li>{t('firstlayer.tip_slow')}</li>
      <li>{t('firstlayer.tip_zoffset')}</li>
    </ul>
  {/if}
  {#snippet actions()}
    {#if !bad}
      <Button size="lg" full onclick={looksGood}>{t('firstlayer.looks_good')}</Button>
      <Button kind="secondary" size="lg" full onclick={() => (bad = true)}>{t('firstlayer.looks_bad')}</Button>
    {:else}
      {#if printing}
        <Button kind="danger" size="lg" full busy={busy === 'cancel'} disabled={!!busy} onclick={cancel}>
          {sure ? t('firstlayer.cancel_sure') : t('firstlayer.cancel')}
        </Button>
      {/if}
      <Button kind="secondary" size="lg" full disabled={!!busy} onclick={keepPrinting}>{t('firstlayer.keep')}</Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .banner {
    display: flex;
    gap: 12px;
    align-items: center;
    background: var(--surface);
    border: 2px solid var(--accent);
    border-radius: var(--r);
    padding: 10px;
    margin-bottom: 16px;
    min-width: 0;
  }
  .thumb {
    flex: none;
    padding: 0;
    border: 0;
    background: none;
    cursor: pointer;
  }
  .thumb img {
    display: block;
    width: 96px;
    height: 72px;
    object-fit: cover;
    border-radius: calc(var(--r) / 2);
  }
  .txt {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .txt strong {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .frame {
    display: block;
    width: 100%;
    border-radius: calc(var(--r) / 2);
    margin-bottom: 12px;
  }
  h3 {
    font-size: 15px;
    margin: 4px 0 8px;
  }
  .samples {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }
  figure {
    margin: 0;
    min-width: 0;
  }
  figure img {
    display: block;
    width: 100%;
    border-radius: calc(var(--r) / 2);
    border: 2px solid transparent;
  }
  figure.good img {
    border-color: var(--success);
  }
  figcaption {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-top: 4px;
    font-size: 12px;
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  figcaption strong {
    color: var(--text);
    font-size: 13px;
  }
  .sheet-text {
    margin: 0 0 12px;
    color: var(--text-2);
  }
  .tips {
    margin: 0;
    padding-left: 20px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
</style>
