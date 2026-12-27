# 0.3.0rc1 (local candidate)

- Added selectable filters, opt-in pytest evidence, recoverable session comparisons, Python inspection, freshness, tracked Git analysis and local reports.
- Added seven MCP tools, policy-controlled redaction, scope checks for raw replay and aggregate metrics, and best-effort process tree termination.
- Added packaged benchmarks. Base runtime remains standard-library-only.
- Upgrade considerations: MCP tools that read source or Git need separate explicit grants. Existing unscoped raw captures are CLI-only. Unknown policy fields fail validation. Run config validate before switching clients. Safe mode may pass through mixed logs that older filters shortened.
- Release gate: verify all CI platforms, optional tokenizer vocabulary and live desktop clients before tagging 0.3.0.
