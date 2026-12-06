"""Run the offline foundation walkthrough."""

import argparse
from pathlib import Path

from pydantic import ValidationError

from .fixture import load_example


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="Path to a frozen research example")
    args = parser.parse_args()
    try:
        example = load_example(args.fixture)
    except (OSError, ValidationError) as error:
        parser.exit(1, f"Fixture validation failed: {error}\n")

    print(f"Validated synthetic fixture: {example.id}")
    for corpus_id in (example.starting_corpus_id, example.discoverable_corpus_id):
        print(f"{corpus_id}: {example.study_count(corpus_id)} unique studies")
    for decision in example.decisions:
        print(f"{decision.revision_id} on {decision.corpus_id}: {decision.outcome}")
        for passage in example.passages:
            if passage.id in decision.conflicting_ids:
                location = f"page {passage.page}" if passage.page is not None else "abstract"
                print(f"  Counterexample ({passage.document_id}, {location}): {passage.quote}")


if __name__ == "__main__":
    main()
