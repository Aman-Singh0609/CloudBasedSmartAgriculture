import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "../api/client.js";

const ConfigContext = createContext(null);

/**
 * Server-provided configuration: the seven input definitions with their
 * limits, and which optional features (weather lookup, password reset) are
 * switched on. Loaded once; pages that do not need it are never blocked.
 */
async function fetchConfig() {
  try {
    return { status: "ready", config: await api.config(), error: null };
  } catch (error) {
    return { status: "error", config: null, error };
  }
}

export function ConfigProvider({ children }) {
  const [state, setState] = useState({ status: "loading", config: null, error: null });

  const load = useCallback(() => {
    setState((current) => ({ ...current, status: "loading", error: null }));
    return fetchConfig().then(setState);
  }, []);

  useEffect(() => {
    let active = true;
    fetchConfig().then((next) => {
      if (active) setState(next);
    });
    return () => {
      active = false;
    };
  }, []);

  const value = useMemo(() => ({ ...state, reload: load }), [state, load]);
  return <ConfigContext.Provider value={value}>{children}</ConfigContext.Provider>;
}

export function useConfig() {
  const context = useContext(ConfigContext);
  if (!context) {
    throw new Error("useConfig must be used inside <ConfigProvider>");
  }
  return context;
}
