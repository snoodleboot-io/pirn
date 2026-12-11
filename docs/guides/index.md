# Guides

In-depth guides for common pirn workflows and patterns.

| Guide | What it covers |
|-------|---------------|
| [Backends](backends.md) | Swapping storage, history, and data backends |
| [Deployment](deployment.md) | Sizing, dispatcher selection, and production config |
| [Error Handling](error-handling.md) | Error policies, failure propagation, and recovery |
| [Knot Registration](knot-registration.md) | Auto-discovery and manual registration via sweet_tea |
| [Observability](observability.md) | Emitters, OpenTelemetry, and run introspection |
| [Security note: credential scrub](credential-history-scrub.md) | `CredentialRef` secrets written by older histories and emitters (PIR-888): detect and scrub |
| [SubTapestry](sub-tapestry.md) | Knots whose execution body is a complete inner pipeline |
| [Agentic Loops](agentic-loops.md) | Iterative, feedback-driven loops with full run-history observability |
| [Testing](testing.md) | Unit and integration testing patterns |
| [Visualization](visualization.md) | Explorer and graph rendering |
| [YAML Pipelines](yaml-pipelines.md) | Declarative pipeline definition and the YAML loader |
