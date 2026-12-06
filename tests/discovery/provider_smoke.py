"""Opt-in one-page connectivity check for each discovery provider."""

import os

import httpx

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Limits, Query
from research_gap.discovery.providers import Arxiv, OpenAlex, SearchError, SemanticScholar


def main() -> int:
    request = DiscoveryRequest(
        session=ResearchSession(id="smoke", idea="edge inference latency"),
        job_id="smoke", limits=Limits(page_size=3),
    )
    query = Query(terms="edge inference latency", facet="smoke")
    failed = False
    with httpx.Client(headers={"User-Agent": "ResearchGapAssistant/0.1"}) as client:
        providers = (
            OpenAlex(client, os.getenv("OPENALEX_API_KEY")),
            SemanticScholar(client, os.getenv("SEMANTIC_SCHOLAR_API_KEY")),
            Arxiv(client),
        )
        for provider in providers:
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
