const zeroDecimal = new Set(["JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF"]);
const threeDecimal = new Set(["KWD", "BHD", "OMR", "JOD", "TND"]);

export function formatMoney(amountMinor: number, currency: string): string {
  // ICU drops the decimals of some currencies that statements still print, such
  // as PKR, so the digits here match the minor units the importer stores.
  const fractionDigits = zeroDecimal.has(currency) ? 0 : threeDecimal.has(currency) ? 3 : 2;
  const formatter = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  });
  return formatter.format(amountMinor / 10 ** fractionDigits);
}
