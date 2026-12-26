// Amounts for statistics and costs: filament weight and money.

export function grams(g) {
  if (g == null) return '';
  return g >= 1000 ? `${(g / 1000).toFixed(2).replace('.', ',')} kg` : `${Math.round(g)} g`;
}

export function money(v, currency = 'EUR') {
  if (v == null) return '';
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency: currency || 'EUR' }).format(v);
  } catch {
    return `${v.toFixed(2)} ${currency}`;
  }
}
