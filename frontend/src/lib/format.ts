export const money = (value: unknown) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2, minimumFractionDigits: 0 })
    .format(Number(value ?? 0));

export const day = (value?: string | null) =>
  value ? new Date(value.slice(0, 10) + "T00:00:00").toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";

// SQLite returns timestamps without an offset; they are stored in UTC.
const utc = (value: string) => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : value + "Z");
export const clock = (value?: string | null) =>
  value ? utc(value).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) : "—";
export const stamp = (value?: string | null) =>
  value ? utc(value).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

export const words = (value: string) => value.replaceAll("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
