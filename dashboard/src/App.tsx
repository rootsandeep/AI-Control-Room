import { type FormEvent, useEffect, useState } from "react";
import { api, type Overview, useData, useTask } from "./api";
import { Agents } from "./pages/Agents";
import { Approvals } from "./pages/Approvals";
import { Audit } from "./pages/Audit";
import { Chat } from "./pages/Chat";
import { Live } from "./pages/Live";
import { Rules } from "./pages/Rules";

const PAGES = {
  live: { title: "Live", view: Live },
  chat: { title: "Customer chat", view: Chat },
  approvals: { title: "Approvals", view: Approvals },
  agents: { title: "Agents", view: Agents },
  rules: { title: "Rules and drills", view: Rules },
  audit: { title: "Audit trail", view: Audit },
};
type PageName = keyof typeof PAGES;

function pageFromAddress(): PageName {
  const name = window.location.hash.slice(1);
  return Object.hasOwn(PAGES, name) ? (name as PageName) : "live";
}

export function App() {
  const [signedIn, setSignedIn] = useState<boolean>();

  useEffect(() => {
    const signOut = () => setSignedIn(false);
    window.addEventListener("signed-out", signOut);
    api("/overview").then(() => setSignedIn(true), signOut);
    return () => window.removeEventListener("signed-out", signOut);
  }, []);

  if (signedIn === undefined) return null;
  return signedIn ? <ControlRoom onSignOut={() => setSignedIn(false)} /> : <SignIn onDone={() => setSignedIn(true)} />;
}

function SignIn({ onDone }: { onDone: () => void }) {
  const task = useTask();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const password = new FormData(event.currentTarget).get("password");
    task.run(async () => {
      await api("/login", "POST", { password });
      onDone();
    });
  };
  return (
    <main className="sign-in">
      <form className="panel" onSubmit={submit}>
        <h1>AI Control Room</h1>
        <label>
          Password
          <input name="password" type="password" autoComplete="current-password" required autoFocus />
        </label>
        <button className="primary" disabled={task.busy}>
          Sign in
        </button>
        {task.error && <p className="error" role="alert">{task.error}</p>}
        <p className="quiet">Running this yourself? The password is in the .env file.</p>
      </form>
    </main>
  );
}

function ControlRoom({ onSignOut }: { onSignOut: () => void }) {
  const [page, setPage] = useState(pageFromAddress);
  const overview = useData<Overview>("/overview", 2000);
  const task = useTask();
  const stopped = overview.data?.emergency_stop ?? false;

  useEffect(() => {
    const follow = () => setPage(pageFromAddress());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  const toggleStop = () =>
    task.run(async () => {
      await api("/emergency-stop", "PUT", { on: !stopped });
      await overview.reload();
    });

  const View = PAGES[page].view;
  return (
    <div className="shell">
      <header>
        <strong className="brand">AI Control Room</strong>
        <nav aria-label="Pages">
          {Object.entries(PAGES).map(([name, { title }]) => (
            <a key={name} href={"#" + name} aria-current={name === page ? "page" : undefined}>
              {title}
              {name === "approvals" && !!overview.data?.waiting && <span className="count">{overview.data.waiting}</span>}
            </a>
          ))}
        </nav>
        <div className="header-actions">
          <button className={stopped ? "primary" : "danger"} disabled={task.busy || !overview.data} onClick={toggleStop}>
            {stopped ? "Resume all agents" : "Stop all agents"}
          </button>
          <button className="plain" onClick={() => task.run(async () => { await api("/logout", "POST"); onSignOut(); })}>
            Sign out
          </button>
        </div>
      </header>
      {stopped && <p className="banner" role="status">Emergency stop is on. Every agent request is being blocked.</p>}
      {(task.error || overview.error) && <p className="banner" role="alert">{task.error || overview.error}</p>}
      <main>
        <h1>{PAGES[page].title}</h1>
        <View overview={overview.data} refresh={overview.reload} />
      </main>
    </div>
  );
}

export type PageProps = { overview?: Overview; refresh: () => void };
