<script>
  // Help and notes while printing, per account: notes after slicing (B3) and the first-layer check.
  // The place for further switches that show or hide help, among them the experienced mode (lib/hints.js isExpert).
  import Page from '../../components/Page.svelte';
  import List from '../../components/List.svelte';
  import Row from '../../components/Row.svelte';
  import Switch from '../../components/Switch.svelte';
  import { t } from '../../lib/i18n.svelte.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { session, setting, setSetting } from '../../lib/session.svelte.js';
  import { hintPrefs, isExpert } from '../../lib/hints.js';

  const s = $derived(session.user.settings);
  const hints = $derived(hintPrefs(s));
  const expert = $derived(isExpert(s));

  function showHidden() {
    setSetting('precheck_hidden', []);
    toast(t('precheck.settings_shown'));
  }
</script>

<Page title={t('more.hints')} backTo="/more" backLabel={t('more.title')} narrow>
  <List header={t('expert.header')} footer={t('expert.footer')}>
    <Row title={t('expert.on')}>
      {#snippet trailing()}
        <Switch checked={expert} label={t('expert.on')} onchange={(v) => setSetting('expert', v)} />
      {/snippet}
    </Row>
  </List>

  <List
    header={t('precheck.settings_header')}
    footer={expert ? t('expert.precheck_footer') : t('precheck.settings_footer')}
  >
    <Row title={t('precheck.settings_on')}>
      {#snippet trailing()}
        <Switch checked={hints.on} label={t('precheck.settings_on')} onchange={(v) => setSetting('precheck', v)} />
      {/snippet}
    </Row>
    {#if hints.hidden.length}
      <Row title={t('precheck.settings_show_hidden')} value={String(hints.hidden.length)} onclick={showHidden} />
    {/if}
  </List>

  {#if !session.user?.is_requester}
    <List header={t('appearance.firstlayer_header')} footer={t('appearance.firstlayer_footer')}>
      <Row title={t('appearance.firstlayer_on')}>
        {#snippet trailing()}
          <Switch
            checked={setting('first_layer')}
            label={t('appearance.firstlayer_on')}
            onchange={(v) => setSetting('first_layer', v)}
          />
        {/snippet}
      </Row>
    </List>
  {/if}
</Page>
