export const fmtNum = (value,lang="en") => Number.isFinite(value) ? value.toLocaleString(lang==="vi"?"vi-VN":"en-GB", { maximumFractionDigits: 1 }) : "—";
export function fmtMoney(value, lang, currency="VND") {
  if (!Number.isFinite(value)) return "—";
  if (lang === undefined) return value.toLocaleString("vi-VN") + " đ";
  if (lang === "vi") return value.toLocaleString("vi-VN",{style:"currency",currency,maximumFractionDigits:0});
  // #11: show the currency code in English so "VND 1,234" is unambiguous.
  return value.toLocaleString("en-GB",{style:"currency",currency,maximumFractionDigits:0,currencyDisplay:"code"});
}
export const parseDateMonth = (date,lang="en") => new Date(date + "T00:00:00Z").toLocaleDateString(lang==="vi"?"vi-VN":"en-GB", { day:"numeric", month:"short", timeZone:"UTC" });
export const fmtBytes = (value) => {
  if (!Number.isFinite(value)) return "—";
  const units = ["B","KB","MB","GB","TB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
  return `${size.toLocaleString("en-GB",{ maximumFractionDigits: 1 })} ${units[unit]}`;
};
export const fmtUptime = (seconds) => {
  if (!Number.isFinite(seconds)) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
};
