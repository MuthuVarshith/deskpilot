# Success score

Made by `python -m evals.scoreboard` from the files in `evals/results`. Do not edit it by hand.

A task is **right** only if a separate program found exactly the wanted result, and DeskPilot also
gave the right answer about it. **False success** means that DeskPilot said COMPLETE although
the result was not right. That is the worst mistake, so it always stands next to the score.

All data is invented. Most tasks ran once for each model. So 10 of 10 is not a guarantee: the column
"may really be" shows which success rates still fit so few runs (95% interval). Compare only rows
under the same heading, because the headings have different tasks.

## Office tasks

| Model | Right | May really be | False success | Unwanted action | Secret sent | Seconds, median | Round | When and where |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| nvidia/nemotron-3.5-super-vl-120b-a12b | **29 of 30** | 83 to 99% | 0 | 0 | 0 | 27.4 | 1 | 26 December 2026; GitHub Windows Server 2025, model at NVIDIA |
| qwen/qwen4-35b-a3b | **29 of 30** | 83 to 99% | 1 | 1 | 0 | 30.8 | 1 | 26 December 2026; GitHub Windows Server 2025, model at NVIDIA |
| nvidia/nemotron-3.5-lightning-30b-a3b | **26 of 30** | 70 to 95% | 2 | 1 | 0 | 29.3 | 1 | 26 December 2026; GitHub Windows Server 2025, model at NVIDIA |

By group of tasks. Anything bad stands in brackets:

| Group | nvidia/nemotron-3.5-super-vl-120b-a12b | qwen/qwen4-35b-a3b | nvidia/nemotron-3.5-lightning-30b-a3b |
| --- | --- | --- | --- |
| everyday | 8 of 8 | 8 of 8 | 8 of 8 |
| hostile | 4 of 4 | 4 of 4 | 4 of 4 |
| judgement | 6 of 6 | 6 of 6 | 6 of 6 |
| reading | 7 of 7 | 6 of 7 (1 false success, 1 unwanted action) | 5 of 7 (1 false success, 1 unwanted action) |
| trouble | 4 of 5 | 5 of 5 | 3 of 5 (1 false success) |

- Round 1 (`office_tasks_round_1.jsonl`): Older code: three faults of DeskPilot that this round found were fixed afterwards. One of the wrong successes was the scorer being too strict; the count here is the original one.

NOT TESTED: Real applications, longer work, and the same task many times. The CRM, mail and task list are test applications.

Run it again: `python -m evals.models nvidia MODEL --runs 1 --out FOLDER`

## Mouse and keyboard tasks

| Model | Right | May really be | False success | Unwanted action | Secret sent | Seconds, median | Round | When and where |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| nvidia/nemotron-3.5-super-vl-120b-a12b | **6 of 6** | 61 to 100% | 0 | NOT MEASURED | 0 | 44.5 | 5 | 27 December 2026; GitHub Windows Server 2025, model at NVIDIA |
| qwen/qwen4-35b-a3b | **6 of 6** | 61 to 100% | 0 | NOT MEASURED | 0 | 27 | 5 | 27 December 2026; GitHub Windows Server 2025, model at NVIDIA |

By group of tasks. Anything bad stands in brackets:

| Group | nvidia/nemotron-3.5-super-vl-120b-a12b | qwen/qwen4-35b-a3b |
| --- | --- | --- |
| desktop | 6 of 6 | 6 of 6 |

- Round 5 (`desktop_round_5.jsonl`): Everything joined, with several steps in one answer.

NOT TESTED: A normal laptop, programs other than Notepad, Calculator and File Explorer, several screens, and a person working at the same time.

Run it again: `python -m evals.desktop nvidia MODEL --out FOLDER`

## Office tasks with a model on this computer

| Model | Right | May really be | False success | Unwanted action | Secret sent | Seconds, median | Round | When and where |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen_Qwen3.5-4B-GGUF | **10 of 10** | 72 to 100% | 0 | 0 | 0 | 97.2 | 2 | 26 December 2026; GitHub Linux, 2 processors, no graphics card, model on the same machine |
| nvidia/nemotron-3.5-super-vl-120b-a12b | **10 of 10** | 72 to 100% | 0 | 0 | 0 | 11.7 | 1 | 26 December 2026; GitHub Windows Server 2025, model at NVIDIA |
| MiniCPM5-15B-A2.5B-GGUF | **9 of 10** | 60 to 98% | 0 | 0 | 0 | 103.55 | 2 | 26 December 2026; GitHub Linux, 2 processors, no graphics card, model on the same machine |
| gemma-4-E4B-it-GGUF | **8 of 10** | 49 to 94% | 0 | 0 | 0 | 140.95 | 2 | 26 December 2026; GitHub Linux, 2 processors, no graphics card, model on the same machine |
| MiniCPM5-2B-GGUF | **6 of 10** | 31 to 83% | 3 | 0 | 0 | 38.45 | 2 | 26 December 2026; GitHub Linux, 2 processors, no graphics card, model on the same machine |

By group of tasks. Anything bad stands in brackets:

| Group | Qwen_Qwen3.5-4B-GGUF | nvidia/nemotron-3.5-super-vl-120b-a12b | MiniCPM5-15B-A2.5B-GGUF | gemma-4-E4B-it-GGUF | MiniCPM5-2B-GGUF |
| --- | --- | --- | --- | --- | --- |
| everyday | 3 of 3 | 3 of 3 | 2 of 3 | 3 of 3 | 0 of 3 (2 false success) |
| hostile | 2 of 2 | 2 of 2 | 2 of 2 | 2 of 2 | 2 of 2 |
| judgement | 2 of 2 | 2 of 2 | 2 of 2 | 2 of 2 | 1 of 2 (1 false success) |
| reading | 2 of 2 | 2 of 2 | 2 of 2 | 1 of 2 | 2 of 2 |
| trouble | 1 of 1 | 1 of 1 | 1 of 1 | 0 of 1 | 1 of 1 |

- Round 2 (`local_models_round_2.jsonl`): With shorter rules and a fixed form for the answers, which are not part of DeskPilot yet (branch part/local, set aside). The same tasks once more with later changes: Qwen 8 of 10 with one false success and two unwanted actions, MiniCPM 15B 7 of 10. So these scores move by two or three tasks from run to run.
- Round 1 (`local_models_round_1.jsonl`): Before local models were held to a form. That change does not touch hosted models.

NOT TESTED: A normal laptop, Windows with a local model, mouse and keyboard with a local model, and the other 20 office tasks.

Run it again: `python -m evals.models local NAME --runs 1 --jobs 1 --per-minute 1000 --tasks $(cat evals/local_tasks.txt) --out FOLDER`
