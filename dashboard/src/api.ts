import { useCallback, useEffect, useRef, useState } from "react";

export type Decision = "allow" | "ask_human" | "block";
export type Status = "executed" | "pending" | "blocked" | "rejected" | "undone" | "failed";

export type Action = {
  id: number;
  agent: string;
  tool: string;
  args: Record<string, unknown>;
  context: string;
  facts: Record<string, unknown> | null;
  reasons: { rule: string; because: string }[];
  policy_version: number | null;
  status: Status;
  can_undo: boolean;
  created_at: string;
};
export type Agent = {
  id: number;
  name: string;
  role: string;
  tools: string[];
  daily_budget: number;
  frozen: boolean;
};
export type Tool = {
  name: string;
  description: string;
  can_undo: boolean;
  schema: { properties: Record<string, { type: string }> };
};
export type Order = {
  id: number;
  customer: string;
  item: string;
  total: number;
  refunded: number;
  status: string;
  address: string;
};
export type Overview = {
  emergency_stop: boolean;
  waiting: number;
  actions: number;
  refunded: number;
  stopped: number;
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the control room. Is the server running?", 0);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event("signed-out"));
    const detail = typeof data?.detail === "string" ? data.detail : "Please check the form and try again.";
    throw new ApiError(detail, response.status);
  }
  return data as T;
}

export const messageOf = (error: unknown) => (error instanceof Error ? error.message : "Something went wrong");

/** Load data now, and again every few seconds if `every` is set. */
export function useData<T>(path: string, every?: number) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const ticket = ++latest.current; // ignore a slow reply that a newer one has overtaken
    try {
      const fresh = await api<T>(path);
      if (ticket === latest.current) {
        setData(fresh);
        setError("");
      }
    } catch (problem) {
      if (ticket === latest.current) setError(messageOf(problem));
    }
  }, [path]);

  useEffect(() => {
    reload();
    if (!every) return;
    const timer = setInterval(reload, every);
    return () => clearInterval(timer);
  }, [reload, every]);

  return { data, error, reload };
}

/** Run a button's request, keeping track of its progress and any error. */
export function useTask() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

export const rupees = (amount: number) =>
  (amount < 0 ? "-₹" : "₹") + Math.abs(amount).toLocaleString("en-IN");
export const words = (name: string) => name.replaceAll("_", " ");
