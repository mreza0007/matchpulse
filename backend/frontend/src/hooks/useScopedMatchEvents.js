import { useEffect, useState, useSyncExternalStore } from "react";
import { fetchCompetitionMatchEvents } from "../api/football.js";
import { createScopedMatchEventController } from "../utils/scopedMatchEvents.js";

export function useScopedMatchEvents() {
  const [controller] = useState(() => (
    createScopedMatchEventController(fetchCompetitionMatchEvents)
  ));
  useEffect(() => () => controller.dispose(), [controller]);
  useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  useEffect(() => {
    const refresh = () => { if (!document.hidden) void controller.refresh(null, true); };
    const timer = setInterval(refresh, 20000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [controller]);
  return controller;
}
