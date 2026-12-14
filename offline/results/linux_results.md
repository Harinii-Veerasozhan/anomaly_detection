# Linux auth log analysis (LogHub Linux, unlabelled)

4,765 active minutes, 25,456 events, 3,940 failed logins.

| Detector | Minutes flagged |
| --- | --- |
| Rule: more than 10 failed logins/min | 60 |
| Isolation Forest | 763 |
| Both (= HIGH in the live system) | 60 |

## Most anomalous minutes (Isolation Forest)

| Minute | Events | Failed logins | Unknown user | Remote hosts | Rule | HIGH |
| --- | --- | --- | --- | --- | --- | --- |
| Oct 04 06:40 | 38 | 19 | 19 | 1 | yes | yes |
| Aug 29 07:23 | 50 | 50 | 0 | 1 | yes | yes |
| Aug 02 05:53 | 32 | 16 | 16 | 1 | yes | yes |
| Feb 20 12:14 | 32 | 16 | 16 | 1 | yes | yes |
| Jan 13 17:47 | 32 | 16 | 16 | 1 | yes | yes |
| Jul 10 16:02 | 46 | 46 | 0 | 1 | yes | yes |
| Jan 26 12:22 | 514 | 0 | 0 | 0 | - | - |
| Oct 15 15:50 | 40 | 40 | 0 | 1 | yes | yes |
| Jun 09 06:06 | 246 | 0 | 0 | 0 | - | - |
| Sep 19 05:57 | 230 | 0 | 0 | 0 | - | - |
| Jun 10 11:31 | 214 | 0 | 0 | 0 | - | - |
| Sep 28 09:10 | 205 | 0 | 0 | 0 | - | - |
| Sep 25 14:06 | 31 | 31 | 0 | 1 | yes | yes |
| Oct 25 10:08 | 185 | 0 | 0 | 0 | - | - |
| Aug 29 07:22 | 30 | 30 | 0 | 1 | yes | yes |

No ground-truth labels exist for this log, so precision and recall cannot be computed.
