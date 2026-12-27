# Product requirements

Owner of: what DeskPilot must do, for whom, and what it must not do.

## 1. Product

DeskPilot is a free, local-first Windows agent. The user tells it in a window what they want, and makes that window small while they work. DeskPilot plans the work, does it in the background, proves what it did, and asks when a decision belongs to the user. With each cycle of teaching and correction it needs less help.

**First user:** a small-business operator who matches spreadsheets against a CRM, creates missing customers, adds follow-up tasks and drafts emails.

**Headline measure:** false success rate, defined in VERIFICATION_AND_EVIDENCE.md.

## 2. Requirements

| ID | Requirement | Phase |
| --- | --- | --- |
| P-1 | The agent only proposes. The harness is the only part that can reach an application driver | 1 |
| P-2 | “Done” is reported only with grade A or B evidence | 1 |
| P-3 | High-risk actions need a person's approval of the exact action | 1 |
| P-4 | Stop works even when everything else is frozen | 1 |
| P-5 | A crash never causes a blind repeat | 1 |
| P-6 | Sensitive data is hidden on the computer before anything reaches an outside model | 1 for text, first vision use for images |
| P-7 | DeskPilot opens as a full window: the task, its steps and their proof, earlier tasks, saved and planned ones, and the settings, all in large text. “Make small”, closing it or starting a task turns it into a thin bar with the current step and Stop. A click on the bar opens one line to write in, or the full window again (changed by Varshith Muthu on 27 December 2026; before, there was only a floating button) | 2 |
| P-8 | Work runs in the background where the application allows it, with DeskPilot's own labelled pointer showing real actions | 2, 4 |
| P-9 | The user can connect any AI model: a well-known service or any service with an OpenAI-style address, with their own key, or a model on their computer | 2 |
| P-10 | DeskPilot records the user only while they teach it or step in, in one window they choose | 5 |
| P-11 | A correction becomes a tested, approved new version of the workflow | 5 |
| P-12 | MCP tools follow the same rules as built-in tools | Rules in 1, connections in 6 |
| P-14 | A task can be spoken as well as typed, in English, Telugu, Kannada and Hindi. Speech through the user's own AI service is offered first, without a download, and is off until they switch it on. Speech on the computer, for free, is the private choice. More languages can be chosen. Asked for by Varshith Muthu on 26 December 2026, online first on 27 December | In the first whole version, see VOICE.md |
| P-15 | The AI model does a task the first time. A proven task is then saved by itself, and the same task runs again from the saved steps, without the model while they fit. The user can switch this off and forget each one. Asked for by Varshith Muthu on 26 December 2026 | 5 |
| P-13 | No mandatory paid service, and no model training | All |

## 3. Not included

Unsupervised payments or banking, CAPTCHAs and two-factor codes, control of elevated applications, promises about “any application”, cloud orchestration, and multi-agent frameworks.

## 4. Honest limits shown to the user

- Stop cannot recall an action that an application has already accepted.
- Secret detection can miss something.
- Some applications work only in the foreground, and some cannot be verified. DeskPilot says which.
- Some outcomes cannot be known. DeskPilot reports them as uncertain and does not guess.
