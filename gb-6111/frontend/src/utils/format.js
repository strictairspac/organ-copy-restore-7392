const date = new Intl.DateTimeFormat("zh-CN", {dateStyle: "short", timeStyle: "short"});

export function time(seconds) {
  return seconds ? date.format(new Date(seconds * 1000)) : "—";
}

export function cell(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  if (typeof value === "boolean") return value ? "是" : "否";
  return String(value);
}

const BYTE_UNITS = ["B", "KB", "MB"];

export function bytes(count) {
  if (count === null || count === undefined) return "—";
  let value = Number(count);
  let unit = 0;
  while (value >= 1024 && unit < BYTE_UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(1)} ${BYTE_UNITS[unit]}`;
}

export async function download(response, filename) {
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
