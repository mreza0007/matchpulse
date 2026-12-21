import { getKickoffTime, getTehranCalendarDates } from "./dates.js";
import { isLiveMatch } from "./matches.js";

export function refreshDelay(state, now = Date.now()) {
  if (state.failed) return 20000;
  const games = state.groups.flatMap(g => g.matches || []);
  if (games.some(m => m.warnings?.includes("cached_schedule_unverified"))) return 20000;
  if (games.some(isLiveMatch)) return 15000;
  if (games.some(m => {
    const delta = getKickoffTime(m) - now;
    return delta >= -900000 && delta <= 1800000 && !m.is_finished;
  })) return 30000;
  return state.date === getTehranCalendarDates(new Date(now)).tomorrow ? 300000 : 120000;
}

// Multiple subscribers to the same Tehran date share a single pending request.
export function followDay(cache, date, doc = document, win = window) {
  let timer, closed = false;
  function schedule() {
    win.clearTimeout(timer);
    if (!closed && !doc.hidden) timer = win.setTimeout(refresh, refreshDelay(cache.getSnapshot(date)));
  }
  function refresh() {
    win.clearTimeout(timer);
    if (!closed && !doc.hidden) void cache.load(date, { force: true }).finally(schedule);
  }
  schedule();
  doc.addEventListener("visibilitychange", refresh);
  win.addEventListener("pageshow", refresh);
  return () => {
    closed = true;
    win.clearTimeout(timer);
    doc.removeEventListener("visibilitychange", refresh);
    win.removeEventListener("pageshow", refresh);
  };
}
