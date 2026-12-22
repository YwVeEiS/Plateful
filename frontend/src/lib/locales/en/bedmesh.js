// Adaptive bed mesh (Klipper printers with BED_MESH_CALIBRATE in the start G-code, backend/app/engine/bedmesh.py).
export default {
  printers: {
    adaptive_mesh: 'Only probe the print area',
    adaptive_mesh_hint:
      'Before printing, the printer only probes where the first layer goes instead of the whole bed. That is quicker. Applies to prints sliced from now on.',
  },
};
