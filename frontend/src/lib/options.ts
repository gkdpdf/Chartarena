"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import type { StrategyOptions } from "./types";

let cache: Promise<StrategyOptions> | null = null;

/** Checklist vocabularies (setups, signals, level kinds, backtest features), fetched once. */
export function useStrategyOptions(refresh = false): StrategyOptions | null {
  const [opts, setOpts] = useState<StrategyOptions | null>(null);
  useEffect(() => {
    if (!cache || refresh) cache = api<StrategyOptions>("/strategy/options");
    let live = true;
    cache.then((o) => live && setOpts(o)).catch(() => { cache = null; });
    return () => { live = false; };
  }, [refresh]);
  return opts;
}
