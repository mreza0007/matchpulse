export const API_BASE_URL = (import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? "/api" : "")).replace(/\/$/, "");

export async function request(url, options = {}) {
  const target = new URL(url, (globalThis.window?.location?.href || "https://localhost/"));
  const api = new URL(API_BASE_URL || "/", (globalThis.window?.location?.href || "https://localhost/"));
  const resource = target.pathname.slice(api.pathname.replace(/\/$/, "").length);
  const personal = /^\/(?:user|favorite-teams?|reminders?|prediction(?:s|-stats|-history)?|news\/favorites)(?:\/|$)/.test(resource);
  const headers = new Headers(options.headers);
  const signed = globalThis.window?.Telegram?.WebApp?.initData;
  if (personal && signed && target.origin === api.origin && (target.protocol === "https:" || target.origin === location.origin)) {
    headers.set("X-Telegram-Init-Data", signed);
  }
  const response = await fetch(url, { ...options, headers, redirect: "error", cache: "no-store" });
  if (personal && response.status === 401) window.dispatchEvent(new Event("mp-session-expired"));
  return response;
}
