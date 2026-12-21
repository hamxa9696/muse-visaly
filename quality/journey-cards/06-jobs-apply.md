# Journey Card: Find jobs and prepare applications

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
The candidate choosing roles/countries and salary floor.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- No jobs yet (honest empty)
- Jobs newest-first in tier
- Invalid salary refused plainly
- Preparing
- Needs you / sent

## Success observer
Salary saved is the salary typed, or a plain error; unknown ids refuse plainly.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_journey_render.py, tests/test_bit82_qa_fixes.py
