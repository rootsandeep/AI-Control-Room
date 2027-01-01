import { ActionCard } from "../ActionCard";
import { type Action, api, useData, useTask } from "../api";
import type { PageProps } from "../App";

export function Approvals({ refresh }: PageProps) {
  const { data, error, reload } = useData<Action[]>("/actions?status=pending", 2000);
  const task = useTask();
  const answer = (action: Action, choice: "approve" | "reject") =>
    task.run(async () => {
      await api(`/actions/${action.id}/${choice}`, "POST");
      await reload();
      refresh();
    });

  return (
    <section className="panel narrow">
      {(task.error || error) && <p className="error" role="alert">{task.error || error}</p>}
      {data?.length === 0 && <p className="quiet">Nothing is waiting for you.</p>}
      <ul className="actions">
        {data?.map((action) => (
          <ActionCard key={action.id} action={action}>
            <div className="buttons">
              <button className="primary" disabled={task.busy} onClick={() => answer(action, "approve")}>Approve</button>
              <button disabled={task.busy} onClick={() => answer(action, "reject")}>Reject</button>
            </div>
          </ActionCard>
        ))}
      </ul>
    </section>
  );
}
