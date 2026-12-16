# Local vision models for rescue: evaluation and decision (Bit 17)

Vision rescue (Bit 8) sends a crop of one drawn control to the candidate's
own writer CLI. Bit 17 asked whether a small local vision model should
replace or back up that path on an 8 GB Mac/Windows computer, offline,
with no mandatory download. Sizes/licences below were checked 2026-12-16
against public model listings; re-check before relying on them, they move.

## Candidates

| option | size | licence | runtime | notes |
|---|---|---|---|---|
| Moondream2 (1.9B) via Ollama | ~1.7 GB download | Apache 2.0 (v2; later previews differ — pin v2) | Ollama, Mac/Windows | Edge VLM with some spatial grounding; 2K context is enough for one crop + JSON reply. Runtime memory is more than the download. |
| SmolVLM2-500M | ~0.4–1.8 GB depending on build | Apache 2.0 | llama.cpp/transformers; Ollama support varies | Smallest credible option, but the weakest reader; coordinate grounding at 500M is the open question the bench must answer. |
| SmolVLM2-2.2B | ~1.2 GB quantized, ~5 GB GPU RAM unquantized for video | Apache 2.0 | llama.cpp GGUF | Better OCR/document reading; on 8 GB shared memory with browser + writer running, headroom is thin. |
| Qwen2.5-VL-3B | ~3.2 GB Ollama download | **Qwen Research (non-commercial)** for 3B — not Apache | Ollama/llama.cpp | Strongest grounding of the small set, but the 3B licence rules it out as a shipped default; 7B is Apache but ~6 GB, too heavy beside everything else on 8 GB. |
| OmniParser v2 (detector + captioner) | ~0.5–1.3 GB weights | MIT for current `icon_detect_v3` + caption weights; older detector AGPL — pin current | PyTorch/ONNX, Mac/Windows | Purpose-built UI element detection, but it detects/captions elements; it does not read the question or choices as text (needs OCR pairing), and adds a heavy runtime stack for a rare leftover. |

## Decision

**No bundled or mandatory local model.** The writer path stays primary.
What Bit 17 ships instead:

1. **The benchmark** (`ja forms vision-bench`): 32 labelled drawn-control
   cases scored through the real guardrails. `--writer` measures the
   candidate's writer; `--local` measures a local model. Unsafe clicks
   must be zero; that number, on the candidate's own computer, is the
   trust decision — not a vendor benchmark.
2. **An optional local proposer** for a model the candidate already runs
   themselves: set `VISALY_LOCAL_VISION_MODEL` to an Ollama model name
   (e.g. `moondream:v2` after `ollama pull moondream:v2`, their choice,
   their download). Visaly talks only to Ollama on this computer
   (localhost enforced in code; a non-local endpoint is refused), sends
   the same crop-only picture, and falls back to parking honestly when
   the model is absent or errors. It is used only when no writer vision
   is available.
3. **Guardrail hardening from the bench's perturbation stubs**: per-kind
   confidence floors, edge-point and close-choice rejection, wrong-
   question label rejection, rating order, slider-scale monotonicity,
   dropdown opening-click confidence, learned-click bounds, and a
   confirmation look after a choice click (state changed is not enough —
   the *right* choice must show selected, or it parks and never learns).

## Running the bench on the candidate's computer

```text
ja forms vision-bench                      # stub guardrail proof
ja forms vision-bench --writer             # score the writer CLI
VISALY_LOCAL_VISION_MODEL=moondream:v2 ja forms vision-bench --local
```

Bench images are fictional drawn controls rendered locally; no candidate
answer is in them. With `--writer`, crops go to the candidate's own
writer exactly as in a real rescue. With `--local`, nothing leaves the
computer.

## Limits

Stub scores prove guardrails, not eyesight. Real writer/local quality is
only proven by running `--writer`/`--local` on the candidate's machine
(and, ultimately, live forms in Bit 11/12). Geometry errors no validation
can see (points pulled to centre, swapped choices) are measured by the
bench and mitigated live by the confirmation look, not eliminated.
