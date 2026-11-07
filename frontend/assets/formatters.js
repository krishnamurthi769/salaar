/**
 * SALAAR Central India-First Localisation & Semantic Formatting Engine.
 * Default Locale: en-IN | Default Currency: INR (₹)
 *
 * Provides resilient formatters for currency, percentages, Indian number grouping,
 * semantic data types, and dates.
 */

/**
 * Format a number using Indian grouping: 12,34,567
 */
export function formatNumberIndian(value, decimals = 0) {
  if (value === null || value === undefined || isNaN(value)) return "0";
  const num = Number(value);
  const isNegative = num < 0;
  const abs = Math.abs(num);

  const fixed = decimals > 0 ? abs.toFixed(decimals) : String(Math.round(abs));
  const [intPart, decPart] = fixed.split(".");

  let formattedInt = "";
  if (intPart.length <= 3) {
    formattedInt = intPart;
  } else {
    const lastThree = intPart.slice(-3);
    const otherNumbers = intPart.slice(0, -3);
    const formattedOther = otherNumbers.replace(/\B(?=(\d{2})+(?!\d))/g, ",");
    formattedInt = `${formattedOther},${lastThree}`;
  }

  const result = decPart ? `${formattedInt}.${decPart}` : formattedInt;
  return isNegative ? `-${result}` : result;
}

/**
 * Format currency with Indian numbers and symbol (default ₹).
 * Supports compact mode: ₹1.5 lakh, ₹1 crore.
 */
export function formatCurrency(value, currency = "INR", { decimals = 2, compact = false } = {}) {
  if (value === null || value === undefined || value === "") return "—";
  const valStr = String(value).trim();

  let curr = (currency || "INR").toUpperCase();
  let symbol = "₹";
  if (curr === "USD" || valStr.startsWith("$")) { symbol = "$"; curr = "USD"; }
  else if (curr === "EUR" || valStr.startsWith("€")) { symbol = "€"; curr = "EUR"; }
  else if (curr === "GBP" || valStr.startsWith("£")) { symbol = "£"; curr = "GBP"; }

  for (const suffix of ["crore", "cr", "lakh", "lac", "k"]) {
    if (valStr.toLowerCase().endsWith(suffix)) {
      const cleanNum = valStr.replace(/[$₹€£, ]/g, "").trim();
      return `${symbol}${cleanNum}`;
    }
  }

  const cleanStr = valStr.replace(/[$₹€£, ]/g, "").trim();
  const num = Number(cleanStr);
  if (isNaN(num)) return valStr;

  const isNegative = num < 0;
  const abs = Math.abs(num);

  if (compact && symbol === "₹") {
    if (abs >= 10000000) {
      const cr = (abs / 10000000).toFixed(2).replace(/\.?0+$/, "");
      return `${isNegative ? "-" : ""}${symbol}${cr} crore`;
    }
    if (abs >= 100000) {
      const lk = (abs / 100000).toFixed(2).replace(/\.?0+$/, "");
      return `${isNegative ? "-" : ""}${symbol}${lk} lakh`;
    }
    if (abs >= 1000) {
      const k = (abs / 1000).toFixed(1).replace(/\.?0+$/, "");
      return `${isNegative ? "-" : ""}${symbol}${k}k`;
    }
  }

  const effectiveDecimals = (abs % 1 === 0 && abs >= 1) ? 0 : decimals;
  const numStr = (curr === "USD" || curr === "EUR" || curr === "GBP")
    ? abs.toLocaleString("en-US", { minimumFractionDigits: effectiveDecimals, maximumFractionDigits: effectiveDecimals })
    : formatNumberIndian(abs, effectiveDecimals);
  return `${isNegative ? "-" : ""}${symbol}${numStr}`;
}

/**
 * Format percentage values. Auto-scales fractions (e.g. 0.30 -> 30%).
 * Guarantees that values already containing "%" (e.g. "0.30%") are NEVER scaled by 100.
 */
export function formatPercentage(value, decimals = 1, isFraction = null) {
  if (value === null || value === undefined || value === "") return "0%";
  const rawStr = String(value).trim();
  const hasPercent = rawStr.includes("%");

  const clean = rawStr.replace(/[$₹%, ]/g, "").trim();
  const num = Number(clean);
  if (isNaN(num)) return `${value}%`;

  let treatAsFraction = false;
  if (hasPercent) {
    treatAsFraction = false; // Already percentage-scaled! (e.g. 0.30% remains 0.30%)
  } else if (isFraction !== null) {
    treatAsFraction = isFraction;
  } else {
    treatAsFraction = Math.abs(num) > 0 && Math.abs(num) <= 1.0;
  }

  const pct = treatAsFraction ? num * 100 : num;
  let fixed = pct.toFixed(decimals).replace(/\.0+$/, "");
  if (hasPercent && clean.includes(".")) {
    const origDecimals = clean.split(".")[1].length;
    fixed = pct.toFixed(origDecimals);
  }
  return `${fixed}%`;
}

/**
 * Format date to Indian standard: DD MMM YYYY (e.g. 5 Nov 2026).
 */
export function formatDateIndian(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (isNaN(date.getTime())) return String(value);
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/**
 * Universal Semantic Formatter.
 * Takes semanticType ('currency', 'percentage', 'ratio', 'probability', 'duration',
 * 'quantity', 'decimal', 'integer', 'general') and produces mathematically verified displays.
 */
export function formatSemanticValue(value, { semanticType = "general", unit = "", currency = "INR", compact = false, decimals = null } = {}) {
  if (value === null || value === undefined || value === "") return "—";

  const valStr = String(value).trim();
  const st = (semanticType || "general").toLowerCase().trim();
  const u = (unit || "").toLowerCase().trim();

  // 1. Explicit Percentage takes priority over rogue currency leaks (e.g. "$0.30" -> 30%)
  if (st === "percentage" || (st === "general" && valStr.endsWith("%")) || u === "%" || u === "percent" || u === "percentage") {
    const dec = decimals !== null ? decimals : 1;
    return formatPercentage(value, dec);
  }

  // 2. Currency
  if (st === "currency" || valStr.startsWith("$") || valStr.startsWith("₹") || valStr.startsWith("€") || valStr.startsWith("£") || u === "inr" || u === "rupees" || u === "rs" || u === "usd" || u === "dollars") {
    // Intercept Western dollar leakage on fractional ratios (e.g. "$0.30" -> 30%) in India-first context
    if (valStr.startsWith("$") && !u.includes("usd") && !u.includes("dollar") && (currency === "INR" || !currency)) {
      const cleanNum = Number(valStr.replace(/[$, ]/g, ""));
      if (!isNaN(cleanNum) && cleanNum > 0 && cleanNum <= 1.0) {
        return formatPercentage(cleanNum, decimals !== null ? decimals : 1);
      }
    }
    const isUsd = valStr.startsWith("$") || u === "usd" || u === "dollars";
    const dec = decimals !== null ? decimals : 2;
    return formatCurrency(value, isUsd ? "USD" : currency, { decimals: dec, compact });
  }

  // 3. Ratio
  if (st === "ratio" || valStr.toLowerCase().endsWith("ratio") || u === "ratio") {
    const clean = valStr.toLowerCase().replace("ratio", "").trim();
    const num = Number(clean);
    if (!isNaN(num)) {
      const dec = decimals !== null ? decimals : 2;
      return `${num.toFixed(dec)} ratio`;
    }
    return valStr;
  }

  // 4. Probability
  if (st === "probability" || valStr.toLowerCase().endsWith("probability") || u === "probability") {
    const clean = valStr.toLowerCase().replace("probability", "").strip();
    const num = Number(clean);
    if (!isNaN(num)) {
      const dec = decimals !== null ? decimals : 2;
      return `${num.toFixed(dec)} probability`;
    }
    return valStr;
  }

  // 5. Duration
  if (st === "duration" || ["months", "month", "days", "day", "hours", "s", "weeks", "years"].some(dur => valStr.toLowerCase().endsWith(dur)) || ["months", "month", "days", "day", "hours", "s", "weeks", "years"].includes(u)) {
    return valStr;
  }

  // 6. Lakh / Crore quantity (non-currency)
  for (const suffix of ["crore", "lakh"]) {
    if (valStr.toLowerCase().endsWith(suffix)) return valStr;
  }

  // 7. General number fallback — NEVER convert 0..1 to percentage!
  const n = Number(valStr.replace(/,/g, ""));
  if (!isNaN(n)) {
    const dec = decimals !== null ? decimals : (Math.abs(n) < 1 ? 2 : (n % 1 === 0 ? 0 : 2));
    const formatted = formatNumberIndian(n, dec);
    return unit ? `${formatted} ${unit}` : formatted;
  }

  return valStr;
}
