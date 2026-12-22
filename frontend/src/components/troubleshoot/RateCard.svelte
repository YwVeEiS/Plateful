<script>
  // Printer page, after a print: failed or cancelled → card "Something went wrong?"; done → "How did it turn
  // out? 👍 / Something went wrong". Gone once rated or hidden (remembered per job on this device).
  import List from '../List.svelte';
  import Button from '../Button.svelte';
  import Icon from '../Icon.svelte';
  import Troubleshoot from './Troubleshoot.svelte';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { get, post } from '../../lib/api.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { checkKey, nextKey, nextHref } from '../../lib/learnmodels.js';
  import { session } from '../../lib/session.svelte.js';
  import { isExpert } from '../../lib/hints.js';

  let { job = null } = $props();

  const KEY = 'plateful-trouble-hidden';
  function hiddenIds() {
    try {
      return JSON.parse(localStorage.getItem(KEY) || '[]');
    } catch {
      return [];
    }
  }

  let rated = $state(null); // job id → true once a rating exists
  let checked = $state(null);
  let open = $state(false);
  let busy = $state(false);
  let learn = $state(null); // B9: {id, title, next} when the job printed a learning model

  $effect(() => {
    const id = job?.id;
    if (!id || checked === id) return;
    checked = id;
    rated = null;
    learn = null;
    if (hiddenIds().includes(id)) {
      rated = id;
      return;
    }
    get(`/jobs/${id}/feedback`)
      .then((r) => {
        if (checked !== id) return;
        if (r.feedback) rated = id;
        learn = r.learn ?? null;
      })
      .catch(() => null);
  });

  const show = $derived(!!job && checked === job.id && rated !== job.id);

  function hide() {
    const ids = [job.id, ...hiddenIds()].slice(0, 50);
    localStorage.setItem(KEY, JSON.stringify(ids));
    rated = job.id;
  }

  async function good() {
    busy = true;
    try {
      await post(`/jobs/${job.id}/feedback`, { rating: 'good' });
      rated = job.id;
      toast(t('trouble.rated_good'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }
</script>

{#if show}
  <List header={job.status === 'done' ? t('trouble.rate_title') : t('trouble.title')}>
    <div class="card">
      <p>{job.status === 'done' ? t('trouble.card_done', { name: job.name }) : t('trouble.card_failed')}</p>
      {#if learn && job.status === 'done' && !isExpert(session.user?.settings)}
        <p class="learn"><b>{t('learnmodels.check_label', { name: learn.title })}</b> {t(checkKey(learn.id))}</p>
      {/if}
      <div class="acts">
        {#if job.status === 'done'}
          <Button kind="secondary" size="sm" {busy} onclick={good}>
            <Icon name="check" size={15} stroke={2.4} />{t('trouble.rate_good')}
          </Button>
          <Button kind="gray" size="sm" onclick={() => (open = true)}>{t('trouble.rate_bad')}</Button>
          {#if learn?.next}
            <Button kind="gray" size="sm" href={nextHref(learn, job)}>{t(nextKey(learn.id))}</Button>
          {/if}
        {:else}
          <Button kind="secondary" size="sm" onclick={() => (open = true)}>
            <Icon name="bulb" size={15} stroke={2.2} />{t('trouble.open')}
          </Button>
          <Button kind="gray" size="sm" onclick={hide}>{t('trouble.dismiss')}</Button>
        {/if}
      </div>
    </div>
  </List>
{/if}

<Troubleshoot bind:open {job} onrated={() => (rated = job.id)} />

<style>
  .card {
    padding: 12px 16px;
  }
  .card p {
    margin: 0 0 10px;
    overflow-wrap: anywhere;
  }
  .card p.learn {
    font-size: 14px;
    color: var(--text-2);
  }
  .learn b {
    font-weight: 600;
    color: var(--text);
  }
  .acts {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
</style>
