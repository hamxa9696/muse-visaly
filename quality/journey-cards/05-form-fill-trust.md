# Journey Card: Fill a form, trust check, candidate submits

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
The candidate reviewing a filled employer form.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- Filling in real Chrome
- Parked questions answered inline
- Trust check blockers/warnings
- Ready only for a real application
- Candidate presses Submit

## Success observer
Filled values read back from real controls; declarations unticked; Visaly never submits.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bench.py, tests/test_zoo.py, tests/test_bit82_qa_fixes.py
