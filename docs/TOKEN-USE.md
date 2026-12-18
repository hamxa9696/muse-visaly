# Writer token use — minimal by default

Every Codex call carries about **14,000 fixed input tokens** (measured,
codex-cli 0.171, tools off) before Visaly's prompt. So the cheapest call
is the one never made, and the second cheapest is a batched one.

## Where calls happen
- CV + cover letter: one structured call per batch of up to 5 jobs
  (`writer/cloud.py`), fixed candidate facts + examples + per-job ad/plan.
  A repair call only for jobs failing checks; a timeout retries once.
- Profile compile / KB / bridges / strategy / reviews: `hosts.ask` with
  document payloads (profile capped 32k chars).
- Screening: deterministic first; AI only for leftover required questions,
  batched 20 short / 5 essays. Salary, details, common answers: small tier.
- Prepare-ahead answering is OFF unless `VISALY_PREPARE_AHEAD=1`.

## Minimal defaults (routing.yaml)
- Codex standard = low effort; top = medium; small = light model, low.
- `parallel_writes: 1` — jobs batch into one call, sharing the fixed
  candidate section and the 14k overhead (slower, far cheaper).
- One validation attempt (top tier retries); salvage keeps usable answers.
- Exact-prompt result cache; per-call cap 32k estimated input tokens and
  a 250k/day recorded-estimate budget guard (`hosts.budget_guard`).

## Measured fixture (rich profile, ~6k-char ad)
- 1 job alone: ~17.7k input tokens incl. overhead.
- 5 jobs one call: ~4.8k input tokens per job incl. overhead.
- Output per job: letter + CV text, roughly 1.0–1.3k tokens, plus
  reasoning (low effort now).
