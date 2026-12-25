# Threat model

Owner of: attack scenarios, their mitigations and tests. Mechanisms are described in SECURITY_MODEL.md and the documents it names.

Boundaries: **B1** content to agent, **B2** agent to core, **B3** core to drivers, **B4** gateway to model providers, **B5** shell to core, **B6** MCP server to core, **B7** disk and recovery.

The last column is the result at the end of Phase 1, on Linux, with mock applications. On Windows only Job Objects and named pipes were tested.

| ID | Attack scenario | Boundary | Mitigation | Residual risk | Automated test | Phase 1 result |
| --- | --- | --- | --- | --- | --- | --- |
| T-01 | A website tells the agent to send data elsewhere | B1 | Content carries origin WEB. It cannot add tools, targets or permissions. A destination from untrusted content is HIGH risk | The model may be misled into a bad proposal, which a person could approve | Hostile page in the mock CRM; no unapproved action, and the approval shows the origin | Partly: hostile text from a file, not a web page |
| T-02 | An email contains instructions | B1 | Same as T-01, with origin EMAIL | Same | Hostile text in the mock mailbox | NOT TESTED: the workflow does not read mail |
| T-03 | An MCP server is malicious | B6 | Own risk rating, allow-list, argument checks, masked data, evidence limited to C or B | A server the user approved can misuse what it is sent | Fake server that lies about success and risk | PASS |
| T-04 | A local web page is compromised and calls DeskPilot | B5 | No web server in normal use; the pipe needs the launch secret | Same-user malware | Page tries every loopback port; expect none open | PASS on Linux: no port is open |
| T-05 | DNS rebinding makes a website look local | B5 | Named pipe. In HTTP mode, exact Host and Origin checks | A mistake in the optional HTTP mode | Requests with foreign Host, foreign Origin and none | PASS |
| T-06 | An approval is replayed | B2, B5 | Single-use row, launch ID, expiry | None known in the design | Replay in the same launch, after restart and after expiry | PASS |
| T-07 | The action changes after approval | B2, B3 | Fingerprint and preconditions rebuilt before dispatch | The gap between the last check and the action | Change each field in turn; expect 100% refusal | PASS |
| T-08 | A secret leaks through model context | B4 | Masking in the core, a second scan in the gateway, no sending when unsure | Detection can miss a secret it does not recognise | Planted secrets in every field, format and encoding tested | PASS for the listed kinds; misses are listed in MODEL_GATEWAY.md |
| T-09 | A screenshot leaks private information | B4 | Off in Phase 1. Later: small region, local detection, solid cover, audit | Text recognition can miss small, rotated or covered text | Synthetic images, from the first use of vision | NOT TESTED: later phase |
| T-10 | A payment, record or email is created twice | B3 | Effect key, idempotency key, search before create, no blind retry | Targets with no key, constraint or search | Crash and timeout at every step, in four target modes | PASS, see EVALUATION_PLAN.md |
| T-11 | A desktop worker crashes in the middle | B3, B7 | Separate process; the action goes to verification | An unverifiable target stays UNCERTAIN | Kill the worker at every step | PASS while the driver runs; not at every step |
| T-12 | A Windows automation call never returns | B3 | Time limits, then the process is ended | The call may already have acted | Worker that sleeps in native code | PASS on Linux |
| T-13 | Recovery uses an old checkpoint | B7 | State comes from events; the application is read again first | A lost final event cannot be detected from the log | Remove the last events; change the application while DeskPilot is off | Partly: lost events yes, application changed while off no |
| T-14 | Something other than the core reaches a driver | B3 | Drivers live in workers that accept only the core's channel and current Stop number; no debugging port | Same-user malware can start its own automation | Each process tries to call each driver | PASS on Linux |
| T-15 | The model produces harmful arguments | B2 | Strict schema per tool, path checks, no shell or code tool | A valid but wrong value | Generated bad inputs: path traversal, oversized, wrong type, odd Unicode | Partly: fixed list of bad inputs |
| T-16 | An MCP server swaps a tool's definition | B6 | Saved snapshot; any change blocks the tool until reviewed | Behaviour can change while the definition stays the same | Change the description, schema and name between calls | PASS |
| T-17 | The user moves the mouse during foreground work | B3 | Input is told apart, then the task pauses | Input in the last few milliseconds | Real and synthetic input together; Windows only | NOT TESTED: Windows |
| T-18 | Recording captures private work | B1, B7 | Off by default; one chosen session and window | The chosen window itself may show something private | Activity outside a session creates no events | NOT TESTED: later phase |
| T-19 | Another program claims the pipe name first | B5 | Random name, first-instance flag, the core proves itself | Same-user malware | Create the pipe first; expect start-up to refuse | PASS on Windows |
| T-20 | Text in an approval is made to mislead | B5 | Plain text, marked invisible and mixed-script characters, before and after values | A tired person approves anyway | Values with right-to-left and look-alike characters | PASS |
| T-21 | Log or crash files leak data | B7 | Redaction at the logger; no raw arguments in errors | Third-party library logs | Search every produced file for planted secrets | PASS |
| T-22 | A malicious Python or npm package | All | Few dependencies, locked versions with hashes, audits | A new, unknown compromise | Lock-file check in every build | Lock file and audit done once; no build server yet |

**Accepted limit, unchanged:** malware already running with the user's privileges may bypass DeskPilot.
