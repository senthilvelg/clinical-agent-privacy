# Draft for Harbor — MedAgentBench rejects equivalent UTC timestamps and glucose units

**Status** Unpublished. Reproduced locally against the [pinned Harbor adapter](https://github.com/harbor-framework/harbor/tree/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench) on December 10, 2026. The report concerns the adapter's behavior. We have not established where the checks originated.

## Minimal reproductions

1. For the latest-glucose task, use a synthetic observation with value 123 mg/dL. Keep history empty. The reference accepts `[123.0]` and rejects `["123 mg/dL"]`. Both are JSON lists. The task instructions we checked did not specify a unitless number.
2. Start with passing blood pressure and referral submissions. Keep the accepted POST and all other fields unchanged. In the observation's `effectiveDateTime` or referral's `authoredOn`, replace `2023-11-13T10:15:00+00:00` with `2023-11-13T10:15:00Z`. The timestamp represents the same instant, yet the reference rejects the submission.

## Requested behavior

Accept these equivalent representations or explicitly document an exact output requirement. Keep rejecting wrong values, wrong units, different times and invalid writes. We can provide synthetic regression cases without patient records.

## Local evidence

We replayed 864 saved answer payloads across the three affected task families through the pinned evaluator before and after local normalization. For glucose, a synthetic single observation supplied the numeric reference from the saved verifier output. This isolates answer comparison. It does not retest retrieval, server persistence or Docker execution.

| Result | Trials |
|---|---:|
| Passed both versions | 593 |
| Rejected originally, passed with glucose units normalized | 136 |
| Rejected originally, passed with UTC spelling normalized | 81 |
| Rejected both versions | 54 |
| Passed originally, rejected after normalization | 0 |

The original verdicts matched the saved rewards. This is a retrospective diagnostic on the affected study, not an independent evaluation.
