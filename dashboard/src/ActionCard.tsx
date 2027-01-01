import type { ReactNode } from "react";
import { type Action, rupees, type Status, words } from "./api";

const STATUS: Record<Status, string> = {
  executed: "Done",
  pending: "Waiting for you",
  blocked: "Blocked",
  rejected: "Rejected",
  undone: "Undone",
  failed: "Failed",
};

export function summary({ tool, args }: Pick<Action, "tool" | "args">) {
  const { order_id, amount, ...rest } = args;
  const parts = [words(tool)];
  if (typeof amount === "number") parts.push(rupees(amount));
  if (order_id !== undefined) parts.push(`on order ${String(order_id)}`);
  for (const [name, value] of Object.entries(rest)) parts.push(`${words(name)}: ${String(value)}`);
  return parts.join(" ");
}

export function ActionCard({ action, children }: { action: Action; children?: ReactNode }) {
  return (
    <li className="action">
      <div className="row">
        <div className="grow">
          <strong>{summary(action)}</strong>
          <div className="quiet">
            {action.agent} at {new Date(action.created_at).toLocaleTimeString()}
          </div>
        </div>
        <span className={"status " + action.status}>{STATUS[action.status]}</span>
      </div>
      <p>{action.reasons.map((reason) => reason.because).join(". ")}</p>
      {action.context && <blockquote>{action.context}</blockquote>}
      <details>
        <summary>How this was decided</summary>
        <dl>
          <dt>Rule</dt>
          <dd>{action.reasons.map((reason) => reason.rule).join(", ")}</dd>
          <dt>Rules version</dt>
          <dd>{action.policy_version ?? "Stopped before the rules were checked"}</dd>
          {Object.entries(action.facts ?? {}).map(([name, value]) => (
            <div key={name} className="pair">
              <dt>{words(name)}</dt>
              <dd>{typeof value === "boolean" ? (value ? "yes" : "no") : String(value)}</dd>
            </div>
          ))}
        </dl>
      </details>
      {children}
    </li>
  );
}
