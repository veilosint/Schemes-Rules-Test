// src/lib/formatDate.ts
// One output format for every date: "Mar 5, 2021". Missing parts are simply left out: "Mar 2021", "Mar 5", "Mar", "2021".
// Everything is read and printed in UTC so a date never shifts by a day for the viewer's timezone.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_LOOKUP: Record<string, number> = {};
["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
  .forEach((m, i) => { MONTH_LOOKUP[m] = i; MONTH_LOOKUP[m.slice(0, 3)] = i; });
MONTH_LOOKUP["sept"] = 8;

const MIN_YEAR = 1900;
const MAX_YEAR = 2100;
const inYears = (y: number) => y >= MIN_YEAR && y <= MAX_YEAR;
const full = (y: number, m: number, d: number) => `${MONTHS[m]} ${d}, ${y}`;

function fromEpoch(n: number): string | null {
  // seconds / milliseconds / microseconds, by magnitude. Anything else is not a date (a follower count, an ID...).
  let ms: number;
  if (n >= 1e8 && n < 4.2e9) ms = n * 1000;            // seconds   (1973 .. 2099)
  else if (n >= 1e11 && n < 4.2e12) ms = n;            // milliseconds
  else if (n >= 1e14 && n < 4.2e15) ms = n / 1000;     // microseconds
  else return null;
  const d = new Date(ms);
  if (isNaN(d.getTime()) || !inYears(d.getUTCFullYear())) return null;
  return full(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
}

/** Returns "Mar 5, 2021" (or "Mar 2021" / "2021" for partial dates), or null when the value is not clearly a date. */
export function formatDate(value: unknown): string | null {
  if (value === null || value === undefined || typeof value === "boolean") return null;

  if (typeof value === "number") return Number.isFinite(value) ? fromEpoch(value) : null;
  if (value instanceof Date) return isNaN(value.getTime()) ? null : full(value.getUTCFullYear(), value.getUTCMonth(), value.getUTCDate());
  if (typeof value !== "string") return null;

  const s = value.trim();
  if (!s) return null;
  let m: RegExpMatchArray | null;

  // plain digits: a 4-digit year, or an epoch
  if ((m = s.match(/^\d+(\.\d+)?$/))) {
    if (/^\d{4}$/.test(s)) return inYears(+s) ? s : null;
    return fromEpoch(Math.floor(Number(s)));
  }

  // no year: "0000-03-05", "--03-05", "03-05", "03/05"  ->  "Mar 5"
  if ((m = s.match(/^(?:0000-|--)?(\d{1,2})[-/](\d{1,2})$/)) && !/^\d{4}-\d{1,2}$/.test(s)) {
    const mo = +m[1] - 1, d = +m[2];
    return mo >= 0 && mo <= 11 && d >= 1 && d <= 31 ? `${MONTHS[mo]} ${d}` : null;
  }

  // ISO-like: 2021-03-05, 2021-03-05T12:00:00Z, 2021-03-05 12:00:00, 2021/03/05, 2021-03
  if ((m = s.match(/^(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?:[T\s].*)?$/))) {
    const y = +m[1], mo = +m[2] - 1, d = m[3] ? +m[3] : 0;
    if (!inYears(y) || mo < 0 || mo > 11) return null;
    if (!m[3]) return `${MONTHS[mo]} ${y}`;
    if (d < 1 || d > 31) return null;
    // a full timestamp with a time and zone: let Date apply the offset, then print the UTC date
    if (/[T\s]/.test(s) && /(Z|[+-]\d{2}:?\d{2})$/i.test(s)) {
      const t = new Date(s.replace(/^(\d{4}-\d{2}-\d{2})\s/, "$1T"));
      if (!isNaN(t.getTime())) return full(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate());
    }
    return full(y, mo, d);
  }

  // 03/05/2021 -> US order (month first), 5.3.2021 is ambiguous so it is left alone
  if ((m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/))) {
    const a = +m[1], b = +m[2], y = +m[3];
    if (!inYears(y)) return null;
    if (a >= 1 && a <= 12 && b >= 1 && b <= 31) return full(y, a - 1, b);
    return null;
  }

  // "Mar 5, 2021" / "March 5 2021" / "5 March 2021" / "Mar 2021" / "March 2021"
  const mon = "(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\\.?";
  if ((m = s.match(new RegExp(`^${mon}\\s+(\\d{1,2})(?:st|nd|rd|th)?,?\\s+(\\d{4})$`, "i")))) {
    const y = +m[3], d = +m[2];
    return inYears(y) && d >= 1 && d <= 31 ? full(y, MONTH_LOOKUP[m[1].toLowerCase().replace(/\.$/, "")], d) : null;
  }
  if ((m = s.match(new RegExp(`^(\\d{1,2})(?:st|nd|rd|th)?\\s+${mon},?\\s+(\\d{4})$`, "i")))) {
    const y = +m[3], d = +m[1];
    return inYears(y) && d >= 1 && d <= 31 ? full(y, MONTH_LOOKUP[m[2].toLowerCase().replace(/\.$/, "")], d) : null;
  }
  if ((m = s.match(new RegExp(`^${mon},?\\s+(\\d{4})$`, "i")))) {
    const y = +m[2];
    return inYears(y) ? `${MONTHS[MONTH_LOOKUP[m[1].toLowerCase().replace(/\.$/, "")]]} ${y}` : null;
  }
  // no year: "March 5", "5 March", and a bare month "March"
  if ((m = s.match(new RegExp(`^${mon}\\s+(\\d{1,2})(?:st|nd|rd|th)?$`, "i")))) {
    const d = +m[2];
    return d >= 1 && d <= 31 ? `${MONTHS[MONTH_LOOKUP[m[1].toLowerCase().replace(/\.$/, "")]]} ${d}` : null;
  }
  if ((m = s.match(new RegExp(`^(\\d{1,2})(?:st|nd|rd|th)?\\s+${mon}$`, "i")))) {
    const d = +m[1];
    return d >= 1 && d <= 31 ? `${MONTHS[MONTH_LOOKUP[m[2].toLowerCase().replace(/\.$/, "")]]} ${d}` : null;
  }
  if ((m = s.match(new RegExp(`^${mon}$`, "i")))) return MONTHS[MONTH_LOOKUP[m[1].toLowerCase().replace(/\.$/, "")]];
  return null; // "3 years ago", free text, anything unclear: caller shows the raw value
}

/** True when a field NAME looks like a date field. Used to format dates found in metadata without touching IDs or counts. */
export function looksLikeDateKey(key: string): boolean {
  return /(^|[_\-\s.])(date|time|timestamp|at|on|since|born|birthday|birthdate|dob|joined|created|updated|modified|seen|login|visit|active|online|expires?|expiry|registered|registration|signup|last_?\w*)($|[_\-\s.])|(At|On|Date|Time|Since)$/.test(key);
}

/** What the card should show for a date field: the clean date, or the raw value if it cannot be parsed. */
export function displayDate(value: unknown): { text: string; raw: string } {
  const raw = typeof value === "string" ? value : String(value);
  return { text: formatDate(value) ?? raw, raw };
}
