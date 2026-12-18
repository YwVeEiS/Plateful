<script>
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Icon from '../../components/Icon.svelte';
  import Segmented from '../../components/Segmented.svelte';
  import AccentPicker from '../../components/AccentPicker.svelte';
  import Switch from '../../components/Switch.svelte';
  import { t, detect } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { session, setSetting } from '../../lib/session.svelte.js';
  import { hintPrefs } from '../../lib/hints.js';

  const s = $derived(session.user.settings);
  const hints = $derived(hintPrefs(s));

  function showHidden() {
    setSetting('precheck_hidden', []);
    toast(t('precheck.settings_shown'));
  }
  const themes = $derived([
    { value: 'auto', label: t('appearance.theme_auto') },
    { value: 'light', label: t('appearance.theme_light') },
    { value: 'dark', label: t('appearance.theme_dark') },
  ]);
  const languages = $derived([
    ['auto', `${t('appearance.language_auto')} (${detect('auto') === 'de' ? 'Deutsch' : 'English'})`],
    ['de', 'Deutsch'],
    ['en', 'English'],
  ]);
</script>

<Page title={t('appearance.title')} backTo="/more" backLabel={t('more.title')} narrow>
  <List header={t('appearance.theme')}>
    <div class="pad">
      <Segmented options={themes} value={s.theme} label={t('appearance.theme')} onchange={(v) => setSetting('theme', v)} />
    </div>
  </List>

  <List header={t('appearance.accent')}>
    <AccentPicker value={s.accent} allowDefault defaultAccent={session.app.accent} onchange={(v) => setSetting('accent', v)} />
  </List>

  <List header={t('appearance.language')}>
    {#each languages as [code, label] (code)}
      <Row title={label} onclick={() => setSetting('language', code)}>
        {#snippet trailing()}
          {#if s.language === code}<span class="check"><Icon name="check" size={20} stroke={2.4} /></span>{/if}
        {/snippet}
      </Row>
    {/each}
  </List>

  <List header={t('precheck.settings_header')} footer={t('precheck.settings_footer')}>
    <Row title={t('precheck.settings_on')}>
      {#snippet trailing()}
        <Switch checked={hints.on} label={t('precheck.settings_on')} onchange={(v) => setSetting('precheck', v)} />
      {/snippet}
    </Row>
    {#if hints.hidden.length}
      <Row
        title={t('precheck.settings_show_hidden')}
        value={String(hints.hidden.length)}
        onclick={showHidden} />
    {/if}
  </List>

  {#if !session.user?.is_requester}
  <List header={t('appearance.firstlayer_header')} footer={t('appearance.firstlayer_footer')}>
    <Row title={t('appearance.firstlayer_on')}>
      {#snippet trailing()}
        <Switch checked={!!s.first_layer} label={t('appearance.firstlayer_on')} onchange={(v) => setSetting('first_layer', v)} />
      {/snippet}
    </Row>
  </List>
  {/if}
</Page>

<style>
  .pad {
    padding: 12px 16px;
  }
  .check {
    color: var(--accent);
  }
</style>
