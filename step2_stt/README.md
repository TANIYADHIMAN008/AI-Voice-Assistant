## Noise experiment

Tested microphone recognition under different background-noise conditions.

| Condition | Language | Sentences correct | Avg confidence | Notes |
|---|---|---|---|---|
| Quiet room | English | 1/1 observed | N/A | Correctly recognized: "Hi I hope you are doing great." |
| Quiet room | Hindi | 1/1 observed | N/A | Correctly recognized: "आप कैसे हैं" |
| Fan at full speed | English | 0/1 fully correct | N/A | Recognized some words but added and changed words. Noise threshold: 71. |
| Fan / TV / music on | Hindi | Not tested | N/A | — |
| Far from the mic (2 m) | English | Not tested | N/A | — |

**Observation:** Speech recognition worked well in a quiet room. With the fan running at full speed, the system still detected speech, but transcription accuracy decreased. Google did not provide confidence scores in these tests, so confidence is recorded as N/A.

**Note:** These are initial observations, not a controlled accuracy benchmark. More repeated trials are needed for reliable comparisons.

Tips: Try `--fixed-threshold` values and `--calibrate 2` in noisy rooms. Use `--save-wav` to replay what the microphone captured.