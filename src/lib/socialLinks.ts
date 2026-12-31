// src/lib/socialLinks.ts
// Turns the raw social field values into safe profile links. Supports 12 platforms plus "website" (any personal site).
// Values are untrusted: a handle must match the platform's allowed characters, and a full URL is only
// accepted when its host really belongs to that platform. Anything else is ignored.

export type Platform =
  | "twitter" | "instagram" | "facebook" | "youtube" | "github" | "linkedin"
  | "tiktok" | "discord" | "twitch" | "telegram" | "pinterest" | "tumblr" | "website";

/** Display order. The card shows the first 4 platforms (in this order) that have a usable link. */
export const PLATFORM_ORDER: Platform[] = [
  "twitter", "instagram", "facebook", "youtube", "github", "linkedin",
  "tiktok", "discord", "twitch", "telegram", "pinterest", "tumblr", "website",
];
export const MAX_SOCIAL_ICONS = 4;

export const PLATFORM_LABEL: Record<Platform, string> = {
  twitter: "X / Twitter", instagram: "Instagram", facebook: "Facebook", youtube: "YouTube",
  github: "GitHub", linkedin: "LinkedIn", tiktok: "TikTok", discord: "Discord",
  twitch: "Twitch", telegram: "Telegram", pinterest: "Pinterest", tumblr: "Tumblr", website: "Website",
};

const HOSTS: Record<Platform, string[]> = {
  twitter: ["twitter.com", "x.com"], instagram: ["instagram.com"], facebook: ["facebook.com", "fb.com"],
  youtube: ["youtube.com", "youtu.be"], github: ["github.com"], linkedin: ["linkedin.com"],
  tiktok: ["tiktok.com"], discord: ["discord.com", "discord.gg"], twitch: ["twitch.tv"],
  telegram: ["t.me", "telegram.me"], pinterest: ["pinterest.com"], tumblr: ["tumblr.com"],
  website: [],   // any host is allowed (checked separately)
};

// Allowed handle shapes (without a leading @)
const HANDLE: Record<Platform, RegExp> = {
  twitter: /^[A-Za-z0-9_]{1,15}$/,
  instagram: /^[A-Za-z0-9._]{1,30}$/,
  facebook: /^[A-Za-z0-9.]{1,50}$/,
  youtube: /^[A-Za-z0-9._-]{1,100}$/,
  github: /^[A-Za-z0-9-]{1,39}$/,
  linkedin: /^[A-Za-z0-9_%-]{3,100}$/,
  tiktok: /^[A-Za-z0-9._]{1,24}$/,
  discord: /^[A-Za-z0-9._]{2,32}$/,
  twitch: /^[A-Za-z0-9_]{3,25}$/,
  telegram: /^[A-Za-z0-9_]{4,32}$/,
  pinterest: /^[A-Za-z0-9_]{3,30}$/,
  tumblr: /^[A-Za-z0-9-]{1,32}$/,
  website: /^$/,   // a website is never a handle
};

const TEMPLATE: Record<Platform, (h: string) => string> = {
  twitter: h => `https://x.com/${h}`,
  instagram: h => `https://www.instagram.com/${h}`,
  facebook: h => (/^\d{5,}$/.test(h) ? `https://www.facebook.com/profile.php?id=${h}` : `https://www.facebook.com/${h}`),
  youtube: h => (/^UC[\w-]{22}$/.test(h) ? `https://www.youtube.com/channel/${h}` : `https://www.youtube.com/@${h}`),
  github: h => `https://github.com/${h}`,
  linkedin: h => `https://www.linkedin.com/in/${h}`,
  tiktok: h => `https://www.tiktok.com/@${h}`,
  discord: h => `https://discord.com/users/${h}`, // only used for numeric IDs
  twitch: h => `https://www.twitch.tv/${h}`,
  telegram: h => `https://t.me/${h}`,
  pinterest: h => `https://www.pinterest.com/${h}`,
  tumblr: h => `https://www.tumblr.com/${h}`,
  website: h => h,
};

export type SocialLink = {
  platform: Platform;
  label: string;
  url: string | null;      // null = no profile URL can be built (e.g. a Discord username)
  copyText?: string;       // when url is null: the handle, so the icon can copy it on click
  host?: string;           // website only: the site's hostname, for the tooltip
};

function hostMatches(host: string, platform: Platform): boolean {
  const h = host.toLowerCase().replace(/^www\./, "");
  return HOSTS[platform].some(d => h === d || h.endsWith("." + d));
}

/** Returns a link for one raw value, or null when the value is empty, malformed or points at the wrong site. */
export function buildSocialLink(platform: Platform, raw: unknown): SocialLink | null {
  if (raw === null || raw === undefined || typeof raw === "boolean") return null;
  let v = String(raw).trim();
  if (!v || v.length > 300) return null;
  const label = PLATFORM_LABEL[platform];

  // a website: an http(s) URL or a bare domain like "example.com/me". Any host is fine, but only real hostnames.
  if (platform === "website") {
    if (/\s/.test(v)) return null;
    if (/^[a-z][a-z0-9+.-]*:/i.test(v) && !/^https?:\/\//i.test(v)) return null;   // javascript:, data:, mailto: ...
    try {
      const u = new URL(/^https?:\/\//i.test(v) ? v : v.startsWith("//") ? "https:" + v : "https://" + v);
      if (u.protocol !== "https:" && u.protocol !== "http:") return null;
      if (u.username || u.password) return null;
      const host = u.hostname.toLowerCase().replace(/^www\./, "");
      if (!/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$/.test(host)) return null;   // needs a real domain; no IPs, no localhost
      return { platform, label, url: u.toString(), host };
    } catch { return null; }
  }

  // a full URL (also "www.x.com/..." or "x.com/..." without a scheme)
  const looksUrl = /^https?:\/\//i.test(v) || /^\/\//.test(v) || new RegExp(`^(www\\.)?(${HOSTS[platform].map(d => d.replace(/\./g, "\\.")).join("|")})/`, "i").test(v);
  if (looksUrl) {
    try {
      const u = new URL(/^https?:\/\//i.test(v) ? v : v.startsWith("//") ? "https:" + v : "https://" + v);
      if (u.protocol !== "https:" && u.protocol !== "http:") return null;
      if (!hostMatches(u.hostname, platform)) return null;     // e.g. twitter: "https://evil.example" is dropped
      u.protocol = "https:";
      return { platform, label, url: u.toString() };
    } catch { return null; }
  }

  // a handle
  v = v.replace(/^@+/, "").replace(/\/+$/, "");
  if (platform === "discord") {
    if (/^\d{17,20}$/.test(v)) return { platform, label, url: TEMPLATE.discord(v) };
    return HANDLE.discord.test(v) ? { platform, label, url: null, copyText: v } : null;
  }
  if (platform === "facebook" && /^\d{5,}$/.test(v)) return { platform, label, url: TEMPLATE.facebook(v) };
  if (platform === "youtube" && /^UC[\w-]{22}$/.test(v)) return { platform, label, url: TEMPLATE.youtube(v) };
  if (!HANDLE[platform].test(v)) return null;
  return { platform, label, url: TEMPLATE[platform](v) };
}

/**
 * entries = every social field found on the result: { platform, value }.
 * Returns at most `max` links: one per platform (first usable value wins), in PLATFORM_ORDER. The rest are dropped.
 */
export function pickSocialLinks(entries: { platform: string; value: unknown }[], max = MAX_SOCIAL_ICONS): SocialLink[] {
  const byPlatform = new Map<Platform, SocialLink>();
  for (const e of entries) {
    const p = e.platform as Platform;
    if (!PLATFORM_ORDER.includes(p) || byPlatform.has(p)) continue;
    const link = buildSocialLink(p, e.value);
    if (link) byPlatform.set(p, link);
  }
  return PLATFORM_ORDER.filter(p => byPlatform.has(p)).map(p => byPlatform.get(p)!).slice(0, max);
}
