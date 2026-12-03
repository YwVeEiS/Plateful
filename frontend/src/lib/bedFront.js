// Marks the front of the build plate in the 3D views: a strip in the accent color along the front edge
// and a label lying flat in front of the plate. Plate centred at the origin, front edge at z = +bed/2
// (G-code Y = 0), which is how ModelView and LayerView place the plate.

export function bedFront(THREE, { bed, accent, text, textColor }) {
  const group = new THREE.Group();
  const h = bed / 2;

  const strip = new THREE.Mesh(
    new THREE.BoxGeometry(bed, 1.3, Math.max(2, bed / 110)),
    new THREE.MeshBasicMaterial({ color: accent || '#0a84ff' }),
  );
  strip.position.set(0, -0.6, h);
  group.add(strip);

  const canvas = document.createElement('canvas');
  canvas.width = 512;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  ctx.font = '700 92px -apple-system, system-ui, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = textColor || '#8e8e93';
  ctx.fillText(text, 256, 68);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  const w = bed * 0.42;
  const label = new THREE.Mesh(
    new THREE.PlaneGeometry(w, w / 4),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false }),
  );
  label.rotation.x = -Math.PI / 2; // lying flat, readable from the front
  label.position.set(0, 0.05, h + w / 8 + bed * 0.015);
  group.add(label);

  group.dispose = () => {
    strip.geometry.dispose();
    strip.material.dispose();
    label.geometry.dispose();
    label.material.dispose();
    tex.dispose();
  };
  return group;
}
