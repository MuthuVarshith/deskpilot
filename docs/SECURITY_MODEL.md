# Security model

Owner of: processes, trust boundaries, local communication, Stop and Windows desktop security. Attacks and tests are in THREAT_MODEL.md.

**Central rule: the agent has no permission of its own. It proposes actions, and the harness is the only component allowed to reach application drivers.**

## 1. Processes

| Process | Holds | Cannot reach |
| --- | --- | --- |
| Supervisor (starts first) | Stop shortcut, Stop number, worker process group, desktop lease | Models, event log contents |
| Core | Policy, approvals, event log, value vault, action gateway | Model providers, provider keys |
| Model gateway | Provider keys, outbound rules | Drivers, approvals |
| Agent host | The scripted agent or model planner | Drivers, provider keys, real secrets, approvals |
| Workers: files, API, browser, desktop | One driver each | Other workers, model gateway |
| Desktop shell (WebView2) | The window and pointer | Drivers, provider keys, the database |

```mermaid
flowchart TB
    User([User])
    subgraph trusted[Trusted local processes]
        Shell[Desktop shell]
        Sup[Supervisor<br/>Stop, lease, process group]
        Core[Core<br/>policy, approvals, event log]
        AG{{Action gateway}}
        MG{{Model gateway<br/>owns provider keys}}
    end
    subgraph limited[No authority of its own]
        Agent[Agent host]
        MCPin[External agent using MCP]
    end
    subgraph workers[Workers, can be ended at any time]
        Act[Acting workers]
        Read[Read-back workers]
    end
    subgraph outside[Untrusted content]
        Apps[(Applications and websites)]
        Srv[(MCP servers)]
        Models[(The AI model the user connected)]
    end
    User --> Shell
    User -- Stop shortcut --> Sup
    Shell -- approvals --> Core
    Agent -- proposals only --> Core
    MCPin -- proposals only --> Core
    Agent -- masked requests --> MG
    Core --> AG
    AG --> Act
    AG --> Read
    Act --> Apps
    Read --> Apps
    Act --> Srv
    MG --> Models
    Sup -- can end --> Act
    Sup -- can end --> Read
```

### What enforces the boundaries

| Boundary | Enforced by | Honest strength |
| --- | --- | --- |
| Agent to driver | The agent host is given one channel, to the core, and one to the model gateway. It has no driver code or handles | Strong against a misled model. Not a sandbox |
| Agent to provider keys | Keys are read only by the model gateway | **Not enforced by Windows.** Any process of the same user can ask Credential Manager. Tests check that our own processes do not |
| Agent to network | No network code in the agent host, checked by tests | A real block needs a restricted token or AppContainer. Planned as a hardening step, not claimed |
| Model output to code | Models only return data that must match a schema | Strong. Nothing evaluates model text |

Malware already running as the user can bypass DeskPilot. This accepted limit is unchanged.

## 2. The two gateways

They are separate processes with separate rules, and neither can do the other's work.

| | Model gateway | Action gateway |
| --- | --- | --- |
| Protects | Data leaving the computer | Changes to applications |
| Owns | Provider keys, outbound audit | Drivers, approvals, fingerprints |
| Default when unsure | Do not send | Do not act |
| Details | MODEL_GATEWAY.md | ACTION_EXECUTION_CONTRACT.md |

## 3. Risk and permissions

The core assigns risk from the registered tool, its arguments, the target, the number of records and the origin of the values. The agent, a web page and an MCP server can never lower it.

| Raises risk | To |
| --- | --- |
| Send, delete, permissions, money | HIGH |
| Sending to a destination that came from a web page, email or file. For drafts the origin is shown, not blocked, because nothing leaves | HIGH |
| More than 10 records in one action (proposed value). No Phase 1 tool can do this, and ten separate creates are not counted together | HIGH |
| New or changed tool | Blocked until reviewed |
| Unknown application identity | Denied |

## 4. Local communication

### Decision: named pipes, not a local web server

On Windows, the shell and the core talk over a named pipe. This removes DNS rebinding and cross-site requests from the normal design, because a web page cannot open a named pipe.

It has one consequence for the earlier plan. Uvicorn, which runs FastAPI, can listen on a TCP port, a Unix socket or a file descriptor. It has no named-pipe option. The main channel is therefore a small protocol of length-prefixed JSON messages, each validated by Pydantic. FastAPI stays for the mock applications and for the optional HTTP mode below.

| Setting | Value | Why |
| --- | --- | --- |
| Pipe name | Random for each launch | Harder to guess or claim first |
| Access list | The current logon session only, set explicitly | The [Windows default](https://learn.microsoft.com/en-ie/Windows/Win32/ipc/named-pipe-security-and-access-rights) gives Everyone read access |
| `FILE_FLAG_FIRST_PIPE_INSTANCE` | On | Start-up fails if something already claimed the name |
| Pipe instances | All made at the start: 8 for the core's server and the model gateway's, 2 for the agent of a task, 1 for each worker | Nobody can add an instance later. If someone got in between, the last one fails and the server does not start |
| Client process number | Checked for the core and for each worker | It must be the process the supervisor started |
| `PIPE_REJECT_REMOTE_CLIENTS` | On | No access over the network |
| Message size | 1 MB limit | A bad client cannot exhaust memory |

Python's own asyncio pipe server passes no security settings, so it would get that Windows default. The pipe must be created through the Win32 API with an explicit access list.

### How each side proves who it is

1. The supervisor starts the core and the shell, and gives each a random 256-bit launch secret through an inherited handle. It is never on a command line, in an environment variable or in a file.
2. On connection, both sides send a random challenge and answer the other's with an HMAC of it. The core proves itself first, so the shell never talks to an impostor.
3. The core checks that the client process is the one the supervisor started. This is an extra check, not the proof, because process IDs can be reused.
4. Each connection has a role: SHELL, AGENT, GATEWAY or WORKER. Each role has a fixed list of messages. Only SHELL can carry an approval.
5. A session credential lasts 10 minutes and is renewed on the same connection. Every message has a counter, so a replay is refused.
6. A session that has ended is never renewed. When nothing was sent for 8 minutes or more, also because the computer slept, or after an error, the client opens a new connection to the same address, and both sides prove themselves again from the start. A call that may have arrived is not sent again: its error goes to the caller. The old connection is closed only after the new one is proven, and a client counts as gone when it has no connection left.

**As built in Phase 1.** The core creates the launch secret in memory and derives a different key for each role, so a role cannot claim to be another. The supervisor passes each child only its own key, through standard input. On Linux the server checks that the client has the same user ID; the process ID check in step 3 is still to be done with the Windows pipe. Workers have no socket at all: each holds one private channel that it inherited. There is therefore no WORKER role in use. The desktop lease is only a number until there is a desktop worker.

### If local HTTP is needed

It is off by default. The expected use is offering DeskPilot's harness over MCP in Phase 6. It then requires all of these: loopback address only, exact Host and Origin allow-lists, a launch token in a header and never in a URL or cookie, a short-lived session, JSON content type, no CORS headers, validated bodies, and logged refusals. A state-changing request without the custom header is refused, which covers cross-site request forgery.

Two outside facts matter:

- The MCP Python SDK has Host and Origin checks, but its documentation says the middleware [turns them off when no settings object is passed](https://py.sdk.modelcontextprotocol.io/v2/api/mcp/server/transport_security/). DeskPilot must pass one, and test it.
- Chrome now [asks permission](https://developer.chrome.com/blog/local-network-access) before a public site reaches a local address. That page lists WebSockets among the exceptions, and other browsers may differ. It is extra protection, never the main one.

DeskPilot controls the browser of the browser worker through a pipe, not an open debugging port. A test confirms no DeskPilot process is listening on any port in normal use. Section 9 has the one exception: the person's own Chrome.

### Rules for the browser

- Pages are described in the capability registry: the address, the field labels, the button and the table headings. The planner cannot add or change them. No code from a model or a page is run by DeskPilot.
- A label or button that is missing, doubled, hidden or covered means nothing is sent. DeskPilot does not guess a similar one.
- Requests to any other site are blocked. So is every request that changes something before DeskPilot presses the button. Downloads, web sockets and service workers are off.
- An unexpected question from the page is answered “no”.
- Stop is checked again just before the button is pressed.
- Acting and checking use two separate browsers, and each request gets a new session.
- On Windows it uses the installed Edge, with its sandbox on.
- The worker starts the browser itself. It is the only worker that may start a program, the program is always the installed Edge, and nothing in a request can change its switches except the registered address. A test checks this.
- It reaches only the registered address, host and port. Other names cannot be looked up, other ports lead to a proxy that does not exist, and DeskPilot checks each request of a page as well.
- Sites that need a sign-in do not work this way, because each session starts empty. Section 9 is for those.

### The window

The window is Microsoft Edge WebView2, which is part of Windows, held by a small Python program (`shell/window.py`). It has its own data folder, apart from the person's Edge.

- It shows one page, DeskPilot's own, from the program folder under the invented name `deskpilot.example`. That name exists only inside this window. Every other address, new window, frame and download is refused, and the page has a strict content policy, so it reaches no network.
- The page can only call the functions listed in `shell/bridge.py`. Any other message is dropped. It gets no object of the program, no developer tools, no dialogs and no saved passwords.
- The page never receives the launch secret, a session credential or a saved API key. A key that the person types goes straight to the model gateway.
- The page can ask for a service's key page to be opened in the person's own browser. It gives only the name of a built-in service. The address comes from DeskPilot's own table and must begin with `https://`, so the page cannot open anything else.
- The microphone is allowed only for this page and only while the person has it on. The answer is never remembered. The sound stays on this computer, unless the person switched on online speech. Then the pieces with a voice in them go to the service they chose, and nothing does while a website waits for a code (MODEL_GATEWAY.md section 9).
- Switches from the environment (`WEBVIEW2_…`) are removed before it starts, so no other program of the user can open a debugging port in this way. DeskPilot itself never sets one.
- All application text is shown as plain text, never as HTML.

**As built in Phase 2.** The supervisor starts the shell and gives it one line on standard input: the core's address, the SHELL key and the Stop address. The shell checks the core's proof before it sends anything. Each task gets its own channel and AGENT key, so an old agent cannot touch a new task. If the shell ends, or does not connect within 45 seconds, the core starts it again, up to three times. There is never a second one. After that everything ends, and a window says so, because a person must always be able to see and stop the work. “Allow once” cannot be pressed for the first 0.7 seconds, so a click meant for something else cannot approve. The window is asked to stay out of screenshots, in every shape.

The shell's calls include `app.view`, `app.quit`, `task.start`, `task.outcome`, `approval.waiting`, `approval.decide`, `code.give`, `schedule.add`, `schedule.forget`, `schedule.run_now`, `stop.clear`, `uncertain.reconcile` and `uncertain.acknowledge`.

## 5. Stop and process supervision

The supervisor is a small separate program. It starts first and does not depend on the core, the shell or asyncio.

```mermaid
sequenceDiagram
    actor U as User
    participant S as Supervisor
    participant C as Core
    participant W as Worker
    U->>S: Stop shortcut or button
    S->>S: Raise the Stop number, set the shared signal
    Note over C,W: No new action can be sent from here
    S->>C: Stop
    S->>W: Cancel
    alt Worker answers in time
        W-->>S: Stopped, and whether anything was sent
    else Frozen
        S->>W: End the process
    end
    S->>S: Release held keys and buttons, release the desktop
    S-->>U: Stopped, and what was still in flight
    C->>C: In-flight action goes to verification
```

| Situation | What Stop does | Result |
| --- | --- | --- |
| Not sent yet | Blocks it | CANCELLED |
| Cooperative work, such as a download | The worker stops itself | CANCELLED or verified |
| Worker frozen inside a Windows call | Its process is ended | UNCERTAIN until read back |
| Driver interrupted halfway through typing | Input stops, held keys are released | UNCERTAIN until read back |
| Already accepted by the application | **Cannot be recalled** | Read back and reported |

Details:

- **The Stop number.** The core and the worker both compare it just before acting. An action carrying an old number is refused. A check and an action are two steps, so an action that passed the check in the same instant can still go out.
- **Windows Job Objects.** Workers run in a job with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. Windows ends the whole job when the supervisor ends it, or if the supervisor itself dies. Each worker also has its own nested job, so one can be ended alone. Nested jobs need [Windows 8 or later](https://learn.microsoft.com/en-ie/Windows/Win32/procthread/nested-jobs), and breakaway stays off.
- **Two ways to press Stop, and neither passes through the core.** The shortcut, Ctrl+Alt+Backspace, belongs to the supervisor, so it works when the panel is frozen. If another program already uses it, the panel says so under Details and names the Stop button instead. The panel's button connects to the supervisor's Stop address: the connection itself is the message, so it works while the core is busy. Any program of the same user could do this, and the worst it can do is stop DeskPilot.
- **If the supervisor dies,** its workers end with it. Windows does this itself and needs a moment on a busy machine; the test allows 5 seconds. The core also stops sending actions as soon as the supervisor connection closes.
- **What a job does not cover.** Child processes started through WMI's `Win32_Process.Create` [are not in the job](https://learn.microsoft.com/nl-nl/windows/win32/procthread/job-objects). The user's own applications are not either, and must not be: Stop ends DeskPilot's workers, not the user's open documents.
- **One helper of Edge ends later.** From version 159 the hidden Edge starts a small Microsoft program, `identity_helper.exe`, a few seconds after its own start. When the worker is ended, this helper stays about 15 seconds and then ends by itself; the browser and its pages are gone at once. Measured on GitHub's Windows machines on 27 December 2026, where no switch was found that keeps it from starting. DeskPilot does not end it by name, because the user's own Edge may have one too. A test allows this one program, for at most 30 seconds, and no other.
- **Release held input.** If a worker is ended between a key-down and a key-up, Windows still believes the key is held. The supervisor releases every key and button that DeskPilot pressed.
- **The desktop lease** has an owner, an expiry and a number that rises each time. A worker with an old number cannot act.
- **Only a person can clear Stop,** from the shell. A restart does not clear it for a paused task.

Targets, not measurements: no new action more than 100 ms after Stop is received, and a frozen worker ended within 2 seconds. EVALUATION_PLAN.md says how they are tested.

## 6. Telling the user's input from DeskPilot's

DeskPilot must pause when the user takes the mouse, and must not pause because of itself.

- Its drawn pointer creates no input at all.
- UI Automation actions such as Invoke normally create no input.
- When it does send real input, it adds a random number for that launch to `dwExtraInfo`. Windows also marks injected mouse events with [`LLMHF_INJECTED`](https://learn.microsoft.com/windows/win32/api/winuser/ns-winuser-msllhookstruct).

| Event | Treated as |
| --- | --- |
| Not injected | The user. Pause |
| Injected, with our number | DeskPilot. Ignore |
| Injected, without our number | Someone else, such as remote desktop or an accessibility tool. Pause |

Low-level hooks have a weakness: if one is too slow, Windows 7 and later [remove it silently](https://learn.microsoft.com/windows/win32/winmsg/lowlevelmouseproc) and the application is not told. Microsoft recommends raw input for most monitoring. Raw input does not document an injected flag, and its device handle [can also be zero for a precision touchpad](https://learn.microsoft.com/windows/win32/api/winuser/ns-winuser-rawinputheader), so a zero handle must not be read as “injected”. WINDOWS_DRIVER_EXPERIMENT.md tests both. Until then the design is a hook on its own thread, with a heartbeat that checks it still receives events.

If detection is not working, foreground mode is unavailable. Background work can continue.

**As built now (first version).** There is no hook yet. While the pointer travels, DeskPilot compares its place with where it put it, about 80 times a second, and lets go if someone else moved it. While it types, it checks before each letter that its window is still in front. It does not notice a user who types into the same window at the same moment. DeskPilot's input carries a fixed mark, not yet a random one. The hook, and W-3, are still to do.

## 7. Elevated applications

Windows blocks input from a normal program to one running as administrator, and `SendInput` [does not report that this was the cause](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-sendinput). DeskPilot never runs as administrator. It detects an elevated window, marks it unsupported, and says so.

## 8. Mouse and keyboard

Owner of these rules. Code: `core/broker/desktop.py` and `workers/desktop.py`.

- **Only windows it opened.** DeskPilot acts in a window that it opened itself during this task, checked by window and process number each time. Your other windows are never touched, except by your own exact command, see “Commands for the window in front” below.
- **Only listed programs.** Notepad, Calculator and File Explorer at first. Only the exact name from the list is accepted. For any other name nothing is opened, and the model gets the names on the list. Code never replaces a name by a similar one. The user can add more under `desktop_apps` in the settings. Programs that run commands or change the system, such as PowerShell or the registry editor, cannot be added at all. The program must be in the Windows or Program Files folder, where only an administrator can write.
- **No picture leaves the computer.** The model gets a list of names and values from Microsoft UI Automation. It passes the same masking as every other text. No screenshot is taken, unless the user records the run (section 9). That film is never sent to a model.
- **Short secrets are known by their place.** “4711” alone is harmless, so the value of a field with a name such as PIN, OTP, CVV, card number or password is hidden whole, and so is a value beside or below such a label, and codes spread over several boxes. The names are known in English, Telugu, Kannada and Hindi. The model still sees that the field is there. Code: `core/privacy/on_screen.py`, also used for films. **Limit:** a short secret with no such name or label near it cannot be recognised.
- **Password fields** are never read and never typed into. Placeholders for hidden values cannot be typed yet.
- **Opening and saving inside an application** (“Save as”) follows the rule for files: only the full path of a text file inside the user's folders. Anything else is refused before the button, Enter or a double-click is sent. Otherwise Notepad could write a program file, or DeskPilot's own settings. The field and the button are found by Windows' own numbers for this window, in every language. **Limit:** an application that draws its own window for files is not covered; the three applications of today use the Windows one.
- **What is under the pointer is checked** before each click. If another window covers the target, nothing is clicked.
- **One action for each reading of the screen.** An action names the newest screen number. If the target has changed since then, the action is cancelled. This also prevents a double click by mistake.
- **The user's hand wins.** If the mouse moves by itself on the way, or another window comes to the front while typing, DeskPilot lets go. Stop ends typing between two letters.
- **A person is asked first** for buttons whose name suggests a loss or something that leaves the computer (Delete, Send, Buy, Don't Save, Replace), for "Yes" or "OK" under such a question, for Enter while such a button is on the screen, for a button without a name, and for opening a file in File Explorer, because it could be a program. The list of words is English. In other languages this rule is weaker.
- **Not available at all:** the Windows key, Alt combinations, pasting, right-click, and typing into File Explorer's address bar, which can start programs.
- Windows Explorer starts the programs, so they belong to the user. They stay open after Stop, with whatever was typed.
- The ring with the label "DeskPilot" lets clicks through and never takes the keyboard.

### Commands for the window in front

“Scroll down” means the window that the person looks at, which DeskPilot did not open. Code: `core/broker/front.py`.

- **Only the person's own sentence.** The core refuses these tools unless the whole request of the task is exactly this command (SYSTEM_ARCHITECTURE.md, section 9). A model, a page or a file cannot use them for anything else, and later words cannot make a command out of a request.
- **Only this much:** the wheel, the place and size of the window, a new or another browser tab, starting a program from a fixed list, and opening an address from a fixed list. No click, no text, no closing.
- **Nothing of the window is kept.** Its title and texts leave the reading process only as digests with a key that lives as long as that process, to compare before with after. They are not shown to a model, logged or stored.
- The rules for the pointer, for a window that covers another one, for the user's hand and for Stop are the same as above.
- **Limit:** a task planned for later runs as the person's own sentence, so a planned “scroll down” would act on whatever is in front then. The person agrees to each plan.

### Steps that are saved by themselves

Since 26 December 2026 DeskPilot saves the steps of a finished task by itself, and uses them again for the same request (SYSTEM_ARCHITECTURE.md, section 6). For privacy and safety this means:

- **Only DeskPilot's own steps.** Nothing that the user does with mouse or keyboard is recorded, and no picture is taken.
- **What is kept:** the request, the text that DeskPilot typed, and the names of the buttons and fields it used, in the database on this computer. Of a website also the address without numbers and tokens, and the heading above the button. A task with a secret in its request is not saved by itself, and neither is a step with a secret. Personal data that is not a secret, such as a name, is kept until the user presses Forget.
- **No permission is kept.** Each repeated step passes the gateway again, and a risky one is asked about each time.
- **A website cannot steer it.** Names from a page are kept as data, compared letter by letter, and never become part of an instruction to a model. If the page changed, the step is not sent. Everything else is as if the model had proposed the step: the same rules for addresses and sites, the same refusals for paying, and a new question for each button that sends, books or cancels. A repeated step can do nothing that the gateway would not allow the model. A sign-in code is in no saved step; the person is asked for a new one.
- **A page or a file cannot start it.** Only a request from the user, or a plan they agreed to, is compared with the saved tasks.
- **The user can switch it off,** and only the panel can reach the switch.

## 9. Recording a run

Owner of these rules. Code: `workers/film.py`, `to_cover` in `core/broker/desktop.py`, `_picture` in `core/broker/engine.py`.

**Nothing is recorded in general use.** A film is made only when the user switches it on for one run. It is then off again.

- **One picture for each desktop step,** with the name of the step and a ring where DeskPilot clicked. At most 200. It is a GIF in the folder `recordings` beside DeskPilot's data. DeskPilot never sends it anywhere and never uses it as evidence.
- **Only windows that DeskPilot opened.** Each window draws itself into the picture (`PrintWindow`), so another program lying on top of it is not in it. Nor is the desktop.
- **Covered:** password fields, every element whose name or value holds a secret, fields whose name says so (such as "PIN" or "Card number"), secrets split over several fields, and texts that were too long to check whole. The whole element is covered, so a card number in a Notepad file hides the whole text.
- **No picture at all** when the title holds a secret, when the window has more elements than DeskPilot reads, or when the screen was not the same before and after the picture.
- Pictures are covered before they leave the film worker's memory. The file is written when the run has ended. Stop ends the film too, and then there is no file.
- The film never changes the work. If the film worker fails, that run has no film, and the panel says so.

**Limits.** DeskPilot knows only what UI Automation lists. Text that an application draws without listing it, such as inside a picture, is not covered. The masking can miss secrets, as MODEL_GATEWAY.md section 5 says. Personal data that is not a secret, such as names and email addresses, stays visible. So look at a film before you share it.

## 10. Websites in the user's own Chrome

Owner of these rules. Code: `core/broker/web.py` and `workers/web.py`. On Windows the tools are there from the start, but they reach nothing until the user opens the door described below.

- **Its own tab.** DeskPilot works in a tab that it opened, and in tabs which that one opens. It does not attach to the user's other tabs. The tab stays open afterwards and after Stop.
- **Nothing is hidden.** DeskPilot does not disguise itself, change the browser's identity or solve a CAPTCHA. A site that does not allow this can refuse, and then the task ends there. The site's own terms still count, and the user decides whether to use DeskPilot on it.
- **Sites.** A site that the user named in the request is open for that task, unless they named it as one to avoid. Every other one is asked about first, with the full address. Only https, no numbers as addresses, no local names. A page of an agreed site that arrives without https is not shown to the agent, and nothing is typed or pressed there. `local_sites` in the settings is the exception, for the user's own test sites. When a click leads to another site, the agent sees only its name until the user agrees.
- **DeskPilot never pays.** A button that pays, buys, places the order or confirms the booking is refused, and the user is not even asked. It is judged by its name and by the text on it, in English, Hindi, Telugu and Kannada. For a button drawn by the browser, the text on it is read as well as the name it gives to screen readers. A heading, a tab or a choice with such words and an amount is refused too. “Pay later” or “pay at the hotel” is not a payment, so the user is asked. On a page with a card field, also inside a frame of the same site, or with a known payment frame, no button is pressed at all. The user looks at the filled page and pays.
- **A person is asked first** for buttons about booking, cancelling, sending or deleting, for a button without a name or with mixed alphabets, and for each button on a page that shows an amount to pay. There, clickable text and short links such as “Continue” count as buttons. If the amounts change after the yes, nothing is pressed.
- **Passwords and card numbers.** The security code of a card (CVV, CVC) counts as a card number, never as a sign-in code. A password field that shows its text is still a password field. DeskPilot never types them, and their values never leave the browser worker. The user signs in in the tab. DeskPilot does not read the tab between the question and the answer.
- **A sign-in code** is typed or spoken into the panel, said in a conversation (then read back, and used only after a “yes”; only speech on this computer hears it, never an online service), or typed into the tab by the user. From the panel it goes through the core to the acting browser worker and into a field that the browser worker recognised as a code field. It is kept in memory only, never in the log, the database, a file or a model request. If a page shows it again, the agent sees `[CODE]`, also with spaces, dots or commas in it. A code on a payment page is refused, because it confirms a payment.
- **CAPTCHA.** The user solves it in the tab, and DeskPilot goes on afterwards.
- **Page text is data.** It is masked like everything else, short secrets by their place on the page too, with the same rule as in section 8, and the part of an address after `?` is not shown to the agent.

### Parts of a page in a frame

A page can show a part of another page in a frame, such as a seat plan or a calendar. DeskPilot reads visible frames, also frames in frames, and lists what they show at their place in the page. It attaches only to frames that its own tab contains. All rules above hold in a frame too. In addition:

- **Another site in a frame is a site of its own.** Its elements carry the name of that site. Until the user agrees to it, the agent sees one line with the name of the site and nothing of what it shows, and every action there is refused with NEW_SITE. This holds for each frame around an element, not only for the innermost one. The user agrees with the same question as for a page (`web.accept_site`), which also says in which page the frame is. The yes counts for this task and for that site as a page too. Frames without https, with a number as the address or with a local name cannot be agreed to.
- The browser worker reads such a frame before the user agrees, and the core removes the text. In this way DeskPilot notices a card field in it, and then presses no button on the whole page.
- **CAPTCHA and payment frames** are never entered: not attached to, read, clicked or typed in. This is decided by the address in the page and by the address that is really loaded.
- **A code is refused in a frame of another site while any amount is shown.** Banks ask for the code of a payment in such frames. The user can type it in the tab.
- **The click must land.** Each document from the page to the element is asked whether the point belongs to it. A frame that is turned or drawn larger or smaller is refused with PLACE_NOT_CERTAIN. If another page was loaded in the frame, nothing is sent. Before each letter, the keyboard must still be in that field and in that frame.
- Not read: `data:` and `blob:` frames, frames smaller than 60 by 8 points, more than 20 frames, more than 500 elements of one frame, and a frame that does not answer in 4 seconds. Except for the small ones, the list then says that it is cut.

### The door to Chrome

Chrome lets no program control the user's normal profile unless the user turns on "Allow remote debugging" on Chrome's own page `chrome://inspect/#remote-debugging`. Chrome then listens on this computer only, and asks the user to allow each program that connects. This is an exception to the rule in section 4 that DeskPilot uses no debugging port. It has a price: **a program that the user allows there can read everything in that browser profile, cookies included.** DeskPilot limits itself to its own tab, but Chrome does not enforce that. The user should turn the switch off when they do not need it. On a Windows computer where Chrome was never used, DeskPilot takes Microsoft Edge, which has the [same switch](https://learn.microsoft.com/microsoft-edge/web-platform/devtools-mcp-server) at `edge://inspect/#remote-debugging`; `"web": {"browser": "msedge"}` or `"chrome"` in `config.json` chooses one for good. Website tasks in Edge: NOT TESTED. There are two questions, because acting and checking use separate connections, and both come again after Stop.

### Honest limits

- The lists of words are not complete. A page can disguise a paying button with words that are not on them, or save a card and pay with a plain "Continue". The amount rule catches this only when the page shows a total. **Do not let a site keep a card that pays without a code.**
- Whether a field is for a code, a password or a card is read from the page. A page that hides this can mislead DeskPilot.
- A site that the user agreed to receives what DeskPilot types there, such as a name and phone number.
- Hindi, Telugu and Kannada words were written without a check by a person who speaks them.
- The list of payment companies is not complete. In a frame of an unknown one, only a card field, the title of the frame or the words on a button give it away.
- A page with frames that never rest, such as advertisements, is read up to three times, so it is slower.
- **NOT TESTED:** real booking sites, and the switch and questions in a real user's Chrome. Frames were tested only with a real Chrome on Linux and invented pages, not on Windows, not in Edge, and not with a zoomed page. The question about a frame's site was tested only without a browser, because the invented second site has no https.
