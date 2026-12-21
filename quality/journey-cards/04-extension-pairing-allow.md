# Journey Card: Add Visaly to Chrome, pair, Allow

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
The candidate in their own Chrome profile.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- Folder ready
- Load unpacked
- Code shown in app, copied, pasted
- Code saved (green proof)
- Allow clicked by candidate
- Declined/partial (still works)

## Success observer
Extension says hello from the real profile; shipped permissions stay optional until Allow.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_extension_journey_render.py, tests/test_bit80_pairing_wake.py
