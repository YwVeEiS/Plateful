<script>
  // Parts and height ranges of the chosen object (lib/parts.js, commands through viewer.act to lib/editor.js)
  import { t } from '../lib/i18n.svelte.js';
  import { MAX_PARTS, MAX_RANGES } from '../lib/parts.js';
  import AdaptivePanel from './AdaptivePanel.svelte';

  let { viewer, info = {}, filaments = 1, mixes = 0, adaptive = null } = $props();

  const target = $derived(info ? viewer?.act('partsTarget') : null);
  let open = $state(-1);

  const fmt = (v, d = 1) => (v == null ? '' : String(Math.round(v * 10 ** d) / 10 ** d));
  function num(raw) {
    const n = Number(String(raw).replace(',', '.'));
    return Number.isFinite(n) ? n : null;
  }

  function add(kind, shape) {
    if (!target) return;
    const opts = kind === 'part' && filaments > 1 ? { extruder: 2 } : {};
    const k = viewer?.act('addPart', kind, shape, opts);
    if (k >= 0) open = k;
  }

  // "Löcher verstärken": rings around the found holes (ModelView.reinforceHoles, lib/holes.js)
  let reinforcing = $state(false);
  async function reinforce() {
    reinforcing = true;
    try {
      await viewer?.reinforceHoles();
    } finally {
      reinforcing = false;
    }
  }

  function upd(k, patch) {
    viewer?.act('updatePart', target.src, k, patch);
  }

  function setVec(k, key, axis, raw, min = null) {
    const n = num(raw);
    if (n == null || (min != null && n < min)) return;
    const v = [...target.parts[k][key]];
    v[axis] = n;
    upd(k, { [key]: v });
  }

  // filament: number or mixed colour 'm1' …
  const val = (key, raw) => (key === 'extruder' && /^m\d$/.test(raw) ? raw : num(raw));

  function setSetting(k, key, raw) {
    const n = raw === '' ? null : val(key, raw);
    upd(k, { settings: { [key]: n } });
  }

  // text raised ↔ engraved: part or cut-out, the thickness moves above or below the top face
  function textKind(k, kind) {
    const p = target.parts[k];
    if (p.kind === kind) return;
    const d = p.size[2];
    const off = [...p.off];
    off[2] += kind === 'negative' ? -d + 0.02 : d - 0.02;
    upd(k, { kind, off, settings: kind === 'part' && filaments > 1 ? { extruder: 2 } : {} });
  }

  function remove(k) {
    viewer?.act('removePart', target.src, k);
    open = -1;
  }

  function addRange() {
    const h = target.height;
    const list = target.ranges;
    const lo = list.length ? Math.min(h - 0.4, Math.max(...list.map((r) => r.max_z))) : Math.round(h * 5) / 10;
    viewer?.act('setRanges', target.src, [
      ...list,
      { min_z: Math.max(0, lo), max_z: Math.round(h * 10) / 10, settings: { layer_height: 0.1 } },
    ]);
  }

  function setRange(i, key, raw) {
    const list = target.ranges.map((r) => ({ ...r, settings: { ...r.settings } }));
    const r = list[i];
    if (key === 'min_z' || key === 'max_z') {
      const n = num(raw);
      if (n == null || n < 0) return;
      r[key] = n;
      if (r.max_z <= r.min_z) return;
    } else if (raw === '' || raw == null) {
      delete r.settings[key];
    } else {
      const n = val(key, raw);
      if (n == null) return;
      r.settings[key] = n;
    }
    viewer?.act('setRanges', target.src, list);
  }

  function removeRange(i) {
    viewer?.act(
      'setRanges',
      target.src,
      target.ranges.filter((_, j) => j !== i),
    );
  }

  const label = (p) =>
    p.shape === 'text'
      ? `${t('parts.text')} „${p.text}“`
      : p.name || `${t(`parts.${p.kind}`)} · ${t(`parts.${p.shape}`)}`;
  const fils = $derived(Array.from({ length: Math.max(1, filaments) }, (_, i) => i + 1));
  const mixOpts = $derived(Array.from({ length: mixes }, (_, i) => `m${i + 1}`));
  const choose = $derived(filaments > 1 || mixes > 0);
</script>

{#if !target}
  <p class="hint">{t('edit.select_hint')}</p>
{:else}
  <p class="hint">{t('parts.hint')}</p>
  <div class="adds">
    <button
      type="button"
      class="chip"
      disabled={target.parts.length >= MAX_PARTS}
      onclick={() => add('modifier', 'box')}
    >
      {t('parts.add_modifier')}
    </button>
    <button
      type="button"
      class="chip"
      disabled={target.parts.length >= MAX_PARTS}
      onclick={() => add('negative', 'cylinder')}
    >
      {t('parts.add_negative')}
    </button>
    <button type="button" class="chip" disabled={target.parts.length >= MAX_PARTS} onclick={() => add('part', 'text')}>
      {t('parts.add_text')}
    </button>
  </div>
  <button type="button" class="chip" disabled={reinforcing || target.parts.length >= MAX_PARTS} onclick={reinforce}>
    {reinforcing ? t('holes.busy') : t('holes.button')}
  </button>
  <p class="hint">{t('holes.hint')}</p>
  {#if target.parts.length >= MAX_PARTS}<p class="hint">{t('parts.too_many', { n: MAX_PARTS })}</p>{/if}

  {#each target.parts as p, k (k)}
    <div class="card" class:open={open === k}>
      <button type="button" class="head" onclick={() => (open = open === k ? -1 : k)}>
        <span class="dot {p.kind}"></span><span class="name">{label(p)}</span>
      </button>
      {#if open === k}
        {#if p.shape === 'text'}
          <label class="full">
            {t('parts.text_value')}
            <input
              type="text"
              maxlength="40"
              value={p.text}
              onchange={(e) => e.currentTarget.value.trim() && upd(k, { text: e.currentTarget.value.trim() })}
            />
          </label>
          <div class="seg">
            <button type="button" class:on={p.kind === 'part'} onclick={() => textKind(k, 'part')}>
              {t('parts.raised')}
            </button>
            <button type="button" class:on={p.kind === 'negative'} onclick={() => textKind(k, 'negative')}>
              {t('parts.engraved')}
            </button>
          </div>
          <div class="fields">
            <label>
              {t('parts.text_size')}<span class="in">
                <input
                  type="number"
                  inputmode="decimal"
                  min="1"
                  step="0.5"
                  value={fmt(p.size[1])}
                  onchange={(e) => setVec(k, 'size', 1, e.currentTarget.value, 1)}
                /><small>mm</small>
              </span>
            </label>
            <label>
              {t('parts.text_depth')}<span class="in">
                <input
                  type="number"
                  inputmode="decimal"
                  min="0.2"
                  step="0.2"
                  value={fmt(p.size[2])}
                  onchange={(e) => setVec(k, 'size', 2, e.currentTarget.value, 0.2)}
                /><small>mm</small>
              </span>
            </label>
          </div>
        {:else}
          <div class="seg">
            {#each ['box', 'cylinder', 'sphere'] as s (s)}
              <button type="button" class:on={p.shape === s} onclick={() => upd(k, { shape: s })}>
                {t(`parts.${s}`)}
              </button>
            {/each}
          </div>
          <div class="fields three">
            {#each ['x', 'y', 'z'] as ax, i (ax)}
              <label>
                {t(`parts.size_${ax}`)}<span class="in">
                  <input
                    type="number"
                    inputmode="decimal"
                    min="0.2"
                    step="1"
                    value={fmt(p.size[i])}
                    onchange={(e) => setVec(k, 'size', i, e.currentTarget.value, 0.2)}
                  />
                </span>
              </label>
            {/each}
          </div>
        {/if}
        <div class="fields three">
          {#each ['x', 'y', 'z'] as ax, i (ax)}
            <label>
              {t(`parts.off_${ax}`)}<span class="in">
                <input
                  type="number"
                  inputmode="decimal"
                  step="1"
                  value={fmt(p.off[i])}
                  onchange={(e) => setVec(k, 'off', i, e.currentTarget.value)}
                />
              </span>
            </label>
          {/each}
        </div>
        <div class="fields">
          <label>
            {t('parts.rotate')}<span class="in">
              <input
                type="number"
                inputmode="decimal"
                step="15"
                value={fmt(p.rot || 0, 0)}
                onchange={(e) => {
                  const n = num(e.currentTarget.value);
                  if (n != null) upd(k, { rot: n });
                }}
              /><small>°</small>
            </span>
          </label>
          {#if p.kind === 'part'}
            <label>
              {t('parts.filament')}
              <select onchange={(e) => setSetting(k, 'extruder', e.currentTarget.value)}>
                <option value="" selected={!p.settings.extruder}>{t('parts.same_filament')}</option>
                {#each fils as f (f)}<option value={f} selected={Number(p.settings.extruder) === f}>
                    {t('parts.filament_n', { n: f })}
                  </option>{/each}
                {#each mixOpts as m, i (m)}<option value={m} selected={p.settings.extruder === m}>
                    {t('mix.name', { n: i + 1 })}
                  </option>{/each}
              </select>
            </label>
          {/if}
        </div>
        {#if p.kind === 'modifier'}
          <div class="fields">
            <label>
              {t('parts.infill')}<span class="in">
                <input
                  type="number"
                  inputmode="numeric"
                  min="0"
                  max="100"
                  step="5"
                  value={p.settings.sparse_infill_density ?? ''}
                  placeholder={t('parts.default')}
                  onchange={(e) => setSetting(k, 'sparse_infill_density', e.currentTarget.value)}
                /><small>%</small>
              </span>
            </label>
            <label>
              {t('parts.walls')}<span class="in">
                <input
                  type="number"
                  inputmode="numeric"
                  min="1"
                  max="20"
                  step="1"
                  value={p.settings.wall_loops ?? ''}
                  placeholder={t('parts.default')}
                  onchange={(e) => setSetting(k, 'wall_loops', e.currentTarget.value)}
                />
              </span>
            </label>
            <label>
              {t('parts.top')}<span class="in">
                <input
                  type="number"
                  inputmode="numeric"
                  min="0"
                  max="30"
                  step="1"
                  value={p.settings.top_shell_layers ?? ''}
                  placeholder={t('parts.default')}
                  onchange={(e) => setSetting(k, 'top_shell_layers', e.currentTarget.value)}
                />
              </span>
            </label>
            <label>
              {t('parts.bottom')}<span class="in">
                <input
                  type="number"
                  inputmode="numeric"
                  min="0"
                  max="30"
                  step="1"
                  value={p.settings.bottom_shell_layers ?? ''}
                  placeholder={t('parts.default')}
                  onchange={(e) => setSetting(k, 'bottom_shell_layers', e.currentTarget.value)}
                />
              </span>
            </label>
            {#if choose}
              <label>
                {t('parts.filament')}
                <select onchange={(e) => setSetting(k, 'extruder', e.currentTarget.value)}>
                  <option value="" selected={!p.settings.extruder}>{t('parts.same_filament')}</option>
                  {#each fils as f (f)}<option value={f} selected={Number(p.settings.extruder) === f}>
                      {t('parts.filament_n', { n: f })}
                    </option>{/each}
                  {#each mixOpts as m, i (m)}<option value={m} selected={p.settings.extruder === m}>
                      {t('mix.name', { n: i + 1 })}
                    </option>{/each}
                </select>
              </label>
            {/if}
          </div>
        {/if}
        <button type="button" class="link danger" onclick={() => remove(k)}>{t('parts.remove')}</button>
      {/if}
    </div>
  {/each}

  <p class="sub">{t('parts.ranges')}</p>
  <p class="hint">{t('parts.ranges_hint')}</p>
  {#each target.ranges as r, i (i)}
    <div class="card open">
      <div class="fields">
        <label>
          {t('parts.from')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              min="0"
              step="0.5"
              value={fmt(r.min_z)}
              onchange={(e) => setRange(i, 'min_z', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          {t('parts.to')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              min="0"
              step="0.5"
              value={fmt(r.max_z)}
              onchange={(e) => setRange(i, 'max_z', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          {t('parts.layer_height')}<span class="in">
            <input
              type="number"
              inputmode="decimal"
              min="0.04"
              max="0.6"
              step="0.02"
              value={r.settings.layer_height ?? ''}
              placeholder={t('parts.default')}
              onchange={(e) => setRange(i, 'layer_height', e.currentTarget.value)}
            /><small>mm</small>
          </span>
        </label>
        <label>
          {t('parts.infill')}<span class="in">
            <input
              type="number"
              inputmode="numeric"
              min="0"
              max="100"
              step="5"
              value={r.settings.sparse_infill_density ?? ''}
              placeholder={t('parts.default')}
              onchange={(e) => setRange(i, 'sparse_infill_density', e.currentTarget.value)}
            /><small>%</small>
          </span>
        </label>
        {#if choose}
          <label>
            {t('parts.filament')}
            <select onchange={(e) => setRange(i, 'extruder', e.currentTarget.value)}>
              <option value="" selected={!r.settings.extruder}>{t('parts.same_filament')}</option>
              {#each fils as f (f)}<option value={f} selected={Number(r.settings.extruder) === f}>
                  {t('parts.filament_n', { n: f })}
                </option>{/each}
              {#each mixOpts as m, i (m)}<option value={m} selected={r.settings.extruder === m}>
                  {t('mix.name', { n: i + 1 })}
                </option>{/each}
            </select>
          </label>
        {/if}
      </div>
      <button type="button" class="link danger" onclick={() => removeRange(i)}>{t('parts.remove')}</button>
    </div>
  {/each}
  <button
    type="button"
    class="chip"
    disabled={target.ranges.length >= MAX_RANGES || target.height < 1}
    onclick={addRange}
  >
    {t('parts.add_range')}
  </button>
  <AdaptivePanel {viewer} {target} preview={adaptive} />
{/if}

<style>
  .hint {
    margin: 0;
    font-size: 13px;
    color: var(--text-2);
  }
  .sub {
    margin: 6px 0 0;
    font-weight: 600;
    font-size: 15px;
  }
  .adds {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }
  .chip {
    border: 0;
    border-radius: 9px;
    padding: 8px 6px;
    background: var(--fill);
    font-size: 14px;
  }
  .chip:disabled {
    opacity: 0.4;
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: 8px;
    border-radius: 12px;
    background: var(--fill);
    padding: 4px;
  }
  .card.open {
    padding: 8px 10px 10px;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 8px;
    border: 0;
    background: none;
    padding: 6px 6px;
    text-align: left;
    font-size: 14px;
    font-weight: 600;
  }
  .card.open .head {
    padding: 0;
  }
  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .dot {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: 50%;
  }
  .dot.modifier {
    background: #ffcc00;
  }
  .dot.negative {
    background: #ff3b30;
  }
  .dot.part {
    background: #0a84ff;
  }
  .seg {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(0, 1fr));
    grid-auto-flow: column;
    gap: 4px;
    padding: 3px;
    border-radius: 10px;
    background: var(--surface);
  }
  .seg button {
    border: 0;
    border-radius: 8px;
    padding: 6px 4px;
    background: none;
    font-size: 13px;
    color: var(--text-2);
  }
  .seg button.on {
    background: var(--accent);
    color: #fff;
  }
  .fields {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 8px 10px;
  }
  .fields.three {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  label {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 12px;
    color: var(--text-2);
  }
  .full input,
  select {
    height: 34px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--surface);
    font-size: 15px;
    color: var(--text);
    min-width: 0;
  }
  .in {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .in input {
    flex: 1;
    min-width: 0;
    height: 34px;
    padding: 0 8px;
    border: 0;
    border-radius: 9px;
    background: var(--surface);
    text-align: right;
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }
  .in small {
    flex: none;
  }
  .link {
    align-self: flex-start;
    border: 0;
    background: none;
    font-size: 14px;
    padding: 2px 0;
  }
  .danger {
    color: var(--red, #e5484d);
  }
</style>
