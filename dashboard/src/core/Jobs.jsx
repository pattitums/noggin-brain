import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Busy } from "./Spinner.jsx";
import { when as whenAt } from "./format.js";

// Scheduled jobs from all plugins, with their last run and a Run now button.
export default function Jobs({ version, onChange }) {
  const [jobs, setJobs] = useState([]);
  const [running, setRunning] = useState("");

  const load = () => api("/api/jobs").then(setJobs).catch(() => {});
  useEffect(() => { load(); }, [version]);

  // A long job (such as a first sync) keeps running in the backend: check back until it ends.
  const anyRunning = jobs.some((j) => j.running);
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [anyRunning]);

  async function run(id) {
    setRunning(id);
    try { await api(`/api/jobs/${id}/run`, { method: "POST" }); onChange(); await load(); }
    finally { setRunning(""); }
  }

  return (
    <div>
      <h2 className="tab-title">Schedule</h2>
      <p className="muted">Jobs run inside the backend, in your time zone. If it was off at the scheduled time, a job runs when it next starts that day.</p>
      <ul className="list">
        {jobs.map((j) => (
          <li key={j.id}>
            <div className="row job-row">
              <span><b>{j.description}</b> <span className="muted">· {j.when}{j.active ? "" : " · paused until its plugin is set up"}</span></span>
              <button className="ghost small" disabled={running === j.id || j.running} onClick={() => run(j.id)}>{running === j.id || j.running ? <Busy>Running…</Busy> : "Run now"}</button>
            </div>
            <div className={`small-text ${j.last_run && !j.last_run.ok ? "error" : "muted"}`}>
              {j.running ? "Running now. The result shows here when it ends. " : ""}
              {j.last_run ? `Last run ${whenAt(j.last_run.at)}: ${j.last_run.result}` : "Not run yet"}
            </div>
          </li>
        ))}
        {jobs.length === 0 && <li className="muted">No scheduled jobs.</li>}
      </ul>
    </div>
  );
}
