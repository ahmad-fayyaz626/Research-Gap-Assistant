import { useState, useEffect } from "react";
import { Check, Download, RefreshCw, ArrowUpRight } from "lucide-react";
import { api, clock, human, Ids, path, Progress, Report } from "../api/client";
import { Library, Papers, Results } from "../components/Report";
import { ResearchMap, reportMap } from "../components/ResearchMap";
import { Spotlight } from "../components/Spotlight";
import { Mark } from "../components/Art";

const steps = ["Discover", "Understand", "Compare", "Find gaps", "Verify"];
const descriptions = [
  "Searching academic sources and ranking papers against your question.",
  "Reading abstracts and indexing available full texts. You can browse the shortlist below.",
  "Comparing methods, datasets and findings across studies.",
  "Identifying potential gaps and checking each claim against the evidence.",
  "Searching for additional studies that could challenge, narrow or support each gap.",
];
function Live({ job }: { job: Progress }) {
  const [now, tick] = useState(0);
  useEffect(() => {
    tick(0);
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [job.elapsed]);
  const stages = job.events.map((e) => e.stage);
  const i =
    job.stage === "verify"
      ? 4
      : job.stage === "discovery"
        ? 0
        : stages.includes("compare")
          ? 3
          : stages.includes("index")
            ? 2
            : 1;
  const current = job.events.filter((event) => event.stage).at(-1);
  return (
    <section className="card live">
      <div className="bar">
        <div className="spin">
          <Mark />
        </div>
        <span className="pill running">
          {clock(job.elapsed + (job.status === "running" ? now : 0))} elapsed
        </span>
      </div>
      <h2 aria-live="polite">
        {job.status === "queued"
          ? "Waiting for the local worker"
          : steps[i] +
            " · " +
            human(
              job.stage === "discovery"
                ? job.detail === "load_fixture"
                  ? "starting"
                  : job.detail
                : current?.round
                  ? "round " + current.round
                  : "in progress",
            )}
      </h2>
      <p>
        {job.status === "queued"
          ? "One research job runs at a time."
          : descriptions[i]}
      </p>
      <div className="rail">
        {steps.map((s, k) => (
          <div key={s} className={k < i ? "done" : k === i ? "current" : ""}>
            <span>{k < i ? <Check size={14} /> : k + 1}</span>
            {s}
          </div>
        ))}
      </div>
      <small>
        Runs can take 10–15 minutes or longer. Return from Research history
        anytime. Keep the server and OmniRoute running.
      </small>
    </section>
  );
}
export function Workspace({
  ids,
  saved,
  bookmark,
  fresh,
}: Library & { ids: Ids; fresh: (s: string) => void }) {
  const [job, set] = useState<Progress>(),
    [report, show] = useState<Report>(),
    [tab, choose] = useState(""),
    [error, fail] = useState(""),
    [answer, write] = useState(""),
    [reload, retry] = useState(0),
    [sending, send] = useState(false);
  const base = path(ids);
  useEffect(() => {
    let stop = false,
      timer: number,
      loaded = "";
    async function poll() {
      try {
        const row = await api<Progress>(base);
        if (stop) return;
        set(row);
        fail("");
        const state = row.status + row.gaps_ready;
        if (row.discovery_ready && loaded !== state) {
          const data = await api<Report>(base + "/report");
          if (stop) return;
          show(data);
          loaded = state;
        }
        if (!["queued", "running"].includes(row.status)) return;
      } catch {
        if (!stop) fail("Could not load this run. Reconnecting…");
      }
      if (!stop) timer = window.setTimeout(poll, 3000);
    }
    poll();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [base, reload]);
  async function action(name: string) {
    send(true);
    try {
      await api(base + "/" + name, { answer: answer.trim() });
      retry((n) => n + 1);
    } catch (e) {
      fail(String(e));
    } finally {
      send(false);
    }
  }
  useEffect(() => {
    document.title =
      (job ? human(job.status) + " · " + job.idea : "Research") + " | Lacuna";
    return () => {
      document.title = "Lacuna | Research workspace";
    };
  }, [job?.status, job?.idea]);
  const active = job && ["running", "queued"].includes(job.status);
  const network =
    job?.network ??
    (active && report?.papers.length ? reportMap(report) : undefined);
  const tabs = report?.gaps.verdict
    ? [
        "Findings",
        "Papers",
        ...(report.rows.length ? ["Matrix", "Graph"] : []),
        "Coverage",
        "Activity",
      ]
    : report
      ? ["Papers", "Activity"]
      : ["Activity"];
  const selected = tabs.includes(tab) ? tab : tabs[0];
  return (
    <div className="wrap workspace">
      {error && (
        <p role="alert">
          {error} <button onClick={() => retry((n) => n + 1)}>Retry</button>
        </p>
      )}
      {!job ? (
        <p>Opening research…</p>
      ) : (
        <>
          <div className="bar">
            <small>
              {job.archive
                ? "SAVED DEMO · " + job.milestone
                : human(job.status).toUpperCase()}{" "}
              · {new Date(job.created * 1000).toLocaleString()}
            </small>
            <button className="light" onClick={() => fresh(job.idea)}>
              Reuse question <ArrowUpRight />
            </button>
          </div>
          <h1>{job.idea}</h1>
          {active && <Live job={job} />}
          {active && network && (
            <ResearchMap key={network.mode} network={network} />
          )}
          {job.status === "awaiting_clarification" && (
            <form
              className="card"
              onSubmit={(e) => {
                e.preventDefault();
                action("clarification");
              }}
            >
              <h2>One quick clarification</h2>
              <p>{job.question}</p>
              <input
                maxLength={500}
                required
                value={answer}
                onChange={(e) => write(e.target.value)}
              />
              <button disabled={sending || !answer.trim()} className="primary">
                Continue
              </button>
            </form>
          )}
          {["failed", "interrupted"].includes(job.status) && (
            <div className="notice">
              Run {job.status} during {job.stage}.{" "}
              {job.error
                ? human(job.error)
                : "Check OmniRoute and your model settings."}{" "}
              {job.coverage === "failed" ? (
                <button onClick={() => fresh(job.idea)}>Try again</button>
              ) : (
                <button disabled={sending} onClick={() => action("resume")}>
                  <RefreshCw />
                  Resume
                </button>
              )}
            </div>
          )}
          {(job.coverage === "partial" ||
            report?.verify.status === "partial") && (
            <div className="notice">
              Partial coverage · Some sources or checks were limited.{" "}
              {report?.verify.status === "partial"
                ? human(report.verify.stop_reason)
                : "See provider details"}
              . Review coverage before drawing conclusions.
            </div>
          )}
          {!active && job.discovery_ready && !report && (
            <p className="loading" role="status">
              Opening studies and resolving citations…
            </p>
          )}
          <div className="metrics">
            {[
              [job.counts.source_documents || job.selected, "Studies"],
              [job.counts.passages, "Passages"],
              [job.counts.discovery_attempts, "Search calls"],
              [
                active ? job.counts.engine2_strategy_calls : clock(job.elapsed),
                active ? "Analysis calls" : "Run time",
              ],
            ].map(([n, label]) => (
              <div key={label}>
                <b>{n}</b>
                <small>{label}</small>
              </div>
            ))}
          </div>
          {active && !!report?.papers.length && (
            <Spotlight
              papers={report.papers}
              saved={saved}
              bookmark={bookmark}
            />
          )}
          <div className="tabs">
            {tabs.map((t) => (
              <button
                key={t}
                aria-pressed={selected === t}
                onClick={() => choose(t)}
              >
                {t}
                {t === "Papers" ? " " + report?.papers.length : ""}
              </button>
            ))}
            {report && !active && (
              <a
                download="research-report.json"
                href={base + "/report"}
                aria-label="Export JSON"
              >
                <Download size={18} />
              </a>
            )}
          </div>
          {selected === "Activity" ? (
            <div className="card">
              <h2>Activity log</h2>
              {!job.events.length && (
                <p>{human(job.detail)} · Waiting for the next checkpoint</p>
              )}
              {[...job.events].reverse().map((e, i) => (
                <div key={i} className="event">
                  <i />
                  <span>
                    {human(e.phase)} {e.round ? " · Round " + e.round : ""} ·{" "}
                    {human(e.stage || e.schema)} {e.outcome}
                  </span>
                  <small>{e.seconds != null ? e.seconds + "s" : ""}</small>
                </div>
              ))}
            </div>
          ) : report && selected === "Papers" ? (
            <Papers papers={report.papers} saved={saved} bookmark={bookmark} />
          ) : (
            report && (
              <Results
                status={job.status}
                report={report}
                tab={selected}
                base={base}
              />
            )
          )}
        </>
      )}
    </div>
  );
}
