import { ResearchMap, reportMap } from "./ResearchMap";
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
function RelatedStudies({
  report,
  gapId,
  revisionId,
}: {
  report: Report;
  gapId: string;
  revisionId: string;
}) {
  const matches = report.matches?.filter((hit) => hit.gap_id === gapId) ?? [];
  const papers = report.papers.filter((p) =>
    matches.some((hit) => hit.study_id === p.id),
  );
  if (!papers.length) return null;
  return (
    <details>
      <summary>Studies found during verification ({papers.length})</summary>
      <p>
        These papers matched searches for this gap. Review their abstracts
        before interpreting the decision. A match alone does not confirm or
        refute a gap.
      </p>
      {papers.map((p) => {
        const record = version(p);
        const access = report.rows.find(
          (row) => row.study_id === p.id,
        )?.availability;
        const origins = matches.filter((hit) => hit.study_id === p.id);
        return (
          <details key={p.id}>
            <summary>{record.title || record.work_id}</summary>
            <small>Study access · {human(access)}</small>
            {origins.map((hit) => (
              <small key={[hit.round, hit.side, hit.revision_id].join("-")}>
                Round {hit.round} · {human(hit.side)} search ·{" "}
                {hit.revision_id === revisionId
                  ? "current wording"
                  : "earlier wording"}
              </small>
            ))}
            <p>
              <b>Abstract</b> · {record.abstract || "Unavailable"}
            </p>
            <small>{p.scored_version_id}</small>
            {[...new Set(record.locations)]
              .filter((url) => safeUrl(url))
              .map((url) => (
                <a
                  key={url}
                  className="external"
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open source <ExternalLink size={13} />
                </a>
              ))}
          </details>
        );
      })}
    </details>
  );
}

export function Results({
  status,
  report: r,
  tab,
  base,
}: {
  status: string;
  report: Report;
  tab: string;
  base: string;
}) {
  const [key, set] = useState("");
  const g = r.gaps,
    v = r.verify;
  const pending = status === "running" || status === "queued";
  const candidates = g.gaps?.candidates ?? [];
  const assessmentError = g.rejected
    ?.find((code) => code.startsWith("reasoner:"))
    ?.split(":")[1];
  const searchMissing =
    v.provider_calls === 0 &&
    v.decisions?.some(
      (d) =>
        d.reason_codes?.includes("retain_without_counter_search") ||
        d.reason_codes?.includes("critic_unavailable"),
    );
  const omitted = v.rounds?.some((round) =>
    Object.values(round.critic_omitted ?? {}).some((ids) => ids.length),
  );
  const decided = candidates.filter(
    ({ revision }) => v.final?.[revision.gap_id],
  ).length;
  function decisionLabel(id: string) {
    const d = v.final?.[id];
    if (!d) return pending ? "Verification in progress" : "No final decision";
    switch (d.decision.outcome) {
      case "retain":
        return d.retention === "verified"
          ? "Retained with verified evidence"
          : d.retention === "provisional"
            ? "Retained provisionally"
            : "Retained";
      case "reject":
        return "Rejected";
      case "refine":
        return "Needs refinement";
      default:
        return "Uncertain";
    }
  }
  const cite = (ids: string[]) =>
    status !== "completed" ? (
      ids.length ? (
        <small>Source passages available after completion</small>
      ) : null
    ) : (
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
          {!!candidates.length && (
            <section className="card">
              <small>ENGINE 5 · INDEPENDENT VERIFICATION</small>
              <p>
                These are research questions drawn from limitations in the
                papers. Engine 5 searches for additional studies that support or
                challenge each one.
              </p>
              <strong>
                {pending
                  ? "Checking additional studies…"
                  : decided
                    ? `${decided} of ${candidates.length} candidates have a recorded decision`
                    : "No final decision recorded"}
              </strong>
              {v.status && (
                <p>
                  {human(v.status)} · {human(v.stop_reason)} ·{" "}
                  {v.analyzed_studies} studies analyzed out of{" "}
                  {v.attempted_studies} attempted. Decisions apply only to the
                  evidence reviewed.
                </p>
              )}
              {searchMissing && (
                <p className="notice">
                  No external verification search ran. The initial evidence
                  alone cannot confirm these gaps.
                </p>
              )}
              {omitted && (
                <p className="notice">
                  Some studies did not fit in the verification review. See
                  Coverage for details.
                </p>
              )}
              <div className="chips">
                {candidates.map(({ revision }, index) => (
                  <button
                    key={revision.gap_id}
                    onClick={() =>
                      document
                        .getElementById("gap-" + index)
                        ?.scrollIntoView({ block: "center" })
                    }
                  >
                    Gap {index + 1} · {decisionLabel(revision.gap_id)}
                  </button>
                ))}
              </div>
            </section>
          )}
          <section className="card verdict">
            <small>ENGINE 4 · INITIAL IDEA ASSESSMENT</small>
            <h2>
              {assessmentError
                ? "Idea assessment unavailable"
                : g.verdict === "gap_tentative"
                  ? "Possible gap in the initial studies"
                  : human(g.verdict)}
            </h2>
            <strong>
              {assessmentError === "context_limit"
                ? "The study summaries exceeded the model input limit. The model did not assess this idea."
                : assessmentError
                  ? "No usable model assessment (" +
                    human(assessmentError) +
                    ")."
                  : g.evidence_tier === "abstract"
                    ? "Based on abstracts or incomplete full-text confirmation"
                    : g.evidence_tier
                      ? human(g.evidence_tier) + " evidence"
                      : "No qualifying evidence"}
            </strong>
            <p>
              {g.rationale?.length === 600 && !/[.!?]$/.test(g.rationale)
                ? g.rationale.replace(/[^.!?]+$/, "")
                : g.rationale}
            </p>
            {g.rejected?.some((code) =>
              code.endsWith(":incomplete_statement"),
            ) && (
              <p className="notice">
                An incomplete proposed claim was excluded.
              </p>
            )}
            {g.verdict === "gap_tentative" && (
              <p>
                Establishing a gap requires verified support from at least two
                distinct studies and verification of every contributing field.
                Expand a question to see its checks.
              </p>
            )}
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
                {c.statement.length >= 300 &&
                !/[.!?]$/.test(c.statement.trim()) ? (
                  <p className="notice">
                    The saved statement appears incomplete. Use the research
                    question and cited passages below.
                  </p>
                ) : (
                  <p>{c.statement}</p>
                )}
                {c.contributors && (
                  <p>
                    {
                      new Set(
                        c.contributors
                          .filter((x) => x.strength === "verified_basis")
                          .map((x) => x.study_id),
                      ).size
                    }
                    {" of "}
                    {new Set(c.contributors.map((x) => x.study_id)).size} cited
                    studies have a verified contribution.
                  </p>
                )}
                {c.checks?.map((check, k) => (
                  <p key={k}>
                    <b>
                      {check.reason === "no_indexed_full_text"
                        ? "Skipped · no readable full text"
                        : human(check.answer || check.reason || check.status)}
                    </b>
                    {" — "}
                    {check.question}
                  </p>
                ))}
                {c.evidence.map((e, j) => (
                  <blockquote key={j}>
                    {e.quotes.join(" … ")}
                    {cite(e.evidence_ids)}
                  </blockquote>
                ))}
              </details>
            ))}
          </section>
          <h2>Literature gap candidates</h2>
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
              <article id={"gap-" + i} key={a.id} className="card">
                <div className="bar">
                  <small>
                    GAP 0{i + 1} · Initial signal · {human(m.attribution)}
                  </small>
                  <span className={"pill " + d?.decision.outcome}>
                    {decisionLabel(a.gap_id)}
                  </span>
                </div>
                {last.id !== a.id && (
                  <small>
                    Refined during verification. The decision applies to the
                    revised claim below.
                  </small>
                )}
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
                <details>
                  <summary>
                    Initial evidence · {human(m.qualitative_strength)}
                  </summary>
                  {m.scope_notes.map((s) => (
                    <small key={s}>{s}</small>
                  ))}
                </details>
                {d && (
                  <>
                    <h4>
                      Verification · {human(d.evidence_tier || "unresolved")}
                    </h4>
                    <p>
                      {d.reason_codes?.includes("adjudication_inconsistent")
                        ? "Two reviews of the same evidence reached different conclusions. The system could not determine whether this gap holds. See the cited passages and revision history."
                        : /[.!?]$/.test(d.decision.reason)
                          ? d.decision.reason
                          : "Incomplete saved explanation. Check the evidence below."}
                    </p>
                    {d.reason_codes?.map((code) => (
                      <small key={code}>{human(code)}</small>
                    ))}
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
                <RelatedStudies
                  report={r}
                  gapId={a.gap_id}
                  revisionId={last.id}
                />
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
                            <b>{t.decision.outcome}</b> —{" "}
                            {/[.!?]$/.test(t.decision.reason)
                              ? t.decision.reason
                              : "The saved explanation is incomplete."}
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
      {tab === "Graph" &&
        (r.rows.length ? (
          <ResearchMap network={reportMap(r)} open={cite} />
        ) : (
          <p>Comparison unavailable</p>
        ))}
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
            <details key={i}>
              <summary>
                Round {i + 1} · {round.provider_calls} provider calls ·{" "}
                {round.new_studies_analyzed} new studies analyzed
              </summary>
              <p>
                {Object.entries(round.coverage || {})
                  .map(([name, c]) => name + " " + c.status)
                  .join(" · ")}
              </p>
              {round.queries?.map((q, j) => (
                <p key={j}>
                  <b>{human(q.side)} search</b> · {q.terms}
                  <small>{q.facet}</small>
                </p>
              ))}
              {Object.entries(round.critic_omitted ?? {}).map(
                ([stage, ids]) => (
                  <small key={stage}>
                    {human(stage)} · {ids.length} studies outside the model
                    input limit
                  </small>
                ),
              )}
            </details>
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
