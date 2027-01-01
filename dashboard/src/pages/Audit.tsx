import { useData } from "../api";

type Trail = {
  broken_at: number | null;
  entries: { id: number; at: string; actor: string; event: string; details: Record<string, unknown>; hash: string }[];
};

export function Audit() {
  const { data, error } = useData<Trail>("/audit", 5000);
  if (error) return <p className="error" role="alert">{error}</p>;
  if (!data) return null;
  return (
    <section className="panel">
      {data.broken_at === null ? (
        <p><span className="status executed">Intact</span> Every entry matches its fingerprint.</p>
      ) : (
        <p role="alert"><span className="status blocked">Changed</span> Entry {data.broken_at} was edited, or an entry before it was removed.</p>
      )}
      <div className="scroll">
        <table>
          <thead><tr><th>#</th><th>When</th><th>Who</th><th>What</th><th>Details</th><th>Fingerprint</th></tr></thead>
          <tbody>
            {data.entries.map((entry) => (
              <tr key={entry.id}>
                <td>{entry.id}</td>
                <td className="nowrap">{new Date(entry.at).toLocaleString()}</td>
                <td>{entry.actor}</td>
                <td>{entry.event}</td>
                <td>{Object.entries(entry.details).map(([name, value]) => `${name}: ${Array.isArray(value) ? value.join(", ") : String(value)}`).join("; ")}</td>
                <td><code>{entry.hash}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
