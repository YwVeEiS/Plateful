<script>
  // Rahmen für Einrichtung, Anmeldung, Einladung: zentriert, App-Icon oben.
  let { title = '', text = '', icon = true, children, footer } = $props();
</script>

<div class="shell">
  <div class="box">
    {#if icon}<img class="logo" src="icon.svg" alt="Plateful" width="72" height="72" />{/if}
    {#if title}<h1 class="large-title">{title}</h1>{/if}
    {#if text}<p class="lead">{text}</p>{/if}
    <div class="content">{@render children?.()}</div>
  </div>
  {#if footer}<div class="foot">{@render footer()}</div>{/if}
</div>

<style>
  .shell {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: calc(32px + var(--safe-top)) 24px calc(24px + var(--safe-bottom));
  }
  .box {
    width: 100%;
    max-width: 400px;
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
  }
  .logo {
    border-radius: 18px;
    box-shadow: 0 8px 24px color-mix(in srgb, #0a6cff 30%, transparent);
    margin-bottom: 24px;
  }
  .lead {
    margin-top: 10px;
    color: var(--text-2);
    font-size: 17px;
  }
  .content {
    width: 100%;
    margin-top: 32px;
    text-align: left;
  }
  .foot {
    margin-top: 24px;
    text-align: center;
  }
</style>
