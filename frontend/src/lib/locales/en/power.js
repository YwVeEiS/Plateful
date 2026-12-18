// Electricity cost (statistics, print page, settings). Electricity is estimated: power × print time × price.
export default {
  stats: {
    cost_total: 'Cost',
    cost_split: '{filament} filament + {power} electricity',
    energy: 'Electricity',
    kwh: '{kwh} kWh',
    per_month_cost: 'Cost per month',
    legend_filament: 'Filament',
    legend_power: 'Electricity',
    printer_line: '{rate} succeeded · avg {avg} per print · {kwh}',
    power_estimated:
      'Electricity is estimated: printer power × print time × {price} per kWh. When price or power change, the statistics recalculate everything.',
  },
  print: {
    cost_total: '≈ {total} ({filament} filament + {power} electricity)',
  },
  instance: {
    power_header: 'Electricity',
    price_per_kwh: 'Electricity price per kWh',
    power_footer:
      'For the estimated electricity cost in the statistics and on the print page. Set the power per printer.',
  },
  printers: {
    power_w: 'Power while printing (W)',
    power_hint: 'About {w} W for this model. Leave empty for the default.',
  },
};
