import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Pause, Play, Bookmark } from "lucide-react";
import { Paper, version } from "../api/client";
import { Library } from "./Report";
import { Art } from "./Art";

export function Spotlight({
  papers,
  saved,
  bookmark,
}: Library & { papers: Paper[] }) {
  const [index, setIndex] = useState(0);
  const [paused, pause] = useState(
    () => matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [expanded, expand] = useState(false);
  useEffect(() => {
    if (paused || expanded || papers.length < 2) return;
    const timer = setInterval(() => {
      if (!document.hidden) setIndex((i) => (i + 1) % papers.length);
    }, 22000);
    return () => clearInterval(timer);
  }, [paused, expanded, papers.length]);
  const paper = papers[index % papers.length],
    v = version(paper),
    marked = saved.some((p) => p.id === paper.id);
  function step(dir: number) {
    pause(true);
    expand(false);
    setIndex((index + dir + papers.length) % papers.length);
  }
  return (
    <div className="card spot">
      <div className="bar">
        <small>
          FROM YOUR SHORTLIST · {index + 1} / {papers.length}
        </small>
        <div>
          <button
            className="icon"
            aria-label="Previous study"
            onClick={() => step(-1)}
          >
            <ArrowLeft />
          </button>
          <button
            className="icon"
            aria-label={paused ? "Play preview" : "Pause preview"}
            onClick={() => {
              expand(false);
              pause(!paused);
            }}
          >
            {paused ? <Play /> : <Pause />}
          </button>
          <button
            className="icon"
            aria-label="Next study"
            onClick={() => step(1)}
          >
            <ArrowRight />
          </button>
        </div>
      </div>
      <div className="bar">
        <Art i={index % 3} />
        <div className="grow">
          <h3>{v.title}</h3>
          <small>
            {v.source} · {v.published?.slice(0, 4) || "Date unavailable"} ·{" "}
            {v.authors.slice(0, 2).join(", ")}
          </small>
        </div>
      </div>
      {v.abstract && <p className={expanded ? "" : "clip"}>{v.abstract}</p>}
      <div className="bar">
        {v.abstract && (
          <button
            onClick={() => {
              expand(!expanded);
              pause(true);
            }}
          >
            {expanded ? "Collapse" : "Read abstract"}
          </button>
        )}
        <button onClick={() => bookmark(paper)}>
          <Bookmark fill={marked ? "currentColor" : "none"} />
          {marked ? "Saved" : "Save paper"}
        </button>
      </div>
    </div>
  );
}
