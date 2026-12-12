import { useState, useEffect, useRef } from "react";
import { Bookmark, ExternalLink, X, Quote } from "lucide-react";
import {
  Paper,
  Report,
  api,
  version,
  safeUrl,
  human,
  Citation,
} from "../api/client";
export type Library = { saved: Paper[]; bookmark: (p: Paper) => void };
export function Papers({
  papers,
  saved,
  bookmark,
}: Library & { papers: Paper[] }) {
  const [q, set] = useState("");
  const list = papers.filter((p) =>
    p.versions.some((v) =>
      (v.title + " " + v.authors.join(" "))
        .toLowerCase()
        .includes(q.toLowerCase()),
    ),
  );
  return (
    <>
      <input
        type="search"
        placeholder="Search titles and authors"
        value={q}
        onChange={(e) => set(e.target.value)}
      />
      {list.map((p) => {
        const v = version(p),
          marked = saved.some((a) => a.id === p.id);
        return (
          <div key={p.id} className="card paper">
            <button
              className="icon"
              aria-label={marked ? "Remove bookmark" : "Save paper"}
              aria-pressed={marked}
              onClick={() => bookmark(p)}
            >
              <Bookmark fill={marked ? "currentColor" : "none"} />
            </button>
            <small>
              Rank {p.rank} · {v.source} ·{" "}
              {v.published?.slice(0, 4) || "Date unavailable"} ·{" "}
              {p.versions.length} version{p.versions.length === 1 ? "" : "s"}
            </small>
            <details>
              <summary>{v.title || "Untitled study"}</summary>
              <p>{v.authors.join(", ")}</p>
              <p>{v.abstract || "No abstract available."}</p>
              {p.versions.map((item) => (
                <div key={item.source + item.work_id}>
                  <small>
                    {item.source} · {item.work_id}
                  </small>
                  {[...new Set(item.locations)].map((url) =>
                    safeUrl(url) ? (
                      <a
                        key={url}
                        className="external"
                        href={safeUrl(url)!}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        Open source <ExternalLink size={13} />
                      </a>
                    ) : (
                      <small key={url}>{url}</small>
                    ),
                  )}
                </div>
              ))}
            </details>
          </div>
        );
      })}
      {!list.length && (
        <p className="empty">
          {q
            ? "No matching papers."
            : "No papers yet. Bookmark studies to keep them here."}
        </p>
      )}
    </>
  );
}
function Drawer({ url, close }: { url: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [item, set] = useState<Citation>(),
    [error, fail] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
    api<Citation>(url)
      .then(set)
      .catch((e) => fail(e.message));
  }, [url]);
  return (
    <dialog
      ref={dialog}
      onCancel={close}
      onClick={(e) => {
        if (e.target === dialog.current) close();
      }}
    >
      <article>
        <button className="icon" aria-label="Close citation" onClick={close}>
          <X />
        </button>
        <h2>Source passage</h2>
        {item ? (
          <>
            <h3>{item.title}</h3>
            <small>
              {item.page ? "Page " + item.page : "Abstract"} · characters{" "}
              {item.start}–{item.end}
            </small>
            <blockquote>
              <mark>{item.quote}</mark>
            </blockquote>
            {Object.entries({
              Version: item.version_id,
              Study: item.study_id,
              Document: item.document_id,
              Type: item.kind,
              "Peer reviewed":
                item.reviewed == null
                  ? "Unknown"
                  : item.reviewed
                    ? "Yes"
                    : "No",
              Access: human(item.access),
              Parsing: human(item.parsing),
            }).map(([k, val]) => (
              <p key={k}>
                <b>{k}</b>
                <br />
                {val || "Unavailable"}
              </p>
            ))}
          </>
        ) : (
          error || "Opening passage…"
        )}
      </article>
    </dialog>
  );
}
function Graph({
  report,
  open,
}: {
  report: Report;
  open: (ids: string[]) => React.ReactNode;
}) {
  const studies = report.rows.filter((r) =>
    report.edges.some((e) => e.study_id === r.study_id),
  );
  const [idx, choose] = useState(0),
    [active, select] = useState(0);
  if (!studies.length)
    return <p className="empty">No factual links in this snapshot.</p>;
  const study = studies[idx],
    edges = report.edges.filter((e) => e.study_id === study.study_id),
    edge = edges[active];
  return (
    <div className="card">
      <label>
        Explore connections
        <select
          value={idx}
          onChange={(e) => {
            choose(+e.target.value);
            select(0);
          }}
        >
          {studies.map((s, i) => (
            <option key={i} value={i}>
              {s.title}
            </option>
          ))}
        </select>
      </label>
      <div className="scroll">
        <svg className="graph" viewBox={"0 0 760 " + 70 * edges.length}>
          {edges.map((e, i) => {
            let y = 35 + i * 70;
            return (
              <g
                key={i}
                role="button"
                aria-label={e.relation}
                tabIndex={0}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter") select(i);
                }}
                onClick={() => select(i)}
                className={i === active ? "chosen" : ""}
              >
                <title>{e.source_id + " → " + e.target_id}</title>
                <path d={"M 210 " + y + " H550"} />
                <rect x="4" y={y - 22} width="216" height="44" rx="12" />
                <rect x="540" y={y - 22} width="216" height="44" rx="12" />
                <text x="112" y={y + 5}>
                  {e.source_id.slice(0, 25)}
                </text>
                <text x="380" y={y - 8}>
                  {human(e.relation)}
                </text>
                <text x="648" y={y + 5}>
                  {e.target_id.slice(0, 25)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <p>
        {edge.source_id} → {human(edge.relation)} → {edge.target_id}
      </p>
      <small>
        Study {edge.study_id} · {edge.version_id}
      </small>
      {open(edge.evidence_ids)}
    </div>
  );
}
export function Results({
  report: r,
  tab,
  base,
}: {
  report: Report;
  tab: string;
  base: string;
}) {
  const [key, set] = useState("");
  const g = r.gaps,
    v = r.verify;
  const cite = (ids: string[]) => (
    <div className="chips">
      {ids.map((id, i) => (
        <button key={id} onClick={() => set(id)}>
          <Quote size={13} />
          Source {i + 1}
        </button>
      ))}
    </div>
  );
  const fields = Object.keys(r.rows[0]?.cells || {});
  return (
    <>
      {key && (
        <Drawer
          key={key}
          url={base + "/passages/" + encodeURIComponent(key)}
          close={() => set("")}
        />
      )}
      {tab === "Findings" && (
        <>
          <section className="card verdict">
            <small>IDEA ASSESSMENT</small>
            <h2>{human(g.verdict)}</h2>
            <strong>
              {g.evidence_tier === "abstract"
                ? "Abstract evidence · not verified in full text"
                : human(g.evidence_tier) + " evidence"}
            </strong>
            <p>{g.rationale}</p>
            {g.counterexample && (
              <>
                <h3>{g.counterexample.title}</h3>
                <p>{g.counterexample.explanation}</p>
                {g.counterexample.evidence.map((e, i) => (
                  <blockquote key={i}>
                    {e.quotes.join(" … ")}
                    {cite(e.evidence_ids)}
                  </blockquote>
                ))}
              </>
            )}
            {g.candidates?.map((c, i) => (
              <details key={i}>
                <summary>{c.research_question || c.statement}</summary>
                <p>{c.statement}</p>
                {c.evidence.map((e, j) => (
                  <blockquote key={j}>
                    {e.quotes.join(" … ")}
                    {cite(e.evidence_ids)}
                  </blockquote>
                ))}
              </details>
            ))}
          </section>
          <h2>Literature gaps</h2>
          {!g.gaps?.candidates.length && (
            <p className="empty">
              No candidates qualified for verification in this search.
            </p>
          )}
          {g.gaps?.candidates.map(({ revision: a, metadata: m }, i) => {
            const d = v.final?.[a.gap_id],
              revs = v.revisions?.filter((x) => x.gap_id === a.gap_id) || [a];
            const last =
              revs.find((x) => x.id === d?.decision.revision_id) || a;
            return (
              <article key={a.id} className="card">
                <div className="bar">
                  <small>
                    GAP 0{i + 1} · {human(m.attribution)} ·{" "}
                    {m.qualitative_strength}
                  </small>
                  <span className={"pill " + d?.decision.outcome}>
                    {human(d?.decision.outcome || "unverified")}
                  </span>
                </div>
                <h3>{last.question}</h3>
                {/[,:;]$/.test(last.claim.trim()) && (
                  <p className="notice">
                    This saved revision ends mid-sentence. See revision history
                    for the original claim.
                  </p>
                )}
                <p>{last.claim}</p>
                <p>{last.rationale}</p>
                {cite(last.evidence_ids)}
                {m.scope_notes.map((s) => (
                  <small key={s}>{s}</small>
                ))}
                {d && (
                  <>
                    <h4>
                      Verification · {human(d.evidence_tier || "unresolved")}
                    </h4>
                    <p>
                      {/[.!?]$/.test(d.decision.reason)
                        ? d.decision.reason
                        : "Incomplete saved explanation. Check the evidence below."}
                    </p>
                    <div className="columns">
                      {[
                        d.decision.supporting_ids,
                        d.decision.conflicting_ids,
                      ].map((ids, j) => (
                        <div key={j}>
                          <b>{j ? "Conflicting" : "Supporting"} evidence</b>
                          {ids.length ? cite(ids) : <small>None cited</small>}
                        </div>
                      ))}
                    </div>
                  </>
                )}
                <details>
                  <summary>Revision history ({revs.length})</summary>
                  {revs.map((rev, j) => (
                    <section key={rev.id}>
                      <h4>Revision {j + 1}</h4>
                      <p>{rev.claim}</p>
                      {cite(rev.evidence_ids)}
                      {v.decisions
                        ?.filter((t) => t.decision.revision_id === rev.id)
                        .map((t, k) => (
                          <p key={k}>
                            Round {t.round_number} · {t.stage} ·{" "}
                            <b>{t.decision.outcome}</b> — {t.decision.reason}
                          </p>
                        ))}
                    </section>
                  ))}
                </details>
              </article>
            );
          })}
        </>
      )}
      {tab === "Matrix" && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Study</th>
                {fields.map((f) => (
                  <th key={f}>{human(f)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {r.rows.map((s) => (
                <tr key={s.study_id}>
                  <th>
                    {s.title}
                    <small>{human(s.availability)}</small>
                    {s.versions.length > 1 && (
                      <small>{s.versions.length} versions grouped</small>
                    )}
                  </th>
                  {fields.map((f) => {
                    const c = s.cells[f];
                    return (
                      <td key={f}>
                        <small className={"pill " + c.status}>
                          {human(c.status)}
                        </small>
                        {c.normalized_labels.map((l) => (
                          <b key={l.canonical}>{l.canonical} </b>
                        ))}
                        {c.original_values.join(" · ")}
                        {c.observations.map((o) => o.value).join(" · ")}
                        {cite([
                          ...c.evidence_ids,
                          ...c.observations.map((o) => o.span.evidence_id),
                        ])}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tab === "Graph" && <Graph report={r} open={cite} />}
      {tab === "Coverage" && (
        <section className="card">
          <h2>Search coverage</h2>
          {Object.entries(r.coverage).map(([s, c]) => (
            <p key={s}>
              <strong>{s}</strong> · {c.hits} hits · {human(c.status)} ·{" "}
              {c.reasons.map(human).join(", ")}
            </p>
          ))}
          <p>
            Attempted {v.attempted_studies ?? r.rows.length} · Analyzed{" "}
            {v.analyzed_studies ?? "unavailable"}
          </p>
          {["full_text", "abstract_only", "metadata_only"].map((a) => (
            <p key={a}>
              {human(a)} · {r.rows.filter((s) => s.availability === a).length}
            </p>
          ))}
          <p>Failed document parses · {r.failed ?? "unavailable"}</p>
          <p>
            Verification · {human(v.status || "not run")} ·{" "}
            {human(v.stop_reason)}
          </p>
          {v.rounds?.map((round, i) => (
            <p key={i}>
              Round {i + 1} ·{" "}
              {Object.entries(round.coverage || {})
                .map(([name, c]) => name + " " + c.status)
                .join(" · ")}
            </p>
          ))}
          <small>Corpus {r.corpus}</small>
          <p>
            {r.model} · {r.calls} model attempts · {r.tokens.toLocaleString()}{" "}
            reported tokens · cost unavailable
          </p>
        </section>
      )}
    </>
  );
}
