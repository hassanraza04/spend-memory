export function formatMoney(amountMinor: number, currency: string): string {
  // ICU currently marks PKR as a zero-decimal currency even though statements
  // and the local data model both use paisa minor units.
  const fractionDigits = currency === "PKR" ? 2 : new Intl.NumberFormat(undefined, { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 0;
  const formatter = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  });
  return formatter.format(amountMinor / 10 ** fractionDigits);
}
