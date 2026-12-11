const format = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

export function formatKst(value: string | number | Date | null | undefined, { seconds = false } = {}): string {
  if (value == null || value === "") return "";
  const date = value instanceof Date ? value : new Date(typeof value === "number" && Math.abs(value) < 1e12 ? value * 1000 : value);
  if (Number.isNaN(date.getTime())) return "";
  const { year, month, day, hour, minute, second } = Object.fromEntries(format.formatToParts(date).map(part => [part.type, part.value]));
  return `${year}-${month}-${day} ${hour}:${minute}${seconds ? `:${second}` : ""} KST`;
}
