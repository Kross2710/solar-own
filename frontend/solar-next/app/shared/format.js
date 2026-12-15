export const fmtNum = (value,lang="en") => Number.isFinite(value) ? value.toLocaleString(lang==="vi"?"vi-VN":"en-GB", { maximumFractionDigits: 1 }) : "—";
export function fmtMoney(value, lang, currency="VND") {
  if (!Number.isFinite(value)) return "—";
  if (lang === undefined) return value.toLocaleString("vi-VN") + " đ";
  if (lang === "vi") return value.toLocaleString("vi-VN",{style:"currency",currency,maximumFractionDigits:0});
  // #11: show the currency code in English so "VND 1,234" is unambiguous.
  return value.toLocaleString("en-GB",{style:"currency",currency,maximumFractionDigits:0,currencyDisplay:"code"});
}
export const parseDateMonth = (date,lang="en") => new Date(date + "T00:00:00Z").toLocaleDateString(lang==="vi"?"vi-VN":"en-GB", { day:"numeric", month:"short", timeZone:"UTC" });
