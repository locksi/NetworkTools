# Independent end-to-end suite

Separate from `e2e/browser_acceptance.py` (which is kept as a regression test and asks the application
for expected answers). This suite imports nothing from the application and changes state only through
the visible interface. Expected outcomes are its own: `expect.py` (28 laboratories) and
`answers.json` (answers to the 198 module questions, worked from networking principles).

    python e2e/independent/run_labs.py      # 28 labs: untouched and wrong networks fail, correct ones pass
    python e2e/independent/run_academy.py   # 18 modules, 198 questions, assessment locks, persistence
    python e2e/independent/run_faults.py    # repairs troubleshooting scenarios until all 14 fault types are met

Each starts its own server and temporary database, exits non-zero on failure and writes a report to
`--out`. Reports from the last committed run are in `reports/`. Lab and fault instances are
randomised, so a run does not repeat exactly.

Limits: the suite was written by the same author as the application, after reading its lab briefs, so
it is independent in code and data but not a second person's judgement. The repairer for
troubleshooting applies the whole documented design rather than diagnosing fault by fault.
