# Journey Card: Connect writing helper

Status: DRAFT — awaiting product-owner walkthrough approval (Framework v5
Gate D cannot pass on this card until approved; hash below locks the draft
so silent drift is detected).

## Person
The candidate signing in to Claude/Codex themselves.

## Journey
Start from the app's own entry point for this journey and finish at the
observer below, on the candidate's own computer and Chrome where relevant.

## States
- Not installed
- Installed, not signed in
- Ready
- Slow (timer moves)
- Failed plainly

## Success observer
Writer health words match the real CLI state; no password is ever asked for.

## Failure in plain words
Every failure names what happened and the one next step. No raw codes,
no [object Object], no false Done, no silent fallback or truncation.

## Never
Never passwords, CAPTCHA/robot-check bypass, or auto-submit. Submit is
always the candidate's own click.

## Evidence tests
tests/test_bit70_writer_discovery.py, tests/test_bit71_writer_errors.py
