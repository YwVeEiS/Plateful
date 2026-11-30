<script>
  // Gruppierte Liste wie in den iOS-Einstellungen: Überschrift, Karte mit Zeilen, Fußnote.
  let { header = '', footer = '', children } = $props();
</script>

<section class="group">
  {#if header}<h2 class="header">{header}</h2>{/if}
  <div class="card">{@render children?.()}</div>
  {#if footer}<p class="footer">{footer}</p>{/if}
</section>

<style>
  .group {
    margin: 0 0 28px;
  }
  .header {
    font-family: var(--font);
    font-size: 13px;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    color: var(--text-2);
    margin: 0 16px 7px;
  }
  .card {
    background: var(--surface);
    border-radius: var(--r);
    box-shadow: var(--shadow-sm);
    overflow: hidden;
  }
  .footer {
    font-size: 13px;
    color: var(--text-2);
    margin: 7px 16px 0;
  }
</style>
