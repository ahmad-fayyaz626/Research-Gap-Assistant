import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUpRight,
  BookOpen,
  Bookmark,
  ChevronDown,
  ChevronRight,
  Clock3,
  FileText,
  History,
  House,
  Plus,
  ShieldCheck,
  SlidersHorizontal,
  PanelLeft,
} from "lucide-react";
import "@fontsource-variable/inter";
import "@fontsource/newsreader/latin-500.css";
import "@fontsource/newsreader/latin-500-italic.css";
import "./styles/app.css";
import {
  api,
  link,
  human,
  clock,
  Ids,
  Run,
  Paper,
  version,
} from "./api/client";
import { Art, Mark, Waves } from "./components/Art";
import { Workspace } from "./pages/Workspace";
import { Papers } from "./components/Report";
const examples = [
  [
    "Artificial intelligence",
    "Can adaptive retrieval reduce hallucinations in retrieval-augmented question answering while using fewer retrieval calls than fixed retrieval?",
  ],
  [
    "Sustainability",
    "How does urban tree canopy affect heat exposure in low-income neighborhoods?",
  ],
  [
    "Education",
    "How does spaced practice influence long-term retention in online learning?",
  ],
];
function HistoryList({ runs }: { runs: Run[] }) {
  return (
    <div className="history">
      {runs.map((r) => (
        <a key={r.job_id} href={link(r)}>
          <span className="file">
            <FileText size={18} />
          </span>
          <div className="grow">
            <b>{r.idea}</b>
            <small>
              {r.archive ? "Saved demo · " + r.milestone : "Research run"} ·{" "}
              {new Date(r.created * 1000).toLocaleDateString(undefined, {
                day: "numeric",
                month: "short",
                year: "numeric",
              })}{" "}
              · {clock(r.elapsed)}
            </small>
          </div>
          <span className={"pill " + r.status}>{human(r.status)}</span>
          <ChevronRight size={16} />
        </a>
      ))}
      {!runs.length && (
        <p className="empty">Your research sessions will appear here.</p>
      )}
    </div>
  );
}
function Intake({
  runs,
  draft,
  refresh,
}: {
  runs: Run[];
  draft: string;
  refresh: () => void;
}) {
  const [idea, set] = useState(draft),
    [open, toggle] = useState(false),
    [pending, busy] = useState(false),
    [error, fail] = useState("");
  const [config, configure] = useState<{
    model: string;
    providers: string[];
  }>();
  const [from, start] = useState(""),
    [to, end] = useState(""),
    [lang, language] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    api<{ model: string; providers: string[] }>("/research/meta/config")
      .then(configure)
      .catch(() =>
        fail("Cannot connect to the local dashboard. Reload to reconnect."),
      );
  }, []);
  async function submit() {
    if (pending || !config) return;
    if (!idea.trim() || (from && to && from > to)) {
      fail(
        !idea.trim()
          ? "Enter your question first."
          : "Choose an end date after the start date.",
      );
      return;
    }
    busy(true);
    fail("");
    try {
      const ids = await api<Ids>("/research/jobs", {
        idea: idea.trim(),
        date_from: from || null,
        date_to: to || null,
        language: lang || null,
      });
      refresh();
      location.hash = link(ids);
    } catch (e) {
      fail(String(e));
      busy(false);
    }
  }
  return (
    <>
      <Waves />
      <div className="wrap home">
        <div className="intro">
          <div className="eyebrow">
            <Mark /> RESEARCH GAP ASSISTANT
          </div>
          <h1>
            What will you <em>discover?</em>
          </h1>
          <p>
            Explore the literature, compare studies and uncover research gaps.
          </p>
        </div>
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <textarea
            autoFocus={!!draft}
            ref={ref}
            aria-label="Research question"
            placeholder="Describe your research idea or ask a question…"
            value={idea}
            onChange={(e) => set(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit();
            }}
          />
          {open && (
            <div className="filters">
              <label>
                Published from
                <input
                  type="date"
                  value={from}
                  onChange={(e) => start(e.target.value)}
                />
              </label>
              <label>
                Published until
                <input
                  type="date"
                  value={to}
                  onChange={(e) => end(e.target.value)}
                />
              </label>
              <label>
                Language
                <select value={lang} onChange={(e) => language(e.target.value)}>
                  <option value="">All languages</option>
                  {["English", "Spanish", "French", "German", "Chinese"].map(
                    (l, i) => (
                      <option key={l} value={["en", "es", "fr", "de", "zh"][i]}>
                        {l}
                      </option>
                    ),
                  )}
                </select>
              </label>
            </div>
          )}
          <div className="bar">
            <button
              className="light"
              type="button"
              aria-expanded={open}
              onClick={() => toggle(!open)}
            >
              <SlidersHorizontal />
              Filters {[from, to, lang].filter(Boolean).length || ""}
              <ChevronDown size={14} />
            </button>
            <button className="primary" disabled={pending || !config}>
              {pending ? "Starting…" : "Start research"}
              <ArrowUpRight />
            </button>
          </div>
        </form>
        {error && <p role="alert">{error}</p>}
        <div className="disclosure">
          <ShieldCheck size={15} />
          <span>
            {config?.model.split("/").pop()} via OmniRoute receives your idea
            and selected passages. Embeddings stay local.
            <br />
            Search terms go to {config?.providers.join(", ")}.
          </span>
        </div>
        <div className="heading">
          <h2>Try an example</h2>
          <small>Choose a starting point</small>
        </div>
        <div className="examples">
          {examples.map(([label, text], i) => (
            <button
              key={label}
              onClick={() => {
                set(text);
                ref.current?.focus();
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
            >
              <span className="art">
                <Art i={i} />
              </span>
              <ArrowUpRight className="arrow" />
              <strong>{label}</strong>
              <span>
                {i
                  ? text
                  : "Can adaptive retrieval reduce hallucinations in AI answers?"}
              </span>
            </button>
          ))}
        </div>
        <div className="heading">
          <h2>Recent research</h2>
          <a href="#history">
            View all <ChevronRight size={15} />
          </a>
        </div>
        <HistoryList runs={runs.slice(0, 3)} />
      </div>
    </>
  );
}
function App() {
  const [hash, route] = useState(location.hash),
    [runs, update] = useState<Run[]>([]),
    [offline, disconnect] = useState(false);
  const [menu, show] = useState(false),
    [small, collapse] = useState(false),
    [draft, setDraft] = useState(""),
    [key, reset] = useState(0),
    [query, search] = useState("");
  const [saved, save] = useState<Paper[]>(() =>
    JSON.parse(localStorage.getItem("lacuna-papers") || "[]"),
  );
  function refresh() {
    api<Run[]>("/research/jobs")
      .then((items) => {
        update(items);
        disconnect(false);
      })
      .catch(() => disconnect(true));
  }
  function bookmark(p: Paper) {
    const next = saved.some((a) => a.id === p.id)
      ? saved.filter((a) => a.id !== p.id)
      : [...saved, p];
    localStorage.setItem("lacuna-papers", JSON.stringify(next));
    save(next);
  }
  useEffect(() => {
    function change() {
      route(location.hash);
      show(false);
      window.scrollTo(0, 0);
      refresh();
    }
    window.addEventListener("hashchange", change);
    refresh();
    const t = setInterval(refresh, 8000);
    return () => {
      clearInterval(t);
      window.removeEventListener("hashchange", change);
    };
  }, []);
  const [page, session_id, job_id] = hash.slice(1).split("/");
  const active = runs.filter((r) =>
    ["queued", "running", "awaiting_clarification"].includes(r.status),
  );
  function fresh(text = "") {
    setDraft(text);
    reset((k) => k + 1);
    location.hash = "home";
    show(false);
    window.scrollTo(0, 0);
  }
  const nav = [
    ["home", "Home", House],
    ["history", "Research history", History],
    ["saved", "Saved papers", Bookmark],
    ["guide", "How it works", BookOpen],
  ] as const;
  const label = nav.find(([id]) => id === (page || "home"))?.[1] || "Analysis";
  return (
    <div className={"shell " + (menu ? "menu " : "") + (small ? "small" : "")}>
      {menu && (
        <button
          className="shade"
          aria-label="Close menu"
          onClick={() => show(false)}
        />
      )}
      <aside>
        <a className="brand" href="#home">
          <Mark />
          Lacuna
        </a>
        <button className="new" onClick={() => fresh()}>
          <Plus />
          New research
        </button>
        <nav>
          {nav.slice(0, 3).map(([id, name, Icon]) => (
            <a
              key={id}
              href={"#" + id}
              className={(page || "home") === id ? "active" : ""}
              onClick={() => show(false)}
            >
              <Icon />
              {name}
              {id === "saved" && !!saved.length && (
                <small>{saved.length}</small>
              )}
            </a>
          ))}
        </nav>
        <div className="rule" />
        <div className="caption">Recent sessions</div>
        <div className="sessions">
          {runs.slice(0, 7).map((r) => (
            <a
              key={r.job_id}
              href={link(r)}
              className={job_id === r.job_id ? "active" : ""}
            >
              {r.status === "running" ? <i /> : <Clock3 size={15} />}
              <span>
                {r.archive ? r.milestone + " · " : ""}
                {r.idea}
              </span>
            </a>
          ))}
          {!runs.length && <small>No sessions yet</small>}
        </div>
        <div className="bottom">
          <a href="#guide">
            <BookOpen />
            How it works
          </a>
          <div className="rule" />
          <div className="profile">
            <span>R</span>
            <div>
              Researcher<small>Local workspace</small>
            </div>
          </div>
        </div>
      </aside>
      <main>
        <header>
          <button
            className="icon"
            aria-label="Toggle navigation"
            onClick={() =>
              matchMedia("(max-width:800px)").matches
                ? show(!menu)
                : collapse(!small)
            }
          >
            <PanelLeft />
          </button>
          <span>Workspace</span>
          <ChevronRight size={14} />
          <b>{label}</b>
          <div className="grow" />
          {active.length > 0 && (
            <a className="running pill" href={link(active[0])}>
              <i />
              {human(active[0].status)}
            </a>
          )}
          <span className="status">
            <i style={offline ? { background: "orange" } : {}} />
            {offline ? "Offline" : "Connected"}
          </span>
        </header>
        {page === "run" ? (
          <Workspace
            key={session_id + "/" + job_id}
            ids={{ session_id, job_id }}
            saved={saved}
            bookmark={bookmark}
            fresh={fresh}
          />
        ) : page === "history" || page === "saved" ? (
          <div className="wrap">
            <h1>{label}</h1>
            {page === "history" ? (
              <>
                <input
                  type="search"
                  placeholder="Search questions"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                />
                <HistoryList
                  runs={runs.filter((r) =>
                    r.idea.toLowerCase().includes(query.toLowerCase()),
                  )}
                />
              </>
            ) : (
              <Papers papers={saved} saved={saved} bookmark={bookmark} />
            )}
          </div>
        ) : page === "guide" ? (
          <div className="wrap">
            <h1>How it works</h1>
            <div className="card">
              <h2>One question, five engines</h2>
              <p>
                First we search OpenAlex, CORE and arXiv. We rank studies and
                read abstracts and accessible full texts. We compare evidence
                across studies, propose research gaps and search again for
                evidence that could challenge each gap.
              </p>
              <p>
                Runs can take 10–15 minutes or longer. You can leave this tab
                and return from History. Keep the local server and OmniRoute
                running. Only one job runs at a time.
              </p>
              <h2>Reading the results</h2>
              <p>
                Retain means the claim survived the available checks. Refine
                narrows it. Reject means conflicting evidence addressed it.
                Uncertain means more research is needed. None proves worldwide
                novelty.
              </p>
              <p>
                Saved demos are prior live searches. Bookmarks stay in this
                browser. Anyone with access to this local server can view the
                workspace.
              </p>
              <button className="primary" onClick={() => fresh()}>
                Start a project <ArrowUpRight />
              </button>
            </div>
          </div>
        ) : (
          <Intake key={key} draft={draft} runs={runs} refresh={refresh} />
        )}
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
