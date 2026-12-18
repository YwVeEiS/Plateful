// Anycubic in LAN Mode (Kobra S1 / S1 Max and family), experimental.
export default {
  anycubic: {
    experimental:
      'Anycubic in LAN Mode is experimental: Plateful has not been tested on a real printer for it yet. Feedback helps a lot.',
    lan_note:
      'LAN Mode must be on at the printer (Settings → Network → LAN Mode). The printer then no longer shows up in the Anycubic cloud and app.',
    rinkhals: 'Rinkhals firmware',
    rinkhals_hint: 'Only if the printer runs Rinkhals: Plateful then connects over Moonraker instead of LAN Mode.',
    connect_text:
      'Plateful connects over the printer’s LAN Mode; there is nothing to enter. This connection is still experimental.',
    lan_text: 'The printer is not in LAN Mode yet. To turn it on:',
    lan_1: 'On the printer: Settings → Network.',
    lan_2: 'Turn on “LAN Mode” and confirm.',
    lan_3: 'Note: the printer then disappears from the Anycubic cloud and app. The same switch turns it back.',
  },
  errors: {
    lan_mode_off: 'LAN Mode is off on the printer (Settings → Network → LAN Mode).',
    printer_not_supported: 'This printer does not offer the LAN sign-in. Is its firmware up to date?',
    mapping_external_mixed: 'The external spool can’t be mixed with the ACE in one print.',
    not_while_idle: 'The printer only takes this while it prints.',
  },
};
