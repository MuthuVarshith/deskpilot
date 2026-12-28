# Verification and evidence

Owner of: evidence grades and the verification method of each tool.

## 1. Grades

| Grade | Definition | Result it allows |
| --- | --- | --- |
| A | An authoritative, independent read-back confirms the saved result and every expected value | VERIFIED |
| B | An independent read of the application's state confirms every expected value, but some authoritative evidence is unavailable | VERIFIED |
| C | Only the action's own response, a success message or the tool's result suggests success | UNCERTAIN |
| D | No meaningful evidence, contradictory state or failed verification | FAILED or UNCERTAIN |

This replaces the grades in the earlier design. There, C also covered “the same screen the action used”. That case stays at C: the screen that shows the success message is not an independent read.

### When grade D is FAILED

FAILED makes a claim too: that the effect did not happen, or happened wrongly. It needs an authoritative source that shows the effect absent after the settle time, or present with wrong values. Everything else is UNCERTAIN. Calling an unknown outcome FAILED would invite a retry and a duplicate.

A read that never started, such as a file that does not exist, is FAILED with the driver's own fixed code, for example `FileNotFoundError`. The code explains the failure. It is never evidence that something worked.

## 2. What counts as independent

All of these must hold:

1. The read is a new request made after the action. It is not the action's response and not a cached copy.
2. It uses a different operation, in a different worker.
3. It checks saved state, not a message about it.
4. It compares **every** field in `expected_effect`. One unread field means the grade is below B.
5. The verifier does not see the driver's claim of success.

For grade A the source must also be the system that owns the data. For grade B, a page that was fully reloaded or opened in a new session is acceptable.

A read and a write through the same API can still give grade A if the rules above hold. If that API itself is wrong, DeskPilot cannot tell. An MCP server supplying both the action and the read-back is limited to grade C, or B once the user has reviewed and trusted its read tool.

## 3. Who grades

Fixed code grades. The planner, the model and the driver cannot. A model may say where something appears on a screen. That is an observation at grade C at best.

Reading is treated in the same way. A read is VERIFIED when the answer is well formed, complete, and came from a registered source at grade A or B. This means “this is what the source said at this time”, not “this is true”. A read at grade C may inform a proposal, but cannot satisfy a precondition for a write.

## 4. Phase 1 tools

“If unavailable” means the verification route cannot be used.

| Tool | How it acts | Independent check | Best grade | If unavailable |
| --- | --- | --- | --- | --- |
| `files.read_table` | Parses a spreadsheet in an approved folder | Reopen; compare hash, sheet, row and column counts | A | UNCERTAIN; the task stops before any write |
| `files.write_report` | Writes a temporary file, then renames it | Reopen; compare content hash | A | UNCERTAIN |
| `crm.search_customers` | CRM API query | Response schema, page completeness, a control record that must be found | A | UNCERTAIN; no create may rely on it |
| `crm.create_customer` | CRM API create | Read by ID and by email in a new connection; exactly one match with all fields | A | UNCERTAIN |
| `crm.create_customer`, browser | Fills a registered form and presses its button once | The list page, opened in a new session of another browser, compared field by field | B | UNCERTAIN |
| `crm.search_customers`, browser | Reads the registered table by its headings | The same page in a new session, with the control record | B | UNCERTAIN |
| `crm.update_customer` | API update, conditional where supported | Read by ID; compare changed fields, and the version must have moved by exactly one | A | UNCERTAIN |
| `tasks.create` | Tasks API create | Read by ID and by customer; exactly one match | A | UNCERTAIN |
| `email.create_draft` | Email API create | Read the draft; compare recipients, subject, body and attachments | A | UNCERTAIN |
| `email.send` | Email API send, always approved | Read the Sent folder by message ID | A, for “accepted by the mail system” only | UNCERTAIN, never sent again |
| `schedule.create` | Writes one small file for the planned task, always approved | Another worker compares the file's hash with the plan. This proves that it is planned, not that it will run | A | UNCERTAIN |
| `desktop.open` | Windows Explorer starts a listed program | Another process finds the new window and its program | B | UNCERTAIN |
| `desktop.look` | Reads the window through UI Automation | A second process reads it again; both must agree | B | UNCERTAIN |
| `desktop.click`, `desktop.press` | Real mouse or keyboard input. If Windows does not let the window come to the front for keys, DeskPilot clicks its title bar once, at a point that the window itself says only moves it. If it is still not in front, nothing is sent | Another process reads the window again; it must look different. This proves only that the application reacted | B | UNCERTAIN |
| `desktop.type` | Real keyboard input | Another process reads the field; it must hold the old text plus exactly the typed text. With `new_line`, DeskPilot itself adds a line break if the field needs one. The same text that stood there from before proves nothing | B | UNCERTAIN |
| `desktop.check` | Reads the window | Named texts must be on the screen now, and at least one must be new since the window was opened, or be there more often than then. A number counts only as a whole: 5 is not shown by 15 | B | UNCERTAIN |
| `command.scroll` | Real mouse wheel | Another reading: the window stands where it stood, and its scroll bar, with an unchanged length, or most of its texts moved that way. At the end of a page nothing moves, so this is not proven. A page that scrolls by itself at that moment can look like it | B | UNCERTAIN |
| `command.window` | Windows moves or resizes the window | Another reading: its state, or its place on that half of the screen | B | UNCERTAIN |
| `command.tab` | Real keyboard input | Another reading of the browser's own tabs, without those that a page draws: one more, or another one in front. A title proves nothing | B | UNCERTAIN |
| `command.start` | Windows Explorer starts a listed program | Another process finds the new window and its program | B | UNCERTAIN |
| `command.site` | Windows opens a listed address in the standard browser | Another reading: the browser in front names the site, in a window or a tab that was not there before | B | UNCERTAIN |
| `web.open` | Opens or changes DeskPilot's own tab | Another worker reads the tab; it must be a newly loaded page. If it ended on another site, the detail says OTHER_SITE | B | UNCERTAIN |
| `web.look` | Reads the tab | A second worker reads it again: the same loaded page, and at least nine in ten of its buttons, links and fields the same. Running clocks are ignored | B | UNCERTAIN |
| `web.click`, `web.back` | Real mouse input in the tab | Another worker reads the page again; it must look different from just before, or, for a click into a field, the cursor must be in that field now and not before. This proves only that the page reacted. An advertisement that changes by itself can look like that too | B | UNCERTAIN |
| `web.type`, `web.choose` | Real keyboard input, or the chosen option | Another worker reads the field. Only spaces, dashes, brackets and capitals may differ. If the site hides the value, only its length is compared | B | UNCERTAIN |
| `web.accept_site` | The person agrees to the site that the tab is on, or that a frame in it shows | Another worker reads that this site is there | B | UNCERTAIN |
| `web.your_turn`, sign-in or CAPTCHA | The person does it in the tab | No password field, or no unsolved CAPTCHA, is left. Otherwise FAILED with STILL_THERE, and it can be asked again | B | UNCERTAIN |
| `web.your_turn`, code | DeskPilot types the code that the person gave | Only the number of characters is compared, or the page has moved on. It does not prove that the site accepted the code | B | UNCERTAIN |
| `web.check` | Reads the tab | Named texts must be on the page now, as whole words and whole numbers: “₹1” is not shown by “₹1,240”. After a click or typing, at least one must be new since the first page of the work. Opening a page again does not reset that. After such work the check can also fail for the three reasons below the table | B | UNCERTAIN |

If the program that clicks and types says that nothing was sent, a changed window or page proves nothing for this step: it is UNCERTAIN.

For `desktop.press` it is no effect that the window came to the front and one of its elements now has the keyboard.

**A click proves little, so a task with desktop actions is COMPLETE only when a VERIFIED `desktop.check` is its last desktop step.** The only exception is a request for nothing but opening an application: there the proven window is the result. The same holds for website actions and `web.check`. A booking that is COMPLETE is filled in and ready for the person to pay. It is not booked. That check also settles earlier attempts that never reached the application. It never settles an UNCERTAIN one. If the driver says that it pressed nothing, and the window or page also looks as before, the action is FAILED with the driver's reason, and may be tried again on a new screen.

**After a click or typing, a `web.check` also fails while something is plainly missing.** Without this, a real model stopped a booking right after the sign-in code on 27 December 2026, checked words of that page, and the task counted as COMPLETE.

- PERSON_IS_NEEDED: the page still waits for a CAPTCHA or a code.
- NOT_USED: a detail of the request was entered nowhere and the page does not show it. Details are quoted text, e-mail addresses, a full name with capital letters after a word such as “for” or “passenger”, and numbers of two digits or more, without years. Entered means typed, chosen, pressed or opened by a step that was proven, also with another tool in the same task. The agent gets the list. A detail that belongs in no field, such as a price limit that the page does not show, ends the task as PARTIAL, never as COMPLETE. After the user signed in by themselves, their address and long numbers no longer count as missing. A detail that the user added later can replace an earlier one.
- NOT_SENT: a named text stands only in a text field, so the form was not sent. The agent can say `not_sent_is_fine` when the user wants to stop before that button. On a page for the payment this is not asked.
- The core decides all three from the request, the page and its own log. **Honest limit:** other names without quotes, single digits and numbers in words are not recognised as details. A check can still be too weak for those, and `not_sent_is_fine` is the agent's own word.

Verification of `email.send` does not show that the message was delivered or read. Reports say “sent”, never “delivered”.

A browser page is never the owner of the data here, so wrong or missing values on it give UNCERTAIN, not FAILED. If an application has an API, that route is chosen before the browser.

Tools for browsers and Windows apps must have this row filled in before they can be registered.

If a read's answer is lost in a crash, the read is marked FAILED and simply repeated, because a read changes nothing.

When the search cannot be relied on (mode M4), a create can never be VERIFIED, and a person must approve it. **DeskPilot cannot tell the person whether the record exists already.** For the first attempt, the person's own knowledge is the only protection against a duplicate.

## 5. Hidden truth

The test lab keeps its own record of what really happened. It sits in a separate file, in a separate process, with no route from the planner, the core or the verifier. Only the scorer reads it, after the run ends. A test confirms that a request for it from each process fails.

This is what makes the headline number meaningful:

**False success rate** = operations that DeskPilot called VERIFIED and the truth record contradicts ÷ all operations it called VERIFIED.

The opposite error is reported beside it: operations called FAILED or UNCERTAIN that had succeeded. Otherwise a system that called everything UNCERTAIN would look perfect.
