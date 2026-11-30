<script>
  // Felder nach Gruppen (Advanced-Einstellungen, Profil-Editor). Zeigt den Wert aus `defaults`, solange er
  // nicht in `values` geändert ist; `onset(key, value)` meldet jede Änderung (null = zurück auf den Standard).
  import List from './List.svelte';
  import Switch from './Switch.svelte';
  import Icon from './Icon.svelte';
  import { t } from '../lib/i18n.svelte.js';

  let {
    groups,
    fields = [],
    defaults = {},
    values = $bindable({}),
    groupLabel = (g) => t(`adv.group.${g}`),
    label = (f) => t(`adv.f.${f.key}`),
    footer = () => '',
    disabled = false,
    onset = null,
  } = $props();

  function current(f) {
    return f.key in values ? values[f.key] : defaults[f.key];
  }

  function set(f, v) {
    const next = { ...values };
    const off = v === '' || v == null || v === defaults[f.key];
    if (off) delete next[f.key];
    else next[f.key] = v;
    values = next;
    onset?.(f.key, off ? null : v);
  }

  function setNumber(f, raw) {
    const n = Number(String(raw).replace(',', '.'));
    if (raw === '' || Number.isNaN(n)) return set(f, null);
    set(f, Math.min(f.max, Math.max(f.min, f.type === 'float' ? n : Math.round(n))));
  }

  function optLabel(f, o) {
    const k = `adv.opt.${f.key}.${o}`;
    const s = t(k);
    return s === k ? o : s;
  }
</script>

{#each groups as g (g)}
  {@const list = fields.filter((f) => f.group === g)}
  {#if list.length}
    <List header={groupLabel(g)} footer={footer(g)}>
      {#each list as f (f.key)}
        {@const mod = f.key in values}
        <div class="field" class:mod>
          <span class="name">
            {label(f)}
            {#if mod && !disabled}
              <button class="reset" type="button" onclick={() => set(f, null)} aria-label={t('adv.reset')} title={t('adv.reset_to', { v: defaults[f.key] ?? '–' })}>
                <Icon name="undo" size={14} stroke={2.2} />
              </button>
            {/if}
          </span>
          {#if f.type === 'bool'}
            <Switch checked={!!current(f)} {disabled} onchange={(v) => set(f, v)} label={label(f)} />
          {:else if f.type === 'enum'}
            <select class="select" value={current(f) ?? ''} {disabled} onchange={(e) => set(f, e.currentTarget.value)} aria-label={label(f)}>
              {#if current(f) == null}<option value="">–</option>{/if}
              {#each f.options as o (o)}<option value={o}>{optLabel(f, o)}</option>{/each}
              {#if current(f) != null && !f.options.includes(current(f))}<option value={current(f)}>{current(f)}</option>{/if}
            </select>
          {:else}
            <span class="num">
              <input
                type="number"
                inputmode="decimal"
                min={f.min}
                max={f.max}
                step={f.step ?? 1}
                value={current(f) ?? ''}
                placeholder="–"
                {disabled}
                onchange={(e) => setNumber(f, e.currentTarget.value)}
                aria-label={label(f)}
              />
              <small>{f.unit ?? ''}</small>
            </span>
          {/if}
        </div>
      {/each}
    </List>
  {/if}
{/each}

<style>
  .field {
    display: flex;
    align-items: center;
    gap: 12px;
    min-height: 48px;
    padding: 6px 16px;
  }
  .field + .field {
    border-top: 0.5px solid var(--separator);
  }
  .name {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .mod .name {
    color: var(--accent);
    font-weight: 600;
  }
  .reset {
    display: inline-flex;
    padding: 4px;
    border: 0;
    border-radius: 8px;
    background: var(--fill);
    color: var(--text-2);
  }
  .num {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: none;
  }
  .num input {
    width: 84px;
    height: 34px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    text-align: right;
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }
  .num small {
    width: 36px;
    color: var(--text-2);
    font-size: 13px;
  }
  .select {
    width: 168px;
    max-width: 52%;
    flex: none;
    height: 34px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--fill);
    font-size: 15px;
  }
</style>
