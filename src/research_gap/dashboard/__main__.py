"""Run the local single-user research workspace from the repository root."""
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..discovery.repository import answer_question
from ..jobs.contracts import ClarificationAnswer, SubmitResearch
from ..llm_config import load_model_environment, reasoning_model
from .runs import Workspace
from .views import progress, report, snapshot


def create_app(workspace):
    load_model_environment()
    app = FastAPI(docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def local(request: Request, call_next):
        if request.method == "POST" and (request.headers.get("origin") not in
                (None, str(request.base_url).rstrip("/"), "http://127.0.0.1:5173",
                 "http://localhost:5173") or request.headers.get("content-type", "").split(";")[0] != "application/json"):
            return JSONResponse({}, 403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/research"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/research/meta/config")
    def config():
        return {"model": reasoning_model() or "Configured model", "providers": ["OpenAlex", "CORE", "arXiv"]}

    @app.get("/research/jobs")
    def history():
        with workspace.lock:
            return sorted([r.summary() for r in workspace.runs.values()], key=lambda r: -r["created"])

    @app.post("/research/jobs", status_code=202)
    def submit(request: SubmitResearch):
        if not request.idea.strip():
            raise HTTPException(422, "Enter a question.")
        return workspace.submit(request)

    def find(session, job):
        run = workspace.runs.get(job)
        if not run or run.ids.session_id != session:
            raise HTTPException(404, "Research job not found")
        return run

    path = "/research/sessions/{session}/jobs/{job}"

    @app.get(path)
    def poll(session: str, job: str):
        return progress(find(session, job))

    @app.post(path + "/clarification", status_code=202)
    def clarify(session: str, job: str, body: ClarificationAnswer):
        run = find(session, job)
        with run.lock:
            if run.archive or run.state["status"] != "awaiting_clarification" or not answer_question(
                    run.repo, run.ids, body.answer):
                raise HTTPException(409, "This question is no longer pending.")
            run.update(status="queued")
            workspace.pool.submit(run.execute)
        return run.ids

    @app.post(path + "/resume", status_code=202)
    def resume(session: str, job: str):
        run = find(session, job)
        with run.lock:
            if run.archive or run.state["status"] not in ("failed", "interrupted") or run.repo.view(run.ids).status == "failed":
                raise HTTPException(409, "Start a new run for this question.")
            run.update(status="queued")
            workspace.pool.submit(run.execute)
        return run.ids

    @app.get(path + "/report")
    def read(session: str, job: str):
        return report(find(session, job))

    @app.get(path + "/passages/{key}")
    def passage(session: str, job: str, key: str):
        run = find(session, job)
        if run.state["status"] == "completed":
            for sid in (run.result("verify").get("final_snapshot_id"), run.result("gaps").get("final_snapshot_id")):
                if sid and (span := snapshot(run, sid)[2].get(key)):
                    return span
        raise HTTPException(404, "No resolved citation in this run.")

    app.mount("/", StaticFiles(directory="frontend/dist", html=True))
    return app


if __name__ == "__main__":
    base = Path(".local")
    saved = [base / name for name in ("m3-live-yksm0azc", "m4-live-l55r8zzh")]
    uvicorn.run(create_app(Workspace(base / "dashboard", saved)), host="127.0.0.1", port=8000, access_log=False)
