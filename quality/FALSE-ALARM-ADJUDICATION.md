# Sentinel false-alarm adjudication (bit85)

Recorded runs so far: quality/sentinel-stats.json (13 screens/class,
0 findings). With zero findings the false-alarm rate is undefined
(null), not 0% — claiming 0% would be a false success signal.

Process when a finding occurs:
1. Finding is recorded with screen, class and evidence (record_run).
2. A human (not the builder of that screen) adjudicates: real bug or
   false alarm, with a written note.
3. False alarms are recorded only via
   `sentinels.py --false-alarm <class> --note "..."`, which appends
   the note and recomputes false_alarm_rate = false_alarms/findings.
4. Rate above ~2% (Framework v5) means refine the sentinel with
   owner approval — never silently disable it.
5. Adjudicated false alarms become Bug Museum exhibits so the
   refinement is regression-tested.

UNPROVEN: measured false-alarm rate (no findings yet to adjudicate);
rate on owner-machine screens.
