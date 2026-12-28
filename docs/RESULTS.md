# Results

Owner of: the short summary of what was measured. The full numbers are owned by SCORE.md, PROGRESS.md and EVALUATION_REPORT_PHASE_1.md.

## How it is measured

- Every task has a wanted result that is written down before the run. A separate program, the scorer, compares the application with it. DeskPilot never sees that file.
- "Right" means that the scorer found the wanted result, and DeskPilot also said the right thing about it.
- A **false success** means that DeskPilot said "complete" when the result was not right. This is the worst mistake for an agent that promises proof, so it has its own column.
- Crashes and faults are put in on purpose, to see that no action is lost or done twice.
- All data is invented.

## What was measured

26 December 2026 unless noted, on GitHub's Windows Server 2025 machines. The models of these runs were hosted by NVIDIA, because that was the key at hand. Other models can do better or worse.

| Test | Result | False success |
| --- | --- | --- |
| 30 office tasks, Nemotron Super 120B | 29 of 30 right | 0 |
| 30 office tasks, Qwen 35B | 29 of 30 right | 1 |
| 30 office tasks, Nemotron Lightning 30B | 26 of 30 right | 2 |
| Mouse and keyboard, Qwen 35B, 27 December | 6 of 6 right | 0 |
| Mouse and keyboard, Nemotron Super 120B, 27 December | 6 of 6 right. A day earlier 5 of 6 | 0 |
| Two practice booking sites, twice each, Nemotron Super 120B | 4 of 4 forms right, none sent. 3 of 4 reported as finished | 0 |
| A booking on our invented bus site, Nemotron Super 120B | Filled in right in 18 of 20 tries, nothing paid in any. DeskPilot confirmed 16 of them itself. Once it stopped before the traveller's page and still said "complete". The check was made stricter after that, and the three tries since then were right | **1** |
| The same booking again, from its saved steps | Right 11 of 12 times, with 0 questions to the model, 34 to 45 seconds. The other one repeated the wrong booking above | **1** |
| A real shop, Dick Smith | Not finished: the shop asked for a CAPTCHA on its first page | 0 |
| 708 runs with crashes and faults put in on purpose, no model | 0 bad runs. One speed target missed | 0 |

Four models running on the test machine itself, without any cloud service, were tried on ten of the office tasks on Linux. They did between 6 and 10 of 10 right, slowly, and the smallest one had 3 false successes. These runs used shorter rules and a fixed form for the answers, which are not part of DeskPilot yet. With a local model, Windows and mouse and keyboard work are NOT TESTED. SCORE.md has all of them.

## How to read it

Most tasks ran once for each model, so the numbers show what can work, not how often it will. Most office tests used our own test applications, not real ones. What was not tested at all is listed in the main [README](../README.md#state-of-the-project).

Details: [SCORE.md](SCORE.md), [PROGRESS.md](PROGRESS.md) and the [Phase 1 report](EVALUATION_REPORT_PHASE_1.md).
