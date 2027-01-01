import { type FormEvent, useState } from "react";
import { type Agent, api, rupees, type Tool, useData, useTask, words } from "../api";

export function Agents() {
  const agents = useData<Agent[]>("/agents");
  const { data: tools } = useData<Tool[]>("/tools");
  const [issued, setIssued] = useState<{ name: string; key: string }>();
  const task = useTask();

  const freeze = (agent: Agent) =>
    task.run(async () => {
      await api(`/agents/${agent.id}/frozen`, "PUT", { on: !agent.frozen });
      await agents.reload();
    });
  const newKey = (agent: Agent) => {
    if (!window.confirm(`Create a new key for ${agent.name}? Its current key will stop working.`)) return;
    task.run(async () => {
      const { key } = await api<{ key: string }>(`/agents/${agent.id}/key`, "POST");
      setIssued({ name: agent.name, key });
    });
  };
  const add = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    task.run(async () => {
      const agent = await api<Agent & { key: string }>("/agents", "POST", {
        name: form.get("name"), role: form.get("role"),
        daily_budget: Number(form.get("daily_budget")), tools: form.getAll("tools"),
      });
      setIssued(agent);
      element.reset();
      await agents.reload();
    });
  };

  return (
    <>
      {(task.error || agents.error) && <p className="error" role="alert">{task.error || agents.error}</p>}
      {issued && (
        <section className="panel notice" role="status">
          <h2>Key for {issued.name}</h2>
          <p>Copy it now. It is not stored, so it cannot be shown again.</p>
          <code>{issued.key}</code>
          <button onClick={() => setIssued(undefined)}>I have copied it</button>
        </section>
      )}
      <div className="columns">
        <section className="panel">
          <h2>Connected agents</h2>
          <ul className="actions">
            {agents.data?.map((agent) => (
              <li key={agent.id} className="action">
                <div className="row">
                  <div className="grow"><strong>{agent.name}</strong><div className="quiet">{agent.role}</div></div>
                  <span className={"status " + (agent.frozen ? "blocked" : "executed")}>{agent.frozen ? "Frozen" : "Working"}</span>
                </div>
                <p>
                  May use: {agent.tools.map(words).join(", ") || "nothing"}. Refund budget: {rupees(agent.daily_budget)} a day.
                </p>
                <div className="buttons">
                  <button disabled={task.busy} onClick={() => freeze(agent)}>{agent.frozen ? "Unfreeze" : "Freeze"}</button>
                  <button disabled={task.busy} onClick={() => newKey(agent)}>New key</button>
                </div>
              </li>
            ))}
          </ul>
        </section>
        <form className="panel" onSubmit={add}>
          <h2>Add an agent</h2>
          <label>Name <input name="name" placeholder="billing-agent" pattern="[a-z0-9][a-z0-9\-]{1,48}" title="Lowercase letters, numbers and dashes" required /></label>
          <label>Job <input name="role" maxLength={120} required /></label>
          <label>Refund budget per day, in rupees <input name="daily_budget" type="number" min={0} max={100000000} defaultValue={0} required /></label>
          <fieldset>
            <legend>Tools it may use</legend>
            {tools?.map((tool) => (
              <label key={tool.name} className="check">
                <input type="checkbox" name="tools" value={tool.name} /> {tool.description}
              </label>
            ))}
          </fieldset>
          <button className="primary" disabled={task.busy}>Add agent</button>
        </form>
      </div>
    </>
  );
}
