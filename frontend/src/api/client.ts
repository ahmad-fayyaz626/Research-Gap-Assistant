import type { ResearchNetwork } from "../components/ResearchMap";
export type Ids = { session_id: string; job_id: string };
export type Run = Ids & {
  idea: string;
  status: string;
  created: number;
  elapsed: number;
  stage: string;
  archive: boolean;
  milestone?: string;
};
export type Activity = {
  stage?: string;
  phase: string;
  seconds?: number;
  schema?: string;
  outcome?: string;
  round?: number;
};
export type Progress = Run & {
  network?: ResearchNetwork;
  events: Activity[];
  counts: Record<string, number>;
  detail: string;
  coverage: string;
  selected: number;
  question?: string;
  discovery_ready: boolean;
  gaps_ready: boolean;
  error?: string;
};
export type Version = {
  source: string;
  work_id: string;
  title: string | null;
  abstract?: string;
  authors: string[];
  published?: string;
  locations: string[];
  doi?: string;
};
export type Paper = {
  id: string;
  rank: number;
  versions: Version[];
  scored_version_id: string;
};
type Revision = {
  id: string;
  gap_id: string;
  claim: string;
  question: string;
  rationale: string;
  evidence_ids: string[];
};
type Decision = {
  retention?: "verified" | "provisional" | null;
  reason_codes?: string[];
  gap_id: string;
  stage: string;
  round_number: number;
  evidence_tier: string;
  decision: {
    revision_id: string;
    outcome: string;
    supporting_ids: string[];
    conflicting_ids: string[];
    reason: string;
  };
};
type Cell = {
  claims: { claim_id: string; value: string }[];
  original_values: string[];
  normalized_labels: { canonical: string }[];
  status: string;
  evidence_ids: string[];
  observations: { value: string; span: { evidence_id: string } }[];
};
export type Edge = {
  edge_id: string;
  claim_id: string;
  tier: string;
  polarity: string;
  study_id: string;
  version_id: string;
  source_id: string;
  target_id: string;
  relation: string;
  evidence_ids: string[];
};
export type Report = {
  matches?: {
    study_id: string;
    gap_id: string;
    revision_id: string;
    side: string;
    round: number;
  }[];
  network?: ResearchNetwork;
  papers: Paper[];
  model: string;
  calls: number;
  tokens: number;
  coverage: Record<string, { hits: number; status: string; reasons: string[] }>;
  corpus?: string;
  failed?: number;
  rows: {
    study_id: string;
    title: string;
    availability: string;
    versions: unknown[];
    cells: Record<string, Cell>;
  }[];
  edges: Edge[];
  gaps: Partial<{
    verdict: string;
    rejected: string[];
    evidence_tier: string;
    rationale: string;
    counterexample: {
      title: string;
      explanation: string;
      evidence: { quotes: string[]; evidence_ids: string[] }[];
    };
    candidates: {
      support?: string;
      checks?: {
        question: string;
        status: string;
        reason?: string;
        answer?: string;
        study_id: string;
      }[];
      contributors?: { study_id: string; strength: string }[];
      statement: string;
      research_question: string;
      evidence: { quotes: string[]; evidence_ids: string[] }[];
    }[];
    gaps: {
      candidates: {
        revision: Revision;
        metadata: {
          qualitative_strength: string;
          attribution: string;
          scope_notes: string[];
        };
      }[];
    };
  }>;
  verify: Partial<{
    status: string;
    stop_reason: string;
    attempted_studies: number;
    analyzed_studies: number;
    revisions: Revision[];
    decisions: Decision[];
    final: Record<string, Decision>;
    provider_calls: number;
    rounds: {
      coverage: Record<string, { status: string }>;
      provider_calls: number;
      new_studies_analyzed: number;
      queries: { terms: string; side: string; facet: string }[];
      critic_omitted?: Record<string, string[]>;
    }[];
  }>;
};
export type Citation = {
  study_id: string;
  title: string;
  quote: string;
  version_id: string;
  document_id: string;
  kind: string;
  page?: number;
  start: number;
  end: number;
  reviewed: boolean | null;
  parsing: string;
  access: string;
};
export const path = (id: Ids) =>
  "/research/sessions/" +
  encodeURIComponent(id.session_id) +
  "/jobs/" +
  encodeURIComponent(id.job_id);
export const link = (id: Ids) => "#run/" + id.session_id + "/" + id.job_id;
export async function api<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(
    url,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : "Unable to load research. Check the local server and retry.",
    );
  }
  return response.json();
}
export function safeUrl(url: string) {
  try {
    const u = new URL(url);
    return ["https:", "http:"].includes(u.protocol) &&
      !u.username &&
      !u.password
      ? u.href
      : null;
  } catch {
    return null;
  }
}
export const human = (v?: string) => (v || "Unknown").replaceAll("_", " ");
export const clock = (n: number) =>
  Math.floor(n / 60) + ":" + String(Math.floor(n) % 60).padStart(2, "0");
export const version = (p: Paper) =>
  p.versions.find((v) => v.source + ":" + v.work_id === p.scored_version_id) ||
  p.versions[0];
