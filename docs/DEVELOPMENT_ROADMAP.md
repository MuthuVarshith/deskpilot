# Development roadmap

Owner of: order of work, open questions and the risk register.

Varshith Muthu approved this revision on 25 December 2026 (UTC). **Phase 1 is built, passed on Linux and approved by Varshith Muthu.**

## 1. Phase 1

| Step | Builds | Proves before moving on |
| --- | --- | --- |
| 1.1 Core contracts | Typed actions, state machine, event log, replay, crash reconciliation rules, operation IDs and effect keys, fingerprint | Every transition not in the table is refused. Replay equals live state at every crash point |
| 1.2 Policy and security | Action broker, independent risk, approval engine, Stop supervisor, local communication, MCP trust rules with a fake server | G-3, G-4 and G-10 on Linux; G-9 on Linux |
| 1.3 Test applications | Mock CRM, mail and tasks, hidden truth, faults, four target modes | The mocks misbehave exactly as asked, checked against the truth record |
| 1.4 Execution and verification | Dispatch, read-back, grades, idempotency, retry limits, UNCERTAIN handling | G-1, G-2, G-6 |
| 1.5 Data security | Model gateway with a fake provider, classification, text redaction, outbound audit, planted-secret tests. Screenshot privacy stays a design | G-5 |
| 1.6 Scripted evaluation | Full spreadsheet workflow, crashes everywhere, approval changes, hostile content, unauthorised attempts, reports | All ten gates, G-7 and G-8 included |

Two notes on order:

- Step 1.1 defines the reconciliation rules, but they can only be proven with the mocks in 1.3 and the verifier in 1.4.
- Steps 1.1 and 1.2 use a small built-in test driver, so they do not wait for the mock applications.

Windows versions of Stop and local communication are written in 1.2. They count only after W-1 and W-2 have run on Windows.

**Stop for review at the end of Phase 1.** A real model is connected only after the gate passes.

## 2. Later phases

| Phase | Content | Depends on |
| --- | --- | --- |
| 2. First real agent | NVIDIA and Gemini, Playwright, floating button | Phase 1 gate, model probes, W-5, W-6 |
| 3. Evaluation | 30 scenarios with real models | Phase 2 |
| 4. Windows applications | Chosen driver, first use of vision | W-3, W-4, W-8, screenshot tests |
| Voice (right after the first mouse and keyboard version) | Speak a task in English, Telugu, Kannada or Hindi, see section 2a | The panel |
| 5. Learning cycle | Teaching, versions, corrections | Phase 4 for desktop workflows |
| 6. Open harness | MCP client and server | Phase 1 trust rules |
| 7. Release | Installer, replay viewer, documentation | W-7 and all gates |

**Order changed by Varshith Muthu on 26 December 2026.** Mouse and keyboard control was moved forward, before the repeated model tests of Phase 3. The first round of those tests is done (90 runs, three models); five runs for each task are still open.

### 2b. How the rest is built: a whole version first, then rounds

On 26 December 2026 Varshith Muthu asked why all phases could not be built at once and then improved, because testing one alone takes too long, and left the way of building to Claude. So:

1. **First whole version.** A thin version of every remaining part, joined to mouse and keyboard: voice, learning, tool connections and the installer. One test runs through all of it, including one task given in Telugu.
2. **One review** by Varshith Muthu when that works.
3. **Rounds.** Each round improves the weakest parts, measured, and ends with a review.

Quick tests run on every change. The slow Windows runs are for larger steps (put `[quick]` in other commits). **The safety rules and their tests do not get thinner**: a part without its safety tests is not joined.

| Part | In the first whole version | Left for the rounds |
| --- | --- | --- |
| Voice | Microphone button, four languages, text shown before it starts | Spoken answers, noise, accuracy |
| Learning | Save a proven task (since 26 December 2026 by itself) and run it again with new inputs; keep a typed or spoken correction for the next run | Watching the user do a step in one window |
| Tool connections | One MCP server that the user adds, under MCP_TRUST_MODEL.md | More servers, sign-in |
| Installer | One file for the user's own account, not signed | Signing, updates, size |

**State, 26 December 2026:** all of these are built and joined, and one test ran through them on Windows, see PROGRESS.md.

**Saved by itself, decided by Varshith Muthu on 26 December 2026:** the model does every new task first, all finished tasks are saved automatically, and a repeat uses the saved steps. This replaces "save only what the user chooses to save". Rules: SYSTEM_ARCHITECTURE.md, section 6.

Varshith Muthu approved the first whole version on 26 December 2026 and chose websites as the next round. Order of the rounds; from the second on it is a proposal:

1. Booking on websites. The first version works on an invented bus site (PROGRESS.md). Now: the test through everything with a booking and a planned task in it, then one real site whose terms allow it, up to the payment, with a real model. Parts of a page inside a frame, also of another site, are read and used since 26 December 2026 (SECURITY_MODEL.md, section 10); on real sites this is NOT TESTED.
2. Use on a normal laptop by a person, with their own voice. Everything so far ran on test machines.
3. More applications, the new Notepad with tabs, and several screens.
4. The score over all tasks five times each, with time for each task beside it.
5. Saved tasks with a loop, such as “for each row in the sheet”.
6. A look at what OpenAI's desktop agent does, from public material only, and a ranked list of what is worth building.
7. A model on this computer. Set aside: the best small one did 8 to 10 of 10 office tasks and needed about 100 seconds for each, against 12 seconds at NVIDIA (SCORE.md).
8. A signed, smaller installer. Spoken answers were moved forward, see section 2a.

### 2a. Voice

Varshith Muthu asked for this on 26 December 2026: DeskPilot must listen to them, in English, Telugu, Kannada and Hindi.

| Step | Builds | Proves before moving on |
| --- | --- | --- |
| V-1 | A speech program that runs on the computer, compared on short recordings in the chosen languages. First candidate: Whisper (MIT licence, many languages). Faster ones such as Parakeet cover mostly European languages | Words right for each language, seconds on a normal processor, memory |
| V-2 | A microphone button and a shortcut in the panel. It listens only while it is held or switched on, and shows that it does | No sound is recorded at any other time, saved, or sent away |
| V-3 | The heard text appears in the input line and can be corrected before it starts | A misheard word never starts a task unseen |
| V-4 | A conversation that the user switches on: DeskPilot reads back what it heard, starts if nobody objects, takes corrections while it works, and answers aloud | An unread-back, doubtful or withdrawn sentence starts nothing. No spoken word answers an approval (`tests/test_32_talk.py`) |

Varshith Muthu asked for the live conversation on 26 December 2026. **Hearing still starts nothing with the microphone button.** Only in a conversation that the user switched on does a sentence start a task, after it was read back and nobody objected. The rules are in SYSTEM_ARCHITECTURE.md, section 8.

Proposed limits, until Varshith Muthu says otherwise: a spoken “yes” does not approve a risky action, because another voice or a video could say it. “Stop” may be spoken. The spoken text is hidden from outside models by the same rules as typed text.

## 3. Open questions

| ID | Question | Needed by | Recommendation |
| --- | --- | --- | --- |
| Q-1 | Where do Windows checks W-1 and W-2 run? | Answered | GitHub Actions. The repository is public since 27 December 2026, decided by Varshith Muthu |
| Q-2 | Where does the driver comparison run? | Phase 4 | Decide then; it needs a real Windows desktop |
| Q-3 | Which SQLite does Python for Windows include? | Answered | 3.50.4 with Python 3.13.17, which is too old. DeskPilot loads the official 3.55.0 library |
| Q-4 | Do injected events keep DeskPilot's marker in raw input? | Foreground mode | W-3 |
| Q-5 | How often do real applications accept background actions? | Phase 4 | W-8. This decides how invisible DeskPilot can be |
| Q-6 | Which free models support tool calling well enough today? | Phase 2 | Live probe with Varshith Muthu's own keys |
| Q-8 | Which languages will be spoken? | Answered | English, Telugu, Kannada and Hindi (Varshith Muthu, 26 December 2026) |
| Q-7 | Can the agent host run in a restricted token or AppContainer? | Before release | A hardening experiment |

## 4. Risk register

| ID | Risk | Likelihood | Impact | Response |
| --- | --- | --- | --- | --- |
| R-1 | Few applications accept background actions | High | High | Capability registry, honest foreground mode, Playwright for web work |
| R-2 | Many desktop actions cannot reach grade B, so they stay UNCERTAIN | High | Medium | Prefer APIs and files for read-back; tell the user before starting |
| R-3 | Secret detection misses something | Medium | High | Two layers, block when unsure, published miss rate, invented data in development |
| R-4 | A target has no way to prevent duplicates | Medium | High | UNCERTAIN, a person decides |
| R-5 | The harness takes much longer than expected | Medium | High | Strict steps with gates; screenshots and real MCP stay out of Phase 1 |
| R-6 | Free model terms or limits change | High | Medium | Provider interface, probes, local model option |
| R-7 | Linux results are mistaken for Windows results | Medium | High | Separate columns; NOT TESTED by default |
| R-8 | Too many approvals make people click without reading | Medium | High | Ask only for real risk; show exact values; measure approval time |
| R-9 | Six process types use too much memory | Medium | Medium | Measure early, start workers when needed |
| R-10 | pywinauto is not maintained | Medium | Low | Replaceable driver interface |

Likelihood and impact are judgements, not measurements.

## 5. Assumptions

1. The mock applications represent the failures that matter. Real ones will show others.
2. The user's Windows account is not already compromised.
3. The operating system and drive flush data when asked.
4. A target's declared settle time is right. If it is wrong, a late save can cause a wrong FAILED.
5. The user reads an approval before giving it.
6. Free model access remains good enough for development.
