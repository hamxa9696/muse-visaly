# Journey Card: First-run set-up

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
A new person, non-technical, on their own Mac or Windows PC.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- Checking (words, not a wordless spinner)
- Needs you (one plain action)
- Waiting on helper
- Done with proof
- Not ready, plainly

## Success observer
Each Done row shows proof from a system check; the person reaches documents without a terminal.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_journey_render.py, tests/test_bit82_qa_fixes.py
