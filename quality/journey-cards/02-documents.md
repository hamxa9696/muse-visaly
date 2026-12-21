# Journey Card: Add CV and documents

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
The candidate with real files, some hostile or oversized.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- Empty
- Reading
- Sorted with kind/confidence
- Duplicate (same)
- Cut at reading limit (warning)
- Refused plainly

## Success observer
Documents list shows kind and any warning; nothing is silently truncated or overwritten.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bit62_documents.py, tests/test_bit82_qa_fixes.py
