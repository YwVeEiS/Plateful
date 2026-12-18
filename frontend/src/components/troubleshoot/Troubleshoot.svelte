<script>
  // "Print failed" help (feature 2): pick what went wrong from pictures → one question where needed →
  // one change per problem with before → after and up to two tips → apply to the next print of the model,
  // material values optionally also to the slot's filament profile. Rules: backend troubleshoot.py.
  import Sheet from '../Sheet.svelte';
  import Button from '../Button.svelte';
  import Switch from '../Switch.svelte';
  import Icon from '../Icon.svelte';
  import { t, i18n, errorText } from '../../lib/i18n.svelte.js';
  import { get, post } from '../../lib/api.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { PROBLEMS, image, problemsBody, openQuestions, changeText, grouped } from '../../lib/troubleshoot.js';

  // job: {id, name, status, file_id?}; onrated(feedback) after saving
  let { open = $bindable(false), job = null, onrated } = $props();

  let step = $state('pick'); // pick | question | suggest | done
  let picked = $state([]);
  let answers = $state({});
  let feedback = $state(null);
  let chosen = $state({}); // suggestion id → on
  let toProfile = $state(false);
  let busy = $state(false);
  let result = $state(null);

  const fmt = (v) =>
    new Intl.NumberFormat(i18n.lang === 'de' ? 'de-DE' : 'en-GB', { maximumFractionDigits: 3 }).format(v);

  // fresh start each time it opens; problems picked before are preselected
  let loadedFor = null;
  $effect(() => {
    if (!open || !job || loadedFor === job.id) return;
    loadedFor = job.id;
    step = 'pick';
    picked = [];
    answers = {};
    feedback = null;
    result = null;
    get(`/jobs/${job.id}/feedback`)
      .then((r) => {
        if (r.feedback?.rating === 'bad' && !picked.length) {
          picked = r.feedback.problems.map((p) => p.id);
          answers = Object.fromEntries(r.feedback.problems.filter((p) => p.detail).map((p) => [p.id, p.detail]));
        }
      })
      .catch(() => null);
  });
  $effect(() => {
    if (!open) loadedFor = null;
  });

  const questions = $derived(openQuestions(picked, {}));
  const groups = $derived(grouped(feedback));
  const mains = $derived(groups.map((g) => g.main).filter(Boolean));
  const anyMaterial = $derived(mains.some((s) => s.scope === 'material' && chosen[s.id]));
  // a tip that points to a test print: flow, or retraction for strings (K1)
  const calibKind = $derived(
    ['flow', 'retract'].find((k) => groups.some((g) => g.tips.some((x) => x.text_key === `tip_calibrate_${k}`))) ??
      null,
  );
  const calibrate = $derived(
    feedback?.context && calibKind
      ? `#/more/calibrate?printer=${feedback.context.printer_id}&tool=${feedback.context.tool}`
      : '',
  );

  // adhesion, first layer, warping: often a greasy bed → maintenance card on the printer page (B6)
  const bedPage = $derived(
    feedback?.context?.printer_id && groups.some((g) => ['bed_adhesion', 'first_layer', 'warping'].includes(g.problem))
      ? `#/printer/${feedback.context.printer_id}`
      : '',
  );

  function toggle(id) {
    picked = picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id];
  }

  function next() {
    if (step === 'pick' && questions.length) step = 'question';
    else send();
  }

  async function send() {
    busy = true;
    try {
      const r = await post(`/jobs/${job.id}/feedback`, { rating: 'bad', problems: problemsBody(picked, answers) });
      feedback = r.feedback;
      chosen = Object.fromEntries(
        grouped(feedback)
          .filter((g) => g.main)
          .map((g) => [g.main.id, true]),
      );
      toProfile = false;
      step = 'suggest';
      onrated?.(feedback);
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  async function apply() {
    busy = true;
    try {
      const ids = mains.filter((s) => chosen[s.id]).map((s) => s.id);
      result = await post(`/jobs/${job.id}/feedback/apply`, {
        suggestions: ids,
        to_profile: toProfile && anyMaterial,
        suffix: t('trouble.suffix'),
      });
      step = 'done';
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      busy = false;
    }
  }

  const title = $derived(
    step === 'pick' ? t('trouble.pick') : step === 'question' ? t('trouble.question_title') : t('trouble.suggest'),
  );
</script>

<Sheet bind:open {title}>
  {#if step === 'pick'}
    <p class="hint">{t('trouble.pick_hint')}</p>
    <div class="grid" role="group" aria-label={t('trouble.pick')}>
      {#each PROBLEMS as p (p.id)}
        <button
          type="button"
          class="card"
          class:on={picked.includes(p.id)}
          aria-pressed={picked.includes(p.id)}
          onclick={() => toggle(p.id)}
        >
          <img src={image(p.id)} alt="" width="160" height="120" />
          <span class="name">{t(`trouble.p.${p.id}`)}</span>
          <small>{t(`trouble.p_hint.${p.id}`)}</small>
          {#if picked.includes(p.id)}<span class="tick"><Icon name="check" size={14} stroke={3} /></span>{/if}
        </button>
      {/each}
    </div>
  {:else if step === 'question'}
    {#each questions as q (q.id)}
      <div class="question">
        <img src={image(q.id)} alt="" width="96" height="72" />
        <div>
          <p class="q">{t(`trouble.question.${q.id}`)}</p>
          <div class="answers">
            {#each q.question as d (d)}
              <button
                type="button"
                class="answer"
                class:on={answers[q.id] === d}
                aria-pressed={answers[q.id] === d}
                onclick={() => (answers = { ...answers, [q.id]: d })}
              >
                {t(`trouble.detail.${d}`)}
              </button>
            {/each}
          </div>
        </div>
      </div>
    {/each}
  {:else if step === 'suggest' && feedback}
    {#if job?.name}<p class="hint">{t('trouble.suggest_for', { name: job.name })}</p>{/if}
    {#each groups as g (g.problem)}
      <section class="sug">
        <header>
          <img src={image(g.problem)} alt="" width="64" height="48" />
          <span class="pname">
            {t(`trouble.p.${g.problem}`)}{#if g.detail}{' · '}{t(`trouble.detail.${g.detail}`)}{/if}
          </span>
        </header>
        {#if g.main}
          <label class="change">
            <input type="checkbox" bind:checked={chosen[g.main.id]} />
            <span>
              <strong>{changeText(t, g.main, fmt)}</strong>
              <small>{t(`trouble.${g.main.text_key}`)}</small>
              <span class="scope {g.main.scope}">{t(`trouble.scope_${g.main.scope}`)}</span>
            </span>
          </label>
        {:else}
          <p class="nothing">{t('trouble.nothing')}</p>
        {/if}
        {#if g.tips.length}
          <ul class="tips">
            {#each g.tips as tip (tip.id)}
              <li><Icon name="bulb" size={15} />{t(`trouble.${tip.text_key}`)}</li>
            {/each}
          </ul>
        {/if}
      </section>
    {/each}
    {#if calibrate}
      <div class="calib">
        <span>{t('trouble.calibrate_hint')}</span>
        <Button kind="secondary" size="sm" href={calibrate} onclick={() => (open = false)}>
          <Icon name="scale" size={15} stroke={2.2} />{t(
            calibKind === 'retract' ? 'trouble.calibrate_retract' : 'trouble.calibrate',
          )}
        </Button>
      </div>
    {/if}
    {#if bedPage}
      <div class="calib">
        <span>{t('trouble.bed_maintenance')}</span>
        <Button kind="secondary" size="sm" href={bedPage} onclick={() => (open = false)}>
          <Icon name="sparkles" size={15} stroke={2.2} />{t('trouble.bed_maintenance_open')}
        </Button>
      </div>
    {/if}
    {#if mains.length}
      <p class="note">{t('trouble.model_hint')}</p>
      {#if mains.some((s) => s.scope === 'material')}
        <div class="profile">
          <span>
            <span>{t('trouble.to_profile')}</span>
            <small>
              {feedback.profile_offer
                ? t('trouble.to_profile_hint', {
                    slot: feedback.profile_offer.slot,
                    profile: feedback.profile_offer.profile,
                  })
                : t('trouble.to_profile_off')}
            </small>
          </span>
          <Switch
            bind:checked={toProfile}
            label={t('trouble.to_profile')}
            disabled={!feedback.profile_offer || !anyMaterial}
          />
        </div>
      {/if}
    {/if}
  {:else if step === 'done' && result}
    <div class="done">
      <Icon name="check" size={28} stroke={2.4} />
      <p>
        {#if result.next && result.profile}{t('trouble.applied_profile', { profile: result.profile.name })}
        {:else if result.profile}{t('trouble.applied_only_profile', { profile: result.profile.name })}
        {:else}{t('trouble.applied', { name: job?.name ?? '' })}{/if}
      </p>
    </div>
  {/if}

  {#snippet actions()}
    {#if step === 'pick'}
      <Button size="lg" full disabled={!picked.length} {busy} onclick={next}>{t('common.next')}</Button>
    {:else if step === 'question'}
      <Button kind="gray" onclick={() => (step = 'pick')}>{t('common.back')}</Button>
      <Button size="lg" full {busy} onclick={send}>{t('common.next')}</Button>
    {:else if step === 'suggest'}
      <Button kind="gray" onclick={() => (step = 'pick')}>{t('trouble.again')}</Button>
      {#if mains.length}
        <Button size="lg" full {busy} disabled={!mains.some((s) => chosen[s.id])} onclick={apply}>
          {t('trouble.take')}
        </Button>
      {:else}
        <Button size="lg" full onclick={() => (open = false)}>{t('common.done')}</Button>
      {/if}
    {:else}
      <Button size="lg" full onclick={() => (open = false)}>{t('common.done')}</Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .hint {
    margin: 0 0 12px;
    color: var(--text-2);
    font-size: 14px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(140px, 100%), 1fr));
    gap: 10px;
  }
  .card {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 2px;
    min-width: 0;
    padding: 6px 6px 8px;
    border: 2px solid transparent;
    border-radius: 14px;
    background: var(--fill);
    color: var(--text);
    text-align: left;
    cursor: pointer;
    font: inherit;
  }
  .card.on {
    border-color: var(--accent);
  }
  .card img {
    width: 100%;
    height: auto;
    border-radius: 9px;
  }
  .card .name {
    margin-top: 4px;
    font-size: 14px;
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .card small {
    color: var(--text-2);
    font-size: 12px;
    overflow-wrap: anywhere;
  }
  .tick {
    position: absolute;
    top: 10px;
    right: 10px;
    display: grid;
    place-items: center;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    background: var(--accent);
    color: var(--on-accent);
  }
  .question {
    display: flex;
    gap: 12px;
    align-items: flex-start;
    margin-bottom: 16px;
  }
  .question img {
    flex: none;
    border-radius: 8px;
  }
  .question > div {
    min-width: 0;
  }
  .q {
    margin: 0 0 8px;
    font-weight: 600;
  }
  .answers {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .answer {
    padding: 8px 14px;
    border: 2px solid transparent;
    border-radius: 999px;
    background: var(--fill);
    color: var(--text);
    font: inherit;
    cursor: pointer;
  }
  .answer.on {
    border-color: var(--accent);
  }
  .sug {
    margin-bottom: 14px;
    padding: 10px 12px;
    border-radius: 14px;
    background: var(--fill);
  }
  .sug header {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
  }
  .sug header img {
    flex: none;
    border-radius: 6px;
  }
  .pname {
    min-width: 0;
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .change {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    cursor: pointer;
  }
  .change input {
    flex: none;
    width: 20px;
    height: 20px;
    margin: 2px 0 0;
    accent-color: var(--accent);
  }
  .change > span {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .change strong {
    overflow-wrap: anywhere;
  }
  .change small,
  .nothing {
    color: var(--text-2);
    font-size: 13px;
  }
  .nothing {
    margin: 0;
  }
  .scope {
    align-self: flex-start;
    margin-top: 4px;
    padding: 1px 8px;
    border-radius: 999px;
    background: var(--surface);
    color: var(--text-2);
    font-size: 11px;
  }
  .scope.material {
    color: var(--accent);
  }
  .tips {
    margin: 8px 0 0;
    padding: 0;
    list-style: none;
  }
  .tips li {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    margin-top: 4px;
    color: var(--text-2);
    font-size: 13px;
  }
  .tips :global(svg) {
    flex: none;
    margin-top: 1px;
  }
  .calib,
  .profile {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 12px;
    font-size: 14px;
  }
  .calib > span,
  .profile > span {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .profile small,
  .calib > span {
    color: var(--text-2);
    font-size: 13px;
    overflow-wrap: anywhere;
  }
  .note {
    margin: 0 0 12px;
    color: var(--text-2);
    font-size: 13px;
  }
  .done {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    padding: 16px 0;
    color: var(--success);
    text-align: center;
  }
  .done p {
    margin: 0;
    color: var(--text);
  }
</style>
