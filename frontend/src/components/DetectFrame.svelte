<script>
  // Camera frame of a failure detection hit with the boxes the ML API saw
  // (boxes: [{conf, box: [center x, center y, width, height]}] in pixels of the frame).
  let { src, boxes = [], alt = '' } = $props();
  let size = $state(null); // natural size [w, h]

  const rects = $derived(
    boxes.map((b) => {
      const [cx, cy, w, h] = b.box;
      return { x: cx - w / 2, y: cy - h / 2, w, h };
    }),
  );
</script>

<div class="pic">
  <img
    {src}
    {alt}
    loading="lazy"
    onload={(e) => (size = [e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])}
  />
  {#if size?.[0] && size?.[1]}
    <svg viewBox={`0 0 ${size[0]} ${size[1]}`} preserveAspectRatio="none" aria-hidden="true">
      {#each rects as r, i (i)}
        <rect x={r.x} y={r.y} width={r.w} height={r.h} vector-effect="non-scaling-stroke" />
      {/each}
    </svg>
  {/if}
</div>

<style>
  .pic {
    position: relative;
    background: #000;
    line-height: 0;
  }
  img {
    display: block;
    width: 100%;
    height: auto;
  }
  svg {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }
  rect {
    fill: none;
    stroke: var(--danger);
    stroke-width: 2.5;
  }
</style>
