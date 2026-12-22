<script>
  // A file or model name that stays calm however long it is (instead of wrapping over many lines):
  // - lines (default 2): at most that many lines, then cut with …; lines break after _ - . (lib/names.js)
  // - lines = 1: cut in the middle, so the ending and the version stay visible ("Super_Long…_4colors.3mf");
  //   keep: characters kept before the ending; if even that does not fit, only the ending stays.
  //   middle = false: one line cut at the end (names without ending or version, e.g. printers)
  // The full name is in the tooltip; a tap or click on a cut name shows it whole, the next one cuts it
  // again (expand = false: never, e.g. in the narrow page bar). Inside a link or button the tap belongs
  // to that: there only the tooltip shows the full name.
  // No marquee on purpose: moving text draws the eye, needs hover (phones have none) and has to stop for
  // prefers-reduced-motion anyway; cutting plus tapping is quieter and works everywhere.
  import { nameParts, splitTail } from '../lib/names.js';

  let { name = '', lines = 2, keep = 8, middle: cutMiddle = true, expand = true, class: cls = '' } = $props();

  let el = $state();
  let cut = $state(false);
  let open = $state(false);
  let nested = $state(false);
  let tight = $state(0); // width at which the tail did not fit: then only the ending stays
  const middle = $derived(lines === 1); // one line: head (cut with …) + tail (kept)
  const halves = $derived(cutMiddle ? splitTail(name, tight ? 0 : keep) : [String(name ?? ''), '']);
  const parts = $derived(nameParts(name));
  const toggle = $derived(expand && !nested && (cut || open));

  $effect.pre(() => {
    void name;
    tight = 0;
  });

  function measure() {
    if (!el || open) return;
    const box = middle ? el.firstElementChild : el;
    cut = !!box && (middle ? box.scrollWidth > box.clientWidth + 1 : box.scrollHeight > box.clientHeight + 1);
    if (!middle) return;
    const tail = el.querySelector('.tail');
    if (!tight && tail && tail.scrollWidth > tail.clientWidth + 1) tight = el.clientWidth;
    else if (tight && el.clientWidth > tight + 40) tight = 0; // much wider again: try the longer tail
  }

  $effect(() => {
    (void name, lines, open, tight);
    if (!el) return;
    nested = !!el.parentElement?.closest('a, button, label, summary, [role="button"]');
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    return () => ro.disconnect();
  });

  function flip(e) {
    if (!toggle) return;
    e.preventDefault();
    e.stopPropagation();
    open = !open;
  }
  function onkeydown(e) {
    if (e.key === 'Enter' || e.key === ' ') flip(e);
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_static_element_interactions -->
<span
  bind:this={el}
  class="name {cls}"
  class:clamp={!middle && !open}
  class:middle={middle && !open}
  class:open
  class:toggle
  style:--lines={lines}
  data-lines={lines}
  title={name}
  role={toggle ? 'button' : undefined}
  tabindex={toggle ? 0 : undefined}
  aria-expanded={toggle ? open : undefined}
  onclick={flip}
  onkeydown={toggle ? onkeydown : undefined}
>
  {#if middle && !open}
    <span class="head">{halves[0]}</span>{#if halves[1]}<span class="tail">{halves[1]}</span>{/if}
  {:else}
    {#each parts as p, i (i)}{p}<wbr />{/each}
  {/if}
</span>

<style>
  .name {
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
  }
  .clamp {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: var(--lines);
    line-clamp: var(--lines);
    overflow: hidden;
  }
  .middle {
    display: flex;
    /* pre, not nowrap: a cut right after a space ("Druckbett |reinigen") keeps the space at the end of the head */
    white-space: pre;
  }
  .head {
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* the end stays whole; only in very narrow boxes (plate chips) it is cut too, never wider than the box */
  .tail {
    flex: none;
    max-width: 65%;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .open {
    display: block;
  }
  .toggle {
    cursor: pointer;
  }
  .toggle:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: 4px;
  }
</style>
