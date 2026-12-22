// Stromkosten (Statistik, Druckseite, Einstellungen). Strom ist geschätzt: Leistung × Druckzeit × Preis.
export default {
  stats: {
    cost_total: 'Kosten',
    cost_split: '{filament} Filament + {power} Strom',
    energy: 'Strom',
    kwh: '{kwh} kWh',
    per_month_cost: 'Kosten pro Monat',
    legend_filament: 'Filament',
    legend_power: 'Strom',
    printer_line: '{rate} geklappt · Ø {avg} je Druck · {kwh}',
    power_estimated:
      'Strom geschätzt: Leistung des Druckers × Druckzeit × {price} je kWh. Ändert sich Preis oder Leistung, rechnet die Statistik alles neu.',
  },
  print: {
    cost_total: '≈ {total} ({filament} Filament + {power} Strom)',
  },
  instance: {
    power_header: 'Strom',
    price_per_kwh: 'Strompreis je kWh',
    power_footer:
      'Für die geschätzten Stromkosten in der Statistik und auf der Druckseite. Die Leistung stellst du je Drucker ein.',
  },
  printers: {
    power_w: 'Leistung beim Drucken (W)',
    power_hint: 'Ca. {w} W für dieses Modell. Leer lassen für den Vorgabewert.',
  },
};
