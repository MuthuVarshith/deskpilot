# Windows driver experiment

Owner of: the driver comparison, desktop capability model and Windows-only checks. **Status: the comparison is NOT RUN.** A first driver is in use, see below. No permanent driver is chosen until the comparison has been run.

**First driver, 26 December 2026.** Varshith Muthu asked for visible mouse and keyboard work now, so one combination was built without waiting for the comparison: Microsoft UI Automation through comtypes for reading, and `SendInput` for acting. It works in the foreground only. Tested on Windows Server 2025 in Notepad, the classic Calculator and File Explorer. On a Windows 11 machine (build 26200, ARM, GitHub Actions) the seven real-application tests ran twice: 6 of 7, then 7 of 7. The miss was typing into Notepad: nothing showed, DeskPilot said UNCERTAIN, and the cause is not known. The new Calculator works; it draws its buttons late, so DeskPilot waits for them. Notepad there was the classic one. No real model ran on Windows 11.

A Windows that is still in its first-time setup does not answer, and DeskPilot then sends nothing (NO_DESKTOP). NOT TESTED: other drivers, background work, a covered or minimised window, 150% scaling, several screens, and every count in section 4.

## 1. Question

Which driver, or combination, can carry out and verify actions in ordinary Windows applications while the user keeps working?

## 2. What is compared

| Candidate | What it is | Note |
| --- | --- | --- |
| pywinauto 0.6.9 | Python library with a Win32 and a UI Automation backend | Latest release on PyPI is January 2025. Its UI Automation backend uses the same Microsoft interface as the next row |
| Microsoft UI Automation | The COM interface, called directly through comtypes | More work, more control, including time limits |
| Win32 APIs | Window messages and `SendInput` | Works on classic controls. `SendInput` needs the foreground |

These are not three independent technologies. The first two share a foundation, so the experiment mainly shows whether pywinauto's convenience costs reliability or control. Windows messages and `SendInput` are measured separately, because only the first can work in the background.

Microsoft's open-source Hybrid Computer Use was a candidate in the earlier design. It is not in this experiment. It can be added behind the same interface if all three fall short.

## 3. Applications

| Application | Tasks |
| --- | --- |
| Notepad | Type, read back, save to a test folder |
| Calculator | Press buttons, read the result |
| File Explorer | Open a folder, select, rename a test file |
| A browser | Read the address bar and a form. For comparison only; Playwright remains the browser driver |
| Custom Win32 test application | Standard controls, a custom-drawn control, a control that lies about success, a deliberate freeze |
| An elevated copy of the test application | Confirm that access is refused and reported clearly. No bypass is attempted |

Test files and invented data only.

## 4. Conditions and measures

Each task runs 20 times per driver in each condition: window in front, covered by another window, minimised, and with the user typing in another window. Display scaling at 100% and 150%.

| Measure | How |
| --- | --- |
| Background success | Correct final state while another window keeps focus |
| Focus stealing | Foreground window checked every 10 ms |
| InvokePattern, ValuePattern and `SetValue` | Reported support, compared with whether it truly worked |
| Visibility needed | Result by condition |
| Responsiveness | Time to first answer, and while the application is busy |
| Verification reliability | Reading compared with the application's true state |
| Recovery | Success after the application restarts or the element changes |
| Interference | Characters lost from or added to the user's typing |

Reported as counts, such as 18 of 20, never only as a percentage.

## 5. Selection rule, fixed before the results

1. Reject a driver that ever reports success when the true state is wrong and cannot detect it by reading back.
2. Reject a driver whose frozen call cannot be ended without harming the target application.
3. Prefer the one with most tasks at grade B or better in the background.
4. If two are within one task of each other, prefer the one with less code of our own.

If none passes, DeskPilot supports desktop applications only in foreground mode, and says so.

## 6. Capability model

Before each operation, the controller reports what the element supports. It never assumes.

```json
{
  "app_id": "notepad",
  "process_elevated": false,
  "window_state": "COVERED",
  "element": {"role": "document", "name": "Text editor", "automation_id": null},
  "patterns": {
    "invoke": "NOT_REPORTED",
    "value": "UNTESTED",
    "text": "UNTESTED"
  },
  "read_only": null,
  "background": "UNTESTED",
  "foreground_required": "UNTESTED",
  "verify_routes": [],
  "limitations": ["Example only. No values were measured."]
}
```

Each capability is `CONFIRMED`, `FAILED`, `NOT_REPORTED` or `UNTESTED`. Only CONFIRMED can be used without the user watching. An application saying it supports a pattern is not confirmation. Results expire when the application's version changes.

## 7. Replaceable driver interface

`discover`, `read`, `act`, `cancel`, `health`. Every driver returns “sent”, “not sent” or “unknown”, never only success. All run in the desktop worker, on a COM multithreaded thread with no windows, as [Microsoft recommends](https://learn.microsoft.com/en-ie/Windows/Win32/winauto/uiauto-threading) for UI Automation clients.

`IUIAutomation2` offers [connection and transaction time limits and an automatic-focus switch](https://learn.microsoft.com/windows/win32/api/uiautomationclient/nn-uiautomationclient-iuiautomation2). The page does not state defaults, so the experiment reads them. Automatic focus is a likely cause of focus stealing, and is tested on and off.

## 8. Other checks that need Windows

| ID | Check | Needed by |
| --- | --- | --- |
| W-1 | Job Object ends a frozen worker and its children, and when the supervisor dies | Phase 1 gate 9 on Windows |
| W-2 | Named pipe access list, first-instance flag and remote refusal | Phase 1 gate 10 on Windows |
| W-3 | Real and injected input told apart, with a hook and with raw input, mouse and precision touchpad | Foreground mode |
| W-4 | Held keys released after a worker is ended while typing | Foreground mode |
| W-5 | Button and pointer never take focus, and stay out of screenshots | Phase 2 interface. Button: PASS on Windows Server 2025 (GitHub Actions). Windows confirms the “exclude from capture” setting; no screenshot was taken to compare. Pointer: real clicks and typing reach the application while it is shown. Focus was not measured separately. It is not kept out of screenshots, because it is meant to be seen |
| W-6 | Credential Manager storage | Phase 2. PASS on Windows Server 2025 (GitHub Actions) |
| W-7 | Installer size, start-up time and idle memory | Phase 7, measured early |
| W-8 | The driver comparison above | Phase 4 |

W-1 and W-2 need no visible desktop, so they may run on a hosted Windows test machine, such as GitHub Actions. Standard runners are [free for public repositories](https://docs.github.com/en/billing/concepts/product-billing/github-actions). The rest need a real Windows desktop.
