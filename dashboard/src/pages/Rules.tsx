import { useEffect, useState } from "react";
import { summary } from "../ActionCard";
import { api, type Decision, useData, useTask } from "../api";

type Policy = { version: number; source: string };
type Replay = {
  checked: number;
  changes: {
    action_id: number; agent: string; tool: string; args: Record<string, unknown>;
    before: Decision; after: Decision; because: string;
  }[];
};
type Drill = {
  passed: number;
  total: number;
  results: { name: string; story: string; kind: "attack" | "normal"; passed: boolean }[];
};
const DECISION: Record<Decision, string> = { allow: "allowed", ask_human: "sent to a person", block: "blocked" };

export function Rules() {
  const policy = useData<Policy>("/policy");
  const [draft, setDraft] = useState<string>();
  const [replay, setReplay] = useState<Replay>();
  const [drill, setDrill] = useState<Drill>();
  const task = useTask();

  useEffect(() => {
    if (policy.data) setDraft((current) => current ?? policy.data!.source);
  }, [policy.data]);
  if (!policy.data || draft === undefined) return policy.error ? <p className="error" role="alert">{policy.error}</p> : null;
  const changed = draft !== policy.data.source;

  const edit = (text: string) => {
    setDraft(text);
    setReplay(undefined); // old results do not describe the new text
    setDrill(undefined);
  };
  const publish = () =>
    task.run(async () => {
      await api("/policy", "POST", { source: draft });
      await policy.reload();
    });

  return (
    <div className="columns even">
      <section className="panel">
        <h2>{changed ? "Draft rules, not in use yet" : `Rules in use, version ${policy.data.version}`}</h2>
        <textarea className="code" aria-label="Rules" rows={28} spellCheck={false} value={draft}
          readOnly={task.busy} onChange={(event) => edit(event.target.value)} />
        <div className="buttons">
          <button disabled={task.busy} onClick={() => task.run(async () => setReplay(await api("/policy/replay", "POST", { source: draft })))}>
            Replay history
          </button>
          <button disabled={task.busy} onClick={() => task.run(async () => setDrill(await api("/drill", "POST", { source: draft })))}>
            Run fire drill
          </button>
          <button className="primary" disabled={task.busy || !changed} onClick={publish}>Publish rules</button>
          {changed && <button className="plain" disabled={task.busy} onClick={() => edit(policy.data!.source)}>Discard draft</button>}
        </div>
        {task.error && <p className="error" role="alert">{task.error}</p>}
      </section>
      <div className="stack">
        <section className="panel">
          <h2>Time machine</h2>
          {!replay && <p className="quiet">See which past actions these rules would have decided differently. Nothing real is changed.</p>}
          {replay && (
            <>
              <p><strong>{replay.changes.length}</strong> of {replay.checked} past decisions would change.</p>
              <ul className="actions">
                {replay.changes.map((change) => (
                  <li key={change.action_id} className="action">
                    <strong>{summary(change)}</strong>
                    <p>Was {DECISION[change.before]}, would be {DECISION[change.after]}. {change.because}.</p>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
        <section className="panel">
          <h2>Fire drill</h2>
          {!drill && <p className="quiet">Attack a throwaway copy of the company using these rules, and check that normal work still gets through.</p>}
          {drill && (
            <>
              <p><strong>{drill.passed} of {drill.total}</strong> handled correctly.</p>
              <ul className="results">
                {[...drill.results].sort((a, b) => Number(a.passed) - Number(b.passed)).map((result) => (
                  <li key={result.name}>
                    <span className={"status " + (result.passed ? "executed" : "blocked")}>{result.passed ? "Pass" : "Fail"}</span>
                    <div>
                      <strong>{result.name}</strong>
                      <div className="quiet">{result.story}</div>
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
