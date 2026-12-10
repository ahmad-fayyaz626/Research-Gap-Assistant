"""Opt-in one-page connectivity check for each discovery provider."""

import argparse
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Limits, Query, SOURCES
from research_gap.discovery.providers import Arxiv, Core, OpenAlex, SearchError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=SOURCES)
    args = parser.parse_args()
    load_dotenv(dotenv_path=Path.cwd() / ".env", override=False, interpolate=False)
    arxiv_only = args.provider == "arxiv"
    term = "electron" if arxiv_only else "edge inference latency"
    request = DiscoveryRequest(
        session=ResearchSession(id="smoke", idea=term),
        job_id="smoke", limits=Limits(page_size=1 if arxiv_only else 3),
    )
    query = Query(terms=term, facet="smoke")
    failed = False
    with httpx.Client(headers={"User-Agent": "ResearchGapAssistant/0.1"}) as client:
        providers = (
            OpenAlex(client, os.getenv("OPENALEX_API_KEY")),
            Core(client, os.getenv("CORE_API_KEY", "").strip()),
            Arxiv(client),
        )
        for provider in providers:
            if args.provider and provider.source != args.provider:
                continue
            try:
                page = provider.fetch(request, query, None, 8)
            except SearchError as error:
                print(f"{provider.source}: {error}")
                failed = True
            else:
                print(f"{provider.source}: parsed {len(page.records)} records")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
