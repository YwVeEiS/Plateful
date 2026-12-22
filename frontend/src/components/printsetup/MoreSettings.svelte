<script>
  // Print setup, "More settings": brim, strength and a process profile instead of the quality.
  import List from '../List.svelte';
  import Segmented from '../Segmented.svelte';
  import HelpButton from '../HelpButton.svelte';
  import { t } from '../../lib/i18n.svelte.js';

  let { draft: d } = $props();

  const adhesionOpts = $derived(['auto', 'on', 'off'].map((v) => ({ value: v, label: t(`print.a.${v}`) })));
  const strengthOpts = $derived(['light', 'normal', 'strong'].map((v) => ({ value: v, label: t(`print.st.${v}`) })));
</script>

<List>
  <div class="pad stack">
    <div class="field">
      <span>
        {t('print.adhesion')}<HelpButton key="adhesion" title={t('print.adhesion')} />
      </span><Segmented
        options={adhesionOpts}
        bind:value={d.basic.adhesion}
        onchange={() => (d.manual.adhesion = true)}
        label={t('print.adhesion')}
      />
    </div>
    <div class="field">
      <span>
        {t('print.strength')}<HelpButton key="strength" title={t('print.strength')} />
      </span><Segmented options={strengthOpts} bind:value={d.basic.strength} label={t('print.strength')} />
    </div>
    {#if d.ownProcesses.length || d.sysProfiles.processes.length}
      <label>
        {t('profiles.process_profile')}
        <select class="select" bind:value={d.processProfile} aria-label={t('profiles.process_profile')}>
          <option value={null}>{t('profiles.process_none')}</option>
          {#if d.ownProcesses.length}
            <optgroup label={t('profiles.own')}>
              {#each d.ownProcesses as op (op.id)}<option value={op.id}>{op.name}</option>{/each}
            </optgroup>
          {/if}
          {#if d.sysProfiles.processes.length}
            <optgroup label={t('profiles.orca')}>
              {#each d.sysProfiles.processes as sp (sp.name)}<option value={'sys:' + sp.name}>
                  {sp.name}
                </option>{/each}
            </optgroup>
          {/if}
        </select>
      </label>
    {/if}
  </div>
</List>

<style>
  .pad {
    padding: 12px 16px;
  }
  .stack {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .stack label,
  .stack .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 13px;
    color: var(--text-2);
  }
  .select {
    width: 100%;
    height: 44px;
    padding: 0 12px;
    border-radius: 10px;
    border: 0;
    background: var(--fill);
    font-size: 16px;
  }
</style>
