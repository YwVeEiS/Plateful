// Adaptives Bettraster (Klipper-Drucker mit BED_MESH_CALIBRATE im Start-G-Code, backend/app/engine/bedmesh.py).
export default {
  printers: {
    adaptive_mesh: 'Nur Druckbereich vermessen',
    adaptive_mesh_hint:
      'Vor dem Druck tastet der Drucker nur die Stelle ab, an der die erste Schicht liegt, statt des ganzen Betts. Das geht schneller. Gilt für Drucke, die danach geslict werden.',
  },
};
