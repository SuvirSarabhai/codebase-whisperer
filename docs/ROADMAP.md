# Roadmap

Document 02 owns the active schedule; its 30 days/180–240 combined hours assume two developers and are a planning target, not a delivery promise. All milestones below are pending.

| Milestone | Planned days | Deliverable and gate |
| --- | --- | --- |
| M0 | 1–5 | Immutable capture, AST graph and CLI; G0 correctness and snapshot integrity |
| M1 | 6–12 | Deterministic safety, impact and test candidates; G1 supported/negative/unknown fixtures |
| M2 | 13–19 | Cited Q&A and all four retrieval modes; G2 valid citations and real-provider workflow |
| M3 | 20–24 | Shared API/CLI, real Codex MCP and minimal UI; G3 interface parity and both UI workflows |
| M4 | 25–30 | Frozen evaluation, pilot status and packaging; G4 fresh setup and all earlier gates |

M0 is a foundation and M1 a safety prototype. Neither completes v0.1. RAG, FR-21 safety, MCP, CLI/API and minimal UI are mandatory. Failed gates must remain visible; extend the schedule or report an incomplete prototype rather than silently removing required scope.

## Post-MVP (Document 03)

| Release | Scope |
| --- | --- |
| R0 | Harden resolution, contracts and reusable query SDK |
| R1 | History ingestion, reranking and deeper retrieval |
| R2 | Incremental sync, architecture explorer and opt-in automated safety/PR checks |
| R3 | Issue mapping, history/onboarding, bounded investigation and approval-gated actions |
| R4 | Optional learning and transparent contribution recommendations |

No future feature directories or implementations are needed yet. Re-estimate later releases from actual MVP results. Multi-language graphs and cross-package compatibility remain future research; market validation is separate from technical release completion.
