# Frozen research examples

[edge-latency-v1.json](edge-latency-v1.json) is a synthetic example for testing handoffs. It contains invented studies and labels. It is suitable for contract checks and reviewer practice, not for measuring real research quality.

Reviewers can label each passage independently before looking at the expected labels in the fixture.

| Label | How to apply it |
| --- | --- |
| Supports | The passage directly supports the scoped claim or part of its rationale. Say which. |
| Conflicts | The passage reports a finding that contradicts the claim under comparable conditions. |
| Insufficient | The passage is missing, unclear, or covers a different setup. |
| Unreported | The specific field is absent from the material examined. Record what you examined. |
| Explicit negative | The passage expressly says the event did not happen or the measure was not reported. Keep the exact citation. |

Check identity, version, location, and whether the text actually supports the statement. For example, a passage saying one study omitted latency supports a limitation of that study. It does not establish that other studies never measured latency. If two reviewers disagree, record both labels and agree on a reason before freezing new evaluation data. Keep new editions under a new fixture ID.
