# M2 plan

Resolve the shared override in llm_config. Apply it to the discovery worker and existing extraction settings loaders, preserving engine-specific limits. Keep included-plan validation at the adapter boundary. Pin one route per new run and use the original configuration for replay.

Exercise the worker and downstream settings through mock HTTP. Check the actual planner and structured screening adapters on the same inputs through local OmniRoute. The gateway receives the sample idea and synthetic paper text. Store only aggregate results in verification.
