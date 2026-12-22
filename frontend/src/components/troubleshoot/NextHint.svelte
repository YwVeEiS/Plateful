<script>
  // Print page: the suggestion from "Something went wrong" for the next print of this model (files.prefs.next).
  // Hands it to the page once it is ready (onapply), shows what it changes and can undo it (onundo).
  // Fit (K2): if the printer has a measured clearance for the material, offers "Use for this model"; only on that
  // tap it becomes such a suggestion (xy_hole_compensation, POST /calibrations/fits/apply). Never automatic.
  import Icon from '../Icon.svelte';
  import { t, i18n, errorText } from '../../lib/i18n.svelte.js';
  import { get, del, post } from '../../lib/api.js';
  import { toast } from '../../lib/ui.svelte.js';
  import { changeText } from '../../lib/troubleshoot.js';

  let { fileId, ready = false, onapply, onundo, printerId = null, material = null, hole = null } = $props();

  let next = $state(null);
  let loaded = null;
  $effect(() => {
    if (!ready || !fileId || loaded === fileId) return;
    loaded = fileId;
    get(`/files/${fileId}/prefs`)
      .then((r) => {
        if (r.next && loaded === fileId) {
          next = r.next;
          onapply?.(r.next);
        }
      })
      .catch(() => null);
  });

  // measured clearances of the printer (per material)
  let fits = $state([]);
  let fitsFor = null;
  let taking = $state(false);
  $effect(() => {
    if (!printerId || fitsFor === printerId) return;
    fitsFor = printerId;
    get(`/calibrations/fits?printer_id=${printerId}`)
      .then((r) => fitsFor === printerId && (fits = r.fits ?? []))
      .catch(() => (fits = []));
  });
  const base = (m) =>
    String(m ?? '')
      .toUpperCase()
      .split(/[-\s]/)[0];
  const fit = $derived.by(() => {
    if (!material) return null;
    const own = fits.filter((f) => f.printer_id === printerId);
    return (
      own.find((f) => f.material === String(material).toUpperCase()) ??
      own.find((f) => f.material === base(material)) ??
      null
    );
  });
  const offerFit = $derived(
    ready &&
      !!fit &&
      !(next?.items ?? []).some((it) => it.field === 'xy_hole_compensation') &&
      Number(hole ?? 0) !== fit.clearance,
  );

  async function takeFit() {
    taking = true;
    try {
      const r = await post('/calibrations/fits/apply', {
        file_id: fileId,
        printer_id: printerId,
        material,
        before: Number(hole ?? 0),
      });
      if (next) onundo?.(next); // the page goes back to its own values, then takes the whole suggestion again
      next = r.next;
      onapply?.(r.next);
      toast(t('calib.fit_taken'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    } finally {
      taking = false;
    }
  }

  const onlyFit = $derived(
    (next?.items ?? []).length > 0 && next.items.every((it) => it.field === 'xy_hole_compensation'),
  );
  const fmt = (v) =>
    new Intl.NumberFormat(i18n.lang === 'de' ? 'de-DE' : 'en-GB', { maximumFractionDigits: 3 }).format(v);
  const lines = $derived((next?.items || []).map((it) => changeText(t, it, fmt)));

  async function undo() {
    try {
      await del(`/files/${fileId}/prefs/next`);
      onundo?.(next);
      next = null;
      toast(t('trouble.hint_undone'));
    } catch (e) {
      toast(errorText(e), { kind: 'error' });
    }
  }
</script>

{#if next}
  <div class="next" role="status">
    <Icon name="bulb" size={16} stroke={2} />
    <div>
      <strong>{t(onlyFit ? 'calib.fit_hint_title' : 'trouble.hint_title')}</strong>
      {#each lines as l, i (i)}<small>{l}</small>{/each}
      <button type="button" class="link" onclick={undo}>{t('trouble.hint_undo')}</button>
    </div>
  </div>
{/if}
{#if offerFit}
  <div class="next fit" role="status">
    <Icon name="bulb" size={16} stroke={2} />
    <div>
      <strong>{t('calib.fit_offer', { v: fmt(fit.clearance), material: fit.material })}</strong>
      <small>{t('calib.fit_offer_text')}</small>
      <button type="button" class="link" disabled={taking} onclick={takeFit}>{t('calib.fit_take')}</button>
    </div>
  </div>
{/if}

<style>
  .next {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    padding: 10px 12px;
    border-radius: var(--r);
    background: var(--accent-soft);
    color: var(--text);
    font-size: 14px;
  }
  .next :global(svg) {
    flex: none;
    margin-top: 2px;
    color: var(--accent);
  }
  .next > div {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    min-width: 0;
  }
  small {
    color: var(--text-2);
    overflow-wrap: anywhere;
  }
  .next.fit {
    background: var(--fill);
  }
  .link:disabled {
    opacity: 0.5;
  }
  .link {
    margin-top: 2px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
  }
</style>
