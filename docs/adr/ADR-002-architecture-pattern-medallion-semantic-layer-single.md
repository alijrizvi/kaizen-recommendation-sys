# ADR-002 · Architecture pattern: Medallion + Semantic Layer + single-agent harness

- **Status:** Accepted (amended)
- **Context:** The project must show modern, industry-standard data and AI design
  without over-engineering a solo project.
- **Decision:** Medallion data architecture (Bronze → Silver → Gold star schema), a
  governed semantic layer, and an agentic analytics layer that starts as **one agent
  with strong tools**. Up to **3 specialist sub-agents** is a ceiling for later DLC,
  added only if separation of duties is needed.
- **Why:** Industry-standard and explainable; a single agent is cheaper, faster and
  easier to debug.
- **Trade-offs:** Medallion + semantic layer add upfront work. Guardrails could feel
  strict for a solo project, so they start strict and are tuned using the golden eval
  set's false-block rate.
- **Note:** Agents are *evaluated* against the golden eval set, not *trained* on it.
  Using eval questions for tuning prompts would leak the test.
- **Constraint:** No sub-agent is added without a new ADR stating why one agent failed.
