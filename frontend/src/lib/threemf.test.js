import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { zipSync, strToU8 } from 'three/examples/jsm/libs/fflate.module.js';
import { read3mf, parse3mf } from './threemf.js';

// Bambu/Orca layout: build items in 3D/3dmodel.model, meshes in 3D/Objects/*.model
const NS =
  'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" ' +
  'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"';
const tet = (extra = '') => `<mesh><vertices>
  <vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>
  <vertex y="10" x="0" z="0"/><vertex x="0" y="0" z="10"/>
</vertices><triangles>
  <triangle v1="0" v2="2" v3="1"/>
  <triangle v1="0" v2="1" v3="3" ${extra}/>
  <triangle v3="3" v1="1" v2="2"/>
  <triangle v1="2" v2="0" v3="3"/>
</triangles></mesh>`;

function project() {
  const main = `<?xml version="1.0"?><model unit="millimeter" ${NS}><resources>
    <object id="2" type="model"><components>
      <component p:path="/3D/Objects/a.model" objectid="1" transform="1 0 0 0 1 0 0 0 1 5 0 0"/>
    </components></object>
    <object id="4" type="model"><components>
      <component p:path="/3D/Objects/b.model" objectid="1"/>
    </components></object>
  </resources><build>
    <item objectid="2" transform="1 0 0 0 1 0 0 0 1 100 100 0"/>
    <item objectid="4" transform="1 0 0 0 1 0 0 0 1 50 50 0"/>
  </build></model>`;
  const a = `<?xml version="1.0"?><model ${NS}><resources><object id="1" type="model">${tet('paint_color="8"')}</object></resources></model>`;
  const b = `<?xml version="1.0"?><model ${NS}><resources><object id="1" type="model">${tet()}</object></resources></model>`;
  const settings = `<?xml version="1.0"?><config>
    <object id="2"><metadata key="name" value="A"/><metadata key="extruder" value="2"/>
      <part id="1"><metadata key="extruder" value="4"/></part></object>
    <object id="4"><part id="1"><metadata key="extruder" value="3"/></part></object>
  </config>`;
  return zipSync({
    '3D/3dmodel.model': strToU8(main),
    '3D/Objects/a.model': strToU8(a),
    '3D/Objects/b.model': strToU8(b),
    'Metadata/model_settings.config': strToU8(settings),
  });
}

test('reads items, components, extruders and painting', () => {
  const d = read3mf(project());
  assert.equal(d.items.length, 2);
  const [a, b] = d.items;
  assert.equal(a.extruder, 2); // the object's own value, not its part's
  assert.equal(b.extruder, 1);
  assert.deepEqual(a.m.slice(9), [100, 100, 0]);
  assert.deepEqual(a.children[0].m.slice(9), [5, 0, 0]);
  const mesh = d.meshes.get(a.children[0].node.mesh);
  assert.equal(mesh.pos.length, 4 * 9);
  // attribute order doesn't matter (vertex 2 has y before x, triangle 3 has v3 first)
  assert.deepEqual([...mesh.pos.slice(18, 27)], [10, 0, 0, 0, 10, 0, 0, 0, 10]);
  // face normal of the bottom triangle points down
  assert.deepEqual([...mesh.nor.slice(0, 3)], [0, 0, -1]);
  assert.equal(mesh.paint.color[1], 2); // "8" = state 2
  assert.equal(d.meshes.get(b.children[0].node.mesh).paint, null);
});

test('only the wanted items are read, the others stay empty', () => {
  const d = read3mf(project(), { items: [1] });
  assert.equal(d.items[0], null);
  assert.equal([...d.meshes.values()].filter(Boolean).length, 1);
  const root = parse3mf(THREE, project(), () => new THREE.MeshBasicMaterial(), { items: [1] });
  assert.equal(root.children.length, 2);
  assert.equal(root.children[0].children.length, 0);
  let meshes = 0;
  root.traverse((o) => o.isMesh && meshes++);
  assert.equal(meshes, 1);
});

test('Three.js objects: transforms, paint and key on the geometry', () => {
  const root = parse3mf(THREE, project(), (e) => new THREE.MeshBasicMaterial({ name: String(e) }));
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root.children[0]);
  assert.deepEqual([box.min.x, box.min.y, box.max.z], [105, 100, 10]);
  const mesh = root.children[0].children[0].children[0];
  assert.equal(mesh.material.name, '2');
  assert.equal(mesh.geometry.userData.key, '3D/Objects/a.model#1');
  assert.ok(mesh.geometry.userData.paint);
});

test('without a model it fails (the Three.js loader takes over)', () => {
  assert.throws(() => read3mf(zipSync({ 'x.txt': strToU8('x') })), /without a model/);
});
