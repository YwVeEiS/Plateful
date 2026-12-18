<script>
  // Step 1: search the network (twice: the second run catches printers that answered late), pick a hit.
  // Printers already set up lead straight to "check". "Not listed?" explains what to try, or enter by hand.
  import List from '../List.svelte';
  import Row from '../Row.svelte';
  import Button from '../Button.svelte';
  import Icon from '../Icon.svelte';
  import { post } from '../../lib/api.js';
  import { t, errorText } from '../../lib/i18n.svelte.js';
  import { store, modelLabel } from '../../lib/printers.svelte.js';
  import { knownPrinter, mergeHits } from '../../lib/onboarding.js';

  let { onpick, onknown } = $props();

  let found = $state([]);
  let run = $state(0); // 0 idle, 1 first run, 2 second run
  let error = $state('');
  let help = $state(false);

  const ICON = { bambu: 'printer', moonraker: 'printer', prusalink: 'printer', anycubic: 'printer' };

  async function search() {
    error = '';
    found = [];
    for (const n of [1, 2]) {
      run = n;
      try {
        found = mergeHits(found, (await post('/printers/discover')).found);
      } catch (e) {
        error = errorText(e);
        break;
      }
    }
    run = 0;
  }
  search();

  function subtitle(f) {
    const parts = [f.model ? modelLabel(f.model) : f.model_code || '', f.host];
    if (knownPrinter(f, store.printers) != null) parts.push(t('onboarding.known'));
    else if (f.lan_mode === false) parts.push(t('onboarding.cloud_only'));
    return parts.filter(Boolean).join(' · ');
  }

  function tap(f) {
    const id = knownPrinter(f, store.printers);
    if (id != null) onknown(id);
    else onpick(f);
  }
</script>

<h2 class="ob-title">{t('onboarding.search_title')}</h2>
<p class="ob-text">{t('onboarding.search_text')}</p>

<List header={run ? (run === 1 ? t('onboarding.searching') : t('onboarding.searching_again')) : t('onboarding.found')}>
  {#if run && !found.length}
    <Row><span class="searching"><span class="spin"></span>{t('onboarding.searching')}</span></Row>
  {:else if !found.length}
    <Row title={t('onboarding.none_found')} />
  {/if}
  {#each found as f (f.host + (f.serial || ''))}
    <Row
      icon={ICON[f.protocol] || 'printer'}
      title={f.name || modelLabel(f.model)}
      subtitle={subtitle(f)}
      onclick={() => tap(f)}
      chevron
    />
  {/each}
</List>
{#if error}<p class="ob-error">{error}</p>{/if}

<div class="row-btns">
  <Button kind="secondary" busy={run > 0} onclick={search}>
    <Icon name="refresh" size={17} stroke={2} />{t('onboarding.search_again')}
  </Button>
  <Button kind="plain" onclick={() => (help = !help)}>{t('onboarding.not_listed')}</Button>
</div>

{#if help}
  <div class="help">
    <h3>{t('onboarding.help_title')}</h3>
    <ul>
      {#each ['help_network', 'help_power', 'help_bambu', 'help_ip'] as k (k)}<li>{t(`onboarding.${k}`)}</li>{/each}
    </ul>
  </div>
  <Button
    kind="secondary"
    full
    onclick={() => onpick({ manual: true, protocol: null, host: '', model: null, name: '' })}
  >
    {t('onboarding.manual')}
  </Button>
{/if}

<style>
  .row-btns {
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    margin: -12px 0 20px;
  }
  .searching {
    display: flex;
    align-items: center;
    gap: 10px;
    color: var(--text-2);
  }
  .spin {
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
  .help {
    padding: 14px 16px;
    border-radius: var(--r);
    background: var(--fill);
    margin-bottom: 12px;
  }
  .help h3 {
    font-size: 15px;
    margin: 0 0 6px;
  }
  .help ul {
    margin: 0;
    padding-left: 18px;
    color: var(--text-2);
    font-size: 14px;
  }
  .help li + li {
    margin-top: 4px;
  }
</style>
