# System architecture

Owner of: components, how they connect, routes and the capability registry.

**The agent has no permission of its own. It proposes actions, and the harness is the only component allowed to reach application drivers.**

## 1. Components

```mermaid
flowchart LR
    U([User]) --> D[Desktop shell<br/>window, bar, pointer]
    U -. Stop .-> S[Supervisor]
    D --> C
    A[Agent host<br/>scripted or model] -->|proposal| C
    A -->|masked request| MG[Model gateway]
    MG --> P[(The AI model the user connected)]
    subgraph C[Core]
        direction TB
        PE[Policy and approvals] --> AG[Action gateway]
        AG --> V[Verifier]
        R[Capability registry] --> AG
        V --> L[(Event log)]
    end
    AG --> W[Acting workers<br/>API, browser, desktop, files]
    V --> RW[Read-back workers]
    W --> X[(Applications)]
    RW --> X
    S -->|starts, ends| W
    S -->|starts, ends| RW
    S -->|starts| C
```

| Component | Job | Details |
| --- | --- | --- |
| Supervisor | Starts everything, owns Stop and the desktop lease | SECURITY_MODEL.md |
| Core | Policy, approvals, log, routing, verification | ACTION_EXECUTION_CONTRACT.md |
| Model gateway | The only exit to model providers | MODEL_GATEWAY.md |
| Agent host | Plans and proposes | This document, section 2 |
| Workers | One driver each, replaceable | SECURITY_MODEL.md |
| Desktop shell | Shows state, collects approvals | PRODUCT_REQUIREMENTS.md |

## 2. The agent

A scripted agent in Phase 1 and a model planner in Phase 2 use the same interface. Both receive the task, masked observations, the allowed tools and past results. Both return a proposal, a question or “finished”. A claim of “finished” does not complete the task. The core does that, from the evidence.

The model planner (`agent_host/planner.py`) works one action at a time: the model sees the request, the tools and the masked results so far, and answers with one action. It may name up to 12 further steps in the same answer, and some exact commands need no model at all (section 9). It ends when the model says so, also together with a last `desktop.check` or `web.check` that is then proven and shows nothing new, when the model gives no usable answer, when the same failed proposal comes 3 times, when Stop is pressed, or after 60 steps. An action that FAILED with the effect ABSENT may be proposed once more, as the contract allows. The core decides whether a person must approve that.

**What COMPLETE means.** Every action the agent took was proven, and it did not give up. It does not prove that the agent did everything the user asked: a model can finish too early. The user is therefore shown the list of what was done. How often a model finishes too early is measured in Phase 3.

One planner is enough. No multi-agent framework is used.

## 3. Life of an action

1. The agent proposes.
2. The core validates the schema, arguments and target identity.
3. Policy assigns risk, and allows, asks or refuses.
4. The router picks a route that can be verified.
5. If needed, the user approves the exact fingerprint.
6. The intention is saved.
7. Everything is checked once more, and the start of dispatch is saved.
8. One worker acts.
9. A different worker reads the result.
10. The core grades the evidence and saves the outcome.

## 4. Capability registry

For each supported application, the registry holds:

| Item | Example |
| --- | --- |
| Identity | Signed publisher and path for a program; exact origin for a website |
| APIs | Name, version, access available |
| MCP tools | Approved servers and tools |
| Browser accessibility and DOM | Usable roles and stable names |
| UI Automation patterns | Per element type, CONFIRMED, FAILED, NOT_REPORTED or UNTESTED |
| Foreground needs | None, sometimes, always |
| Verification interfaces | Read route and best grade for each action |
| Known limitations | Plain text, shown to the user |

Entries belong to one application version and expire when it changes. Discovery is read-only and cannot approve itself: a new application starts with no permission.

## 5. Choosing a route

1. List the routes the application supports for this action.
2. Remove any that is not CONFIRMED, not permitted, or has **no valid verification method**.
3. For a write, remove any whose best grade is below B. If none is left, the action is offered to the user to do by hand, or runs only with their approval and a warning that the result will be UNCERTAIN.
4. From the rest, take the first in this order: application API, browser DOM and accessibility, UI Automation, vision, coordinates.
5. Save the choice and the reason. The route is part of the approval fingerprint.

Speed is never a reason. If a route fails before sending, the next one needs a new proposal, and a new approval if one was required. If it may have been sent, there is no switch until the outcome is settled.

An MCP tool counts as an API route, with its lower evidence limit.

## 6. Learning cycle

Owner of these rules. Code: `core/learning/saved.py` (what is saved, and which saved task fits a request), `core/learning/place.py` (how a place on the screen or on a website is known again) and `agent_host/replay.py` (the repeat).

**A saved task is a list of proposals with slots for the user's own words.** Repeating it sends every step through the same gateway, approvals and verification as before. It needs no model while everything still fits.

**The model first, then the saved steps.** Varshith Muthu decided this on 26 December 2026; before that, only what the user chose was saved. A new task goes to the AI model, which decides each step. When it ended COMPLETE, DeskPilot saves its own steps by itself. When the same task is asked for again, typed, spoken or at a set time, the steps are repeated without the model, and the model takes over where they no longer fit.

**The switch** "Save finished tasks and use them again" is in the panel under Details, on at first, and kept in the database. Off means that nothing is saved by itself and no request is compared with saved tasks. Saving with the button "Save this task" and running from the list "Saved" work as before.

### What is saved

- Only from a task that is COMPLETE. The user can save any such task with the button.
- **By itself** only if a model was asked in that run, the steps can be repeated, the first one needs no model, and the request holds no secret. So a run that only repeated saved steps, and steps with a secret in them are not saved. An action that the user declined makes a task PARTIAL, so it is not saved either. An error while saving never changes the result of the task.
- **Not by itself: requests with a condition**, such as "if", "unless", "until", "every" or "all" outside quotes. Saved steps cannot look at what is there this time (see Limits). Such a saved task also never answers a typed request; the user can still run it from the list. The list of words is in English, Hindi, Telugu and Kannada and is not complete.
- The name is the request, shortened. A task with the same request gets a new version instead of a second entry, and only if its steps changed. The newest 5 versions are kept.
- **Not by itself: what only the talk explains.** A task that got spoken words while it ran is not saved by itself, because its steps belong to no single sentence. A task that began after other talk is not saved by itself either. A sentence that points back, such as “do it again” or “write that there”, is not compared with saved tasks when there was talk before it. The list of such words is in four languages and is not complete.
- At most 100 tasks. When the list is full, the one saved by itself that was not used for the longest time makes room. One that the user saved with the button is never dropped.
- The request, and the proven steps. Failed attempts and `desktop.look` are left out.
- **Inputs**: text in quotes, words with a digit, dot, slash or @, and words of the request that appear in an argument. The user can write new ones for each repeat.
- For a desktop step, the place: the element's role, its name, which of its equals it was, and how many windows were open. If there are equals, also its neighbours. For an answer such as "Yes" or "OK", also the question. For keys, which go to whatever is in front, all buttons, menus and fields of the window.
- For a step on a website, see "Websites" below.
- **Never saved**: an approval, a permission, a result, a picture, or a position on the screen. A task with a hidden secret in its request is not saved. If a step holds one, or an action may have changed something unproven, only the request is kept, and a model plans it again. Of a website task the steps before it are kept (see "Websites").

### Who decides each step

| Mark | Meaning | Examples |
| --- | --- | --- |
| NEVER | The step repeats without a model | Everything in it came from the user, or it is a fixed command such as Ctrl+S or the button "Save" |
| IF_CHANGED | It repeats only with the same inputs | The result that `desktop.check` looks for after a sum. With other numbers nobody knows it yet |
| ALWAYS | A model decides again each time | Text, numbers, files or list entries that are not in the request, so they may have been read. In other applications, also what comes after reading data |

### Websites

Varshith Muthu asked for this on 26 December 2026; before that, website tasks were not saved. The rules above hold, with these differences.

- **A proven beginning is enough.** The steps are kept up to the first one that is marked ALWAYS, holds a secret, or was not proven. There the model goes on. For applications on the desktop such a step still means that no steps are kept. If already the first step is of this kind, nothing is saved.
- **The place** is the element's role, name, visible text, state (such as ticked), the site of its frame, the heading above it, the address of the page, and what only the person could do on that page. Parts of the address with a digit, and long ones without a dash, are replaced by `*`, and everything after `?` is left out, so that no token is kept.
- **It must be the only one.** If two elements of the page have the same role and name, the step is not repeated, whatever stands around them. Nothing is chosen by its position. An equal in another part of a long page counts too.
- **Commands repeat**: a button or link that begins with a word such as Search, Continue, Next, Send or Verify, if no other one on the page begins with the same word. The list is `COMMAND` in `saved.py`.
- **Choices repeat only if the person named them**: the whole name stands in the request, or the name holds something that the person wrote in quotes or with capital letters ("Select seats on Night Star"), and no other element of that kind on the page holds it. A name with a number that is not in the request, such as a price, does not count, nor does a day alone, such as "15" in a calendar. A city that was typed into a field does not name a bus. Everything else that the model picked is ALWAYS: a bus, a seat, a price, a cookie choice.
- **Typed text and list options** repeat if they are in the request. A date typed as 2027-01-15 also repeats if the same request says "15 January 2027". "Tomorrow" does not. A text that is added behind another one repeats only into an empty field.
- **The address** repeats if it holds only the site, words, and values from the request. An address below the front page that was opened later in the task may come from a page, so it is ALWAYS.
- **A sign-in code, a sign-in and a CAPTCHA** are kept only as "the person does this now", and the person is asked each time. The code is in no step. If the page asks for something else this time, the model goes on.
- **What the last check looks for** may be a price or a number from the page. It repeats with the same request, and when it is not there, that is no success and the model goes on. With other words in the request, the model decides what to look for.
- **Waiting.** The browser worker waits for a page as always. If the element is not there, the page is read once more, and then the model goes on.

### Which request is the same

A wrong "yes" would do the wrong thing, and a wrong "no" only asks the model. So the whole request is compared. Only white space, capital letters, the two ways to write some letters (Unicode NFC) and a final full stop, question mark or exclamation mark do not count.

- A value may differ only if it stood in quotes and the new one stands in the same quotes at the same place, or if it is a word with a digit, dot, slash or @ and the new one is such a word of the same kind: a file with the same ending, a number written in the same way, an email address.
- A value stays fixed if it also stands in the steps in a form that would not change, such as the name of the application.
- Any other word that differs, is missing or was added means another task. So does a secret in the request.
- If two saved tasks fit, none is used.
- A saved task without steps (after a correction) is not repeated, but the model gets its correction.

### When a repeat ends

The next step is sent only if the last one was VERIFIED. A step on the desktop or on a website is sent only if its place on the new screen equals the saved one. If something was renamed, is missing, doubled, or stands in another row, nothing is pressed. The core then reads the window once more before it sends, as always. If the window has only lost the keyboard to another one in between, it counts as the same.

The reasons are STEP_NOT_PROVEN, SCREEN_LOOKS_DIFFERENT and NEEDS_A_DECISION. Who started it decides what comes next:

- **Run in the list "Saved"** promises "No AI model". So the user is asked whether the model may go on.
- **Found by DeskPilot** for a request that was typed, spoken or planned: the user asked for the task, so the model goes on without a question. It gets everything that was done and how it ended. All rules hold: nothing that may have been sent is repeated before the application was read, every step goes through the gateway, and approvals are asked again.

Without a yes, or without a model, the task ends as PARTIAL. If the run that was handed over ends COMPLETE, its steps, the repeated ones and the model's, become the next version. They are not saved if the model did something a second time that the saved steps had done already.

With "Show me the plan first", the saved steps are the plan. The lines are made by code, in English, without a model, and nothing starts before the yes.

After a restart the rest of the steps is lost, and the user is asked in the same way. Risky actions ask for approval in every repeat. COMPLETE needs the same evidence as the first time, for desktop work a proven `desktop.check` as the last step, for websites a proven `web.check`.

### Corrections

- What the user teaches is a sentence of up to 300 characters, at most 30 of them. The model gets it with the next task, masked like every other text. Sentences with a secret are refused.
- A correction to a saved task makes a new version without steps, so the model plans it again. When that run is COMPLETE, it becomes the next version, by itself or, with the switch off, when the user saves it. "Forget" deletes all versions.
- A correction after a task that was saved by itself drops its steps too, but counts for all tasks where it fits, like one after a task that was never saved.

### Limits

- A repeat does not understand conditions. "If the file says X, write Y" would be repeated as the steps of the first time. The final check proves only what it looks for. Therefore requests with a known word for a condition are not saved or repeated by themselves. A condition in other words is not noticed.
- A correction that counts for all tasks does not change the saved steps of other tasks. Forget those, so that the model plans them again.
- "Forget" does not stop DeskPilot from saving the same task again the next time. The switch does.
- A number clicked digit by digit is ALWAYS decided again. The same number sent as keys can repeat.
- A place with the same names but another meaning cannot be noticed.
- On a website the words for commands are mostly English, so in other languages the model is asked more often. A heading that changes, such as "23 buses found", also ends the repeat.
- After the model decided one step of a website task, it does the rest too. The saved steps are not taken up again in that run.
- On a page with several parts, a new choice with the person's word in it is noticed only in the part that is read. An equal name is noticed in all parts.
- A window that changes its buttons on its own is handed over more often than needed.

## 7. Tasks at a set time

A task can be planned for later, once, daily, on weekdays or weekly. The person asks for it by voice or typing, and the model proposes `schedule.create`, or the panel adds it directly. Code: `core/schedule.py`.

- **The person always agrees first.** A proposed plan is shown with its task, time and repetition.
- **A plan holds a request and a time, nothing else.** Each is one small file in `schedule` in the data folder. It holds no approval, and a request with a secret in it is refused. When the time comes, the task starts as if the person had typed it then, and every approval is still asked.
- **Never twice.** The plan is marked as missed on the disk before the task starts, and the mark is taken away once it has started. After a crash in between it shows as missed, and the person decides.
- **Never silently late.** If DeskPilot was closed, stopped or busy for more than 15 minutes after the time, the task is not started. It shows as missed. A repeating one goes on at its next time.
- The clock on the wall counts, so 9:00 stays 9:00 when daylight saving changes. At most 50 plans.

Limits: the laptop must be on, awake and signed in, and DeskPilot must be running. DeskPilot does not wake a sleeping laptop. A locked screen blocks mouse and keyboard. If nobody is there to answer a question, the task waits.

## 8. The conversation

Owner of these rules. Code: `core/talk.py`. How sound becomes words and words become sound is in VOICE.md.

The user switches it on and off in the panel. While it is on, every sentence they say reaches the core as text. It is understood on this computer, or by the service that they chose for speech (VOICE.md section 9). The rules are the same for both.

**What a spoken sentence can do**

| When | What happens |
| --- | --- |
| No task runs | DeskPilot reads the sentence back. The panel waits a moment after the sound, and then asks the core to start. A new sentence replaces the first one, and “no”, “stop” or “wrong” drops it |
| No task runs, and the whole sentence is a simple command (`core/learning/quick.py`) that only opens or scrolls something, or moves a window or tab | It starts at once, without a read-back, also at a short pause while the person may still go on. DeskPilot says “Okay”, and “Done” only when the task is COMPLETE. A wrongly heard one opens the wrong window and nothing worse |
| The sentence goes on after such a start (“open Chrome … and search for buses”) | The whole sentence is a new wish with a read-back. It waits until the first part has ended, and the model is told what was said before |
| A task runs | “Stop” makes the panel press the real Stop. Anything else is added to the request |
| The plan is shown first | “Yes” or “no” counts, and “yes” only after the plan and the question were read aloud |
| A website asks for a sign-in code | The person says it digit by digit. DeskPilot reads the digits back, and only a “yes” after that gives the code to that website, through the same door as the code field in the panel (SECURITY_MODEL.md, section 10). Only speech on this computer can do that. Without it DeskPilot does not listen then, and asks for the code on the screen |
| An approval, a sign-in or CAPTCHA, a payment or a saved task that no longer fits waits | **Nothing.** DeskPilot asks for the answer on the screen. The words go neither to the agent nor into the remembered talk, because they may be a code |

- **Only what was read back can start, except simple commands.** `Program.simple` decides from fixed lists, never a model. Everything that writes, presses, closes or sends keeps the read-back. The gateway checks each step of a simple command as every other step. The panel names the read-back it played. The core refuses one that was never given out, as sound or, without a voice, to be shown, that was replaced or dropped, or that is older than 60 seconds. If the words were not understood well, nothing starts and DeskPilot asks again.
- **Words during a task count as the user's request does**, for example for the question whether an address came from the user. They are masked, saved like the request, and given to the agent between two steps. The agent cannot finish while there are words it has not read. If it gives up at that very moment, DeskPilot says that the words came too late.
- **The evidence decides what is claimed.** The model's own sentence is spoken alone only when the task is COMPLETE. Otherwise a fixed sentence says first that the work is partly done, failed or uncertain, and the model's words follow only when it gave up, as its reason. An answer without any action is introduced as “only an answer”. A sentence of the model can still be wrong in its details, as COMPLETE has the limits of section 2.
- The talk is kept in memory only, the last six sentences, and is forgotten when it is switched off. A new task gets them as data, never as a request, because an answer can repeat text from a page.
- Secrets are hidden in what is spoken and shown.

**Locks.** Everything in the core happens one at a time, except recognising and speaking, which can take seconds. Those two run without the core's lock, each with a lock of its own, and take the core's lock only to read or change the talk.

## 9. Fewer questions to the model

Owner of these rules. Code: `agent_host/ahead.py`, `agent_host/planner.py`, `core/learning/quick.py`, `core/broker/front.py`. The idea to do simple commands without a model and to take several steps from one answer comes from the open source project [Jiwa](https://github.com/AryaBandhu/jiwa); none of its code is used.

### Steps named ahead

A model may add `"then"` with at most 12 further steps to its answer. Each is a proposal like every other: it is sent alone, passes the gateway, is asked about if it is risky, and must be VERIFIED before the next one. The rest is dropped, and the model is told why and decides again, when:

| Reason | When |
| --- | --- |
| STEP_NOT_PROVEN | The step before was not VERIFIED |
| NEW_WORDS | The person said more |
| SCREEN_LOOKS_DIFFERENT, ELEMENT_NOT_FOUND | The element that the model saw is not the same one on the newest screen, or keys would go to a window with other buttons and fields. A button such as “Continue” counts as the same only under the same question |
| ANOTHER_WINDOW, ANOTHER_PAGE | A window came up, or the address changed |
| FIELD_IS_NOT_EMPTY | The step writes into a window that was just opened, and there is text already, such as an older draft |
| NEEDS_PERSON, NOT_AHEAD, OLD_SCREEN, SCREEN_NOT_READ | A person is needed, the tool must be decided on alone (outside tools, planned tasks, sites, the person's turn), or there is no fresh reading |

A dropped step was never sent, so it is in no log and in no saved task. If the task ends there, the panel says why in one sentence. It has a sentence for each known code and shows nothing for others; the code is kept in memory and written to the error log `data/stderr.log`. MODEL_NOT_REACHED is such a code too: the line to the model gateway broke, or a request could not be written down and so was not sent. After the last step the model looks once more, except as in section 2.

### Exact commands

The core compares the whole request with a fixed list of sentences in English, Hindi, Telugu and Kannada. Only a request that is exactly one of them, without “not”, “if” or anything after it, is done without a model:

- open a known application or one of seven known websites;
- scroll down or up, also “a little”;
- minimise, maximise, restore a window, or put it on the left or right half;
- a new, the next or the previous browser tab;
- open Notepad and write a quoted text;
- a sum of two whole numbers in Calculator.

Words around a command that change nothing, such as “please”, “now”, “for me” or “hey DeskPilot”, are left out first. If Notepad opens with the text of last time, as in Windows 11, the command takes a new tab with Ctrl+N and leaves that text alone. If the new window shows no text field yet, it is read once more. If the person's hand was still on the mouse, so that nothing was clicked or typed, DeskPilot waits a moment, looks, and tries that one step again; the second time the hand wins. It does the same if the window looked different right before the step, so that nothing was sent. Each of the four is done once and needs its own proof.

No English word is guessed and no spelling is corrected. Only the four words that the speech model was seen to write for Notepad (“notebad”, “notebared”, “notecad”, “notyard”) are in the list too; no other program has such a name. Everything else goes to the model as before. These steps pass the same gateway and need the same evidence.

- **Order.** A command for the window in front comes first. Then a saved task. Then the other exact commands, but only if the person taught nothing that might matter. Then the model.
- **They are not saved** as tasks, because they never need a model.
- **A task that only opens an application** is COMPLETE when the new window is proven, without a `desktop.check`. The person's sentence decides that, not the agent, and later words end it.
- **A command for the window in front is done or not done.** No model goes on, because no model may see that window. Words said during it are answered with “too late”. After a restart it is ended, not repeated.
