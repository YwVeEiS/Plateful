// QIDI Box (QIDI Plus4, Q2, Max4), experimental.
export default {
  qidi: {
    experimental:
      'The QIDI Box is experimental: Plateful has not been tested on a real printer for it yet. Feedback helps a lot.',
    mapping_note:
      'When a print starts, Plateful tells the printer which slot each filament comes from. The printer keeps this assignment, also for later prints from its screen, until it is changed again.',
    max4_note:
      'Plateful has no printer profile for the QIDI Max4 yet. Get one from a current OrcaSlicer or QIDI Studio and upload it under More → Profiles.',
    lanes_box: 'Plateful reads the slots of the QIDI Box itself.',
  },
  errors: {
    box_too_many_filaments: 'The QIDI Box takes at most {max} filaments in one print.',
  },
};
