import { useState, useRef, useEffect } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Network,
  Maximize2,
  Minimize2,
} from "lucide-react";
import { human, version, type Report } from "../api/client";
import "./map.css";

type Link = {
  id: string;
  label: string;
  relation: string;
  version?: string;
  tier: string;
  polarity?: string;
  evidence: string[];
};
type Item = { id: string; title: string; detail?: string; links: Link[] };
export type ResearchNetwork = {
  mode: "search" | "shortlist" | "comparison";
  items: Item[];
  snapshot?: string;
};
// Reports from workers started before live projections still contain the original records.
export function reportMap(report: Report): ResearchNetwork {
  if (report.network) return report.network;
  if (!report.rows.length)
    return {
      mode: "shortlist",
      items: report.papers.map((p) => ({
        id: p.id,
        title: version(p).title || "Untitled study",
        detail: "shortlisted",
        links: p.versions.map((v) => ({
          id: v.source + ":" + v.work_id,
          version: v.source + ":" + v.work_id,
          label: v.title || v.work_id,
          relation: v.source,
          tier: "version",
          evidence: [],
        })),
      })),
    };
  return {
    mode: "comparison",
    items: report.rows.map((row) => {
      const values = new Map<string, string>();
      for (const cell of Object.values(row.cells)) {
        for (const o of cell.observations)
          values.set(o.span.evidence_id, o.value);
        for (const c of cell.claims) values.set(c.claim_id, c.value);
      }
      return {
        id: row.study_id,
        title: row.title || "Untitled study",
        detail: row.availability,
        links: report.edges
          .filter((e) => e.study_id === row.study_id)
          .map((e) => ({
            id: e.edge_id,
            relation: e.relation,
            tier: e.tier,
            polarity: e.polarity,
            label:
              (e.target_id.startsWith("claim:") &&
                values.get(
                  e.tier === "abstract" ? e.evidence_ids[0] : e.claim_id,
                )) ||
              e.target_id,
            version: e.version_id,
            evidence: e.evidence_ids,
          })),
      };
    }),
  };
}
const names: Record<string, string> = {
  openalex: "OpenAlex",
  core: "CORE",
  arxiv: "arXiv",
};
const label = (v: string) => names[v] || human(v.toLowerCase());
const pick = (event: React.KeyboardEvent, action: () => void) => {
  if (["Enter", " "].includes(event.key)) {
    event.preventDefault();
    action();
  }
};
const polar = (angle: number, r: number) => [
  264 + Math.cos(angle) * r * 1.21,
  202 + Math.sin(angle) * r,
];
const color = (e: Link) =>
  e.polarity && e.polarity !== "supported"
    ? "#ff9b92"
    : {
        verified: "#58e4c5",
        abstract: "#f9c577",
        query: "#77cfff",
        version: "#77cfff",
      }[e.tier] || "#c0b6ff";

export function ResearchMap({
  network,
  open,
}: {
  network: ResearchNetwork;
  open?: (ids: string[]) => React.ReactNode;
}) {
  const { items, mode } = network;
  const search = mode === "search",
    evidence = mode === "comparison";
  const [focus, setFocus] = useState({ id: "", link: "" });
  const [large, expand] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const restore = useRef(false);
  useEffect(() => {
    if (large) {
      dialog.current?.showModal();
      restore.current = true;
    } else if (restore.current) {
      toggle.current?.focus({ preventScroll: true });
      restore.current = false;
    }
  }, [large]);
  const ordered = [...items].sort(
    (a, b) => Number(b.links.length > 0) - Number(a.links.length > 0),
  );
  if (!ordered.length)
    return (
      <div className="mapWaiting">
        <Network size={18} /> Waiting for the first recorded{" "}
        {search ? "search" : "study"}…
      </div>
    );
  const current = Math.max(
      0,
      ordered.findIndex((i) => i.id === focus.id),
    ),
    study = ordered[current];
  const link = study.links.find((e) => e.id === focus.link) || study.links[0];
  const page = Math.floor(current / 6) * 6,
    visible = ordered.slice(page, page + 6);
  const noun = search ? "sources" : "studies";
  const total = items.reduce((n, item) => n + item.links.length, 0);
  const choose = (i: Item, e?: Link) =>
    setFocus({ id: i.id, link: e?.id || "" });
  const goto = (index: number) =>
    choose(ordered[(index + ordered.length) % ordered.length]);
  const description = search
    ? "Recorded requests. Counts can include the same paper more than once."
    : evidence
      ? "Solid lines are recorded study relationships. Dashed lines group studies in this snapshot."
      : "Solid lines connect each study to its source records. These are not evidence of a gap.";
  const chart = (
    <section
      className={"atlas " + (large ? "wide" : "")}
      aria-label="Research map"
    >
      <div className="mapHead">
        <Network size={18} />
        <b>
          {search
            ? "Search activity"
            : evidence
              ? "Evidence graph"
              : "Study map"}
        </b>
        <span>{open ? "Saved snapshot" : "Live"}</span>
        <button
          ref={toggle}
          aria-label={large ? "Compact graph" : "Expand graph"}
          onClick={() => expand(!large)}
        >
          {large ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
      </div>
      <div className="mapBody">
        <div className="universe">
          <svg
            viewBox="0 0 528 404"
            className="orbits"
            aria-label={description}
          >
            <defs>
              <radialGradient id="hub">
                <stop stopColor="#9375ff" />
                <stop offset="1" stopColor="#503baf" />
              </radialGradient>
            </defs>
            {[71, 116, 168].map((r) => (
              <ellipse
                key={r}
                cx={264}
                cy={202}
                rx={r * 1.21}
                ry={r}
                fill="none"
                stroke="#bbb0fa"
                strokeOpacity=".13"
                strokeDasharray={r === 116 ? "4 6" : undefined}
              />
            ))}
            {visible.map((item, i) => {
              const theta =
                (Math.PI * 2 * i) / visible.length -
                (visible.length % 2 ? Math.PI / 2 : Math.PI / 3);
              const [x, y] = polar(theta, 112);
              const selected = item.id === study.id;
              const size = Math.min(8, item.links.length);
              const first = selected
                ? Math.max(0, Math.floor(item.links.indexOf(link) / 8) * 8)
                : 0;
              const edges = item.links.slice(first, first + size);
              const title = search ? label(item.title) : "S" + (page + i + 1);
              return (
                <g key={item.id}>
                  <path
                    d={"M264 202 L" + x + " " + y}
                    stroke={selected ? "#c7b7ff" : "#736a9d"}
                    strokeDasharray="3 5"
                    fill="none"
                  />
                  {edges.map((e, j) => {
                    const a =
                      theta +
                      (j - (size - 1) / 2) *
                        Math.min(0.22, 0.86 / Math.max(1, size - 1));
                    const [tx, ty] = polar(a, 169 + (j % 2) * 13);
                    const chosen = selected && e.id === link?.id;
                    const c = color(e);
                    return (
                      <g
                        className="mapNode"
                        key={e.id}
                        role="button"
                        tabIndex={0}
                        aria-label={
                          title + " " + label(e.relation) + " " + e.label
                        }
                        onClick={() => choose(item, e)}
                        onKeyDown={(ev) => pick(ev, () => choose(item, e))}
                      >
                        <title>{label(e.relation) + " · " + e.label}</title>
                        <path
                          d={
                            "M" +
                            x +
                            " " +
                            y +
                            " Q" +
                            (x + tx) / 2 +
                            " " +
                            (y * 0.7 + ty * 0.3) +
                            " " +
                            tx +
                            " " +
                            ty
                          }
                          fill="none"
                          stroke={c}
                          strokeWidth={chosen ? 2 : 1.2}
                          opacity={selected ? 0.95 : 0.54}
                        />
                        <circle
                          cx={tx}
                          cy={ty}
                          r={12}
                          fill={c}
                          fillOpacity={chosen ? 0.3 : 0.08}
                        />
                        <circle
                          cx={tx}
                          cy={ty}
                          r={chosen ? 6.5 : 4.7}
                          fill={c}
                        />
                        {chosen && (
                          <circle
                            className="ping"
                            cx={tx}
                            cy={ty}
                            r="10"
                            stroke={c}
                            fill="none"
                          />
                        )}
                      </g>
                    );
                  })}
                  <g
                    className="mapNode"
                    role="button"
                    tabIndex={0}
                    onClick={() => choose(item)}
                    onKeyDown={(ev) => pick(ev, () => choose(item))}
                    aria-label={title + " " + item.title}
                  >
                    <title>{item.title}</title>
                    <circle
                      cx={x}
                      cy={y}
                      r={27}
                      fill="#9782ff"
                      opacity={selected ? 0.3 : 0.1}
                    />
                    <rect
                      x={x - (search ? 38 : 20)}
                      y={y - 17}
                      width={search ? 76 : 40}
                      height={34}
                      rx="17"
                      fill={selected ? "#e1dcff" : "#352c62"}
                      stroke="#ae98fd"
                    />
                    <text
                      x={x}
                      y={y + 4.5}
                      fill={selected ? "#211b43" : "white"}
                    >
                      {title}
                    </text>
                  </g>
                </g>
              );
            })}
            <circle cx="264" cy="202" r="53" fill="#9b7aff" opacity=".13" />
            <circle
              cx="264"
              cy="202"
              r="43"
              fill="url(#hub)"
              stroke="#bfabff"
            />
            <text x="264" y="203" className="hubCount">
              {items.length}
            </text>
            <text x="264" y="220" fill="white">
              {noun}
            </text>
          </svg>
          <div className="legend">
            {(evidence
              ? [
                  ["#58e4c5", "Verified"],
                  ["#f9c577", "Abstract"],
                  ["#ff9b92", "Explicit negative"],
                ]
              : [["#77cfff", search ? "Requests" : "Source records"]]
            ).map(([c, text]) => (
              <span key={text}>
                <i style={{ background: c }} />
                {text}
              </span>
            ))}
          </div>
          <div className="mapNav">
            <button
              aria-label="Previous group"
              disabled={!page}
              onClick={() => goto(page - 6)}
            >
              <ChevronLeft />
            </button>
            <span>
              {page + 1}–{page + visible.length} of {items.length} {noun} ·{" "}
              {total} {search ? "requests" : evidence ? "links" : "versions"}
            </span>
            <button
              aria-label="Next group"
              disabled={page + 6 >= ordered.length}
              onClick={() => goto(page + 6)}
            >
              <ChevronRight />
            </button>
          </div>
        </div>
        <div className="mapInspector">
          <div className="mapNav">
            <span>
              {search ? "Source" : "Study S" + (current + 1)} ·{" "}
              {human(study.detail)}
            </span>
            <button
              aria-label="Previous node"
              onClick={() => goto(current - 1)}
            >
              <ChevronLeft />
            </button>
            <button aria-label="Next node" onClick={() => goto(current + 1)}>
              <ChevronRight />
            </button>
          </div>
          <h3>{search ? label(study.title) : study.title}</h3>
          {study.links.length ? (
            <>
              <div className="mapChoices">
                {study.links.map((e, i) => (
                  <button
                    key={e.id}
                    aria-pressed={link === e}
                    onClick={() => choose(study, e)}
                  >
                    <i style={{ background: color(e) }} />
                    {label(e.relation)}
                    {search ||
                    study.links.some(
                      (other) => other !== e && other.relation === e.relation,
                    )
                      ? " · " + (i + 1)
                      : ""}
                  </button>
                ))}
              </div>
              <div className="mapFact">
                <strong style={{ color: color(link) }}>
                  {human(link.tier)}{" "}
                  {link.polarity ? " · " + human(link.polarity) : ""}
                </strong>
                <p>{link.label}</p>
                {link.version && <small>{link.version}</small>}
                {open
                  ? open(link.evidence)
                  : !!link.evidence.length && (
                      <small>
                        {link.evidence.length} citation(s) · available after
                        completion
                      </small>
                    )}
              </div>
            </>
          ) : (
            <p>No recorded links for this study yet.</p>
          )}
        </div>
      </div>
      <footer>
        {description} Select a node to inspect it.{" "}
        {evidence ? "Study numbers refer to this view only." : ""}
      </footer>
    </section>
  );
  return large ? (
    <dialog
      className="mapDialog"
      ref={dialog}
      aria-label="Expanded research map"
      onCancel={() => expand(false)}
      onClick={(event) => {
        if (event.target === dialog.current) expand(false);
      }}
    >
      {chart}
    </dialog>
  ) : (
    chart
  );
}
