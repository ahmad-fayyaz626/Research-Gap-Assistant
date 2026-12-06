"""FastAPI entry point for the local job lifecycle."""

import argparse
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Response, status

from ..discovery.repository import answer_question
from .contracts import ClarificationAnswer, JobIds, JobView, SubmitResearch
from .repository import JobRepository


def create_app(database: Path) -> FastAPI:
    repository = JobRepository(database)
    repository.initialize()
    app = FastAPI(title="Research Gap Discovery Assistant")

    @app.post("/research/jobs", status_code=status.HTTP_202_ACCEPTED)
    def submit(request: SubmitResearch, response: Response) -> JobIds:
        ids = repository.submit(request)
        response.headers["Location"] = app.url_path_for("poll", **ids.model_dump())
        return ids

    @app.get("/research/sessions/{session_id}/jobs/{job_id}")
    def poll(session_id: str, job_id: str) -> JobView:
        job = repository.view(JobIds(session_id=session_id, job_id=job_id))
        if job is None:
            raise HTTPException(status_code=404, detail="Research job not found")
        return job

    @app.post("/research/sessions/{session_id}/jobs/{job_id}/clarification",
              status_code=status.HTTP_202_ACCEPTED)
    def clarify(session_id: str, job_id: str, request: ClarificationAnswer) -> JobIds:
        ids = JobIds(session_id=session_id, job_id=job_id)
        if repository.view(ids) is None:
            raise HTTPException(status_code=404, detail="Research job not found")
        if not answer_question(repository, ids, request.answer):
            raise HTTPException(status_code=409, detail="Research job is not awaiting clarification")
        return ids

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(args.database), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
