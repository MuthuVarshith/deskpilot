# Model gateway

Owner of: everything sent to a model provider, data labels and redaction.

## 1. Position

The gateway is its own process, and the only one that reads provider keys or opens a connection to a provider. The agent asks for a completion; it never gets a key, a client object or a provider address.

Phase 1 uses a **fake provider** that records what it receives. That makes “no planted secret was sent” a test of bytes, and needs no key or network.

## 2. Two layers

1. **Core.** Tool results are labelled and masked before the agent host sees them. The agent never holds a real secret.
2. **Gateway.** It scans the final request again, without trusting the labels. A label from the agent can raise sensitivity, never lower it.

## 3. Path of a request

1. Check the size limit and the “local only” setting.
2. Expand the request: every text, file extract, tool result and image.
3. Classify each piece.
4. Replace what may be replaced, such as `[BANK_ACCOUNT_1]`.
5. Block if any piece is still UNKNOWN.
6. Save the audit row. If it cannot be saved, do not send.
7. Send, with a time limit.
8. Record the outcome. Mark the answer with origin MODEL.

## 4. Labels

| Sensitivity | Hosted model | Local model |
| --- | --- | --- |
| PUBLIC | Yes | Yes |
| INTERNAL | Yes, unless “local only” is on | Yes |
| PERSONAL | As a placeholder | User's choice |
| SECRET | As a placeholder, or blocked | As a placeholder |
| UNKNOWN | Blocked | Blocked |

Placeholders have no meaning outside the task. The core holds the real values and fills them in after policy checks, only in the approved application and field. Passwords stay with the user.

### What “cannot be safely classified” means

A detector cannot know what it failed to recognise. So the rule needs conditions that a program can check. A piece is UNKNOWN when:

- a detector failed, timed out or disagreed with another;
- the file type is unsupported, encrypted or damaged;
- the text contains long encoded data that cannot be decoded and scanned;
- it exceeds the scanning limit;
- it came from a blocked application or field.

Ordinary text in which every detector ran and found nothing is allowed. **It is not proven safe.** This is the most important limit of the gateway.

## 5. Detection

| Method | Finds |
| --- | --- |
| Field markers and labels | Password boxes, “Account number” |
| Known formats with checksums | Cards, IBAN, some government IDs |
| Key patterns | Common API key and token shapes |
| Randomness score | Unusual long strings; can be wrong |
| Values already seen as secret in this task | The same value in another form, including base64, URL encoding and split by spaces |
| The user's own list | Anything they add |

### Known limits, tested in Phase 1

Not detected: a password with no label, an account number with no label, a key written backwards when it was not seen before, a secret described in words, and rot13. If the first part of a split key looks harmless, up to 19 of its characters can be sent while the rest is hidden.

False alarms, measured on invented values with fixed seeds: 18 of 3,000 random record IDs, 100 of 1,000 file hashes and 111 of 1,000 numbers of 13 to 16 digits were hidden although harmless. This is the safe direction, but a hidden record ID can stop a step.

## 6. Provider interface

**A model on this computer** is the provider `local`. It speaks to a model program at 127.0.0.1, port 8131, such as llama.cpp's server, which the user starts. It has no key, works with “local only” on, and secrets are still hidden from it. The address is fixed, so it can never point to another machine. Another program on the same computer could answer at that port; its answer is only a proposal, like every model answer.

**A small model is held to the right form.** Small models often know what to do but write it wrongly. So for `local`, and only for it:

- The request carries a `form`: a JSON schema with one choice for each tool, plus `finish` and `give_up`. The model program turns it into a grammar, so the model cannot write an unknown tool, a missing argument or a wrong key. The agent builds it from DeskPilot's own tool list (`agent_host/small.py`). An outside program's description of its tool is never in it.
- The gateway accepts only a few words of JSON schema in it (`Form` in `gateway.py`), at most 60,000 characters, no text patterns and no large counts. Anything else is BLOCKED_LOCALLY. The form is scanned for secrets, counted in the size and saved in the audit row like the rest of the request.
- A hosted provider never receives a form, also when the agent sends one.
- The form is only a help. The gateway still refuses an answer in the wrong form, and the core still checks every proposal. A form cannot make a value true. For that reason it does not force the pattern of an email address: a model that must write an address would invent one.
- The model gets shorter rules and a shorter tool list, because reading is slow without a graphics card. It writes its reason first. Each request starts with the exact text of the one before, so the model program reads only what is new, until an old long result is shortened.
- An answer is cut off after 2,000 tokens, and then refused.

One interface serves NVIDIA NIM, Gemini and later providers: `probe`, `complete`, `count_tokens`, `cancel`. The result is normalised to text or a proposed action, usage, latency, and an error class.

- Capabilities are probed for each configured model and stored with their date. No model name, limit or price is written into code.
- A proposed action must match ACTION_EXECUTION_CONTRACT.md. A bad answer gets one repair attempt, then fails.
- NVIDIA is called through its OpenAI-style chat endpoint. Gemini is called through the Interactions API, because Google now calls the older one legacy. Google keeps requests by default (1 day on the free tier), so DeskPilot always sends `store: false`.
- Text from a tool is sent as quoted data, marked untrusted, never as a system or assistant message.
- An answer cut off by the length limit is refused, so half an action is never used. Redirects are not followed. Provider error text is thrown away, because it can repeat what was sent.
- If a provider names a waiting time it is respected, up to 30 seconds.
- Errors are normalised to RATE_LIMITED, TIMEOUT, UNAVAILABLE, KEY_REFUSED, BAD_KEY, REJECTED, BAD_OUTPUT and BLOCKED_LOCALLY. Only the first three are retried, up to 3 times, within the task's budget.
- Switching provider sends the data to another company. It happens only if the user has allowed that provider, and it is recorded.

NVIDIA's trial terms exclude production use and personal or confidential data, and Gemini's free tier may use content to improve Google's products. Both are for invented data only during development.

### Keys

Keys are kept in Windows Credential Manager. There is no other store and no fall-back to a file. The user types a key into a terminal window with `python -m deskpilot.model_gateway.keys set nvidia`; it is not shown, and it is refused if it comes from a pipe. `remove`, `models` and `probe` are the other commands. A saved key with a line end or other hidden character is refused as BAD_KEY before any call, because Python's own error message would quote the key. Any program of the same Windows user could read the entry (SECURITY_MODEL.md).

## 7. Audit

Each row holds the time, provider, model, sizes, tokens, labels, counts of each placeholder type, the decision, the outcome, and a keyed digest. The user can view the exact masked content. Real values are never in the audit.

## 8. Screenshots (designed now, built with the first vision use)

- Capture only the smallest region needed, from an approved window. Never the whole desktop by default.
- Password managers, banking sites and DeskPilot's own windows are excluded.
- Local text recognition and field positions find sensitive areas, which get a solid cover, not a blur.
- The covered image is scanned again. If anything is still found, it is not sent.
- Raw images stay in memory. The masked copy is kept only when evidence needs it, for 7 days by default (proposed).
- Each capture has an audit row: window, region, reason, detections and deletion time.

**Test set:** API keys, password-like strings, email addresses, personal information, text in very small controls, rotated text, partly covered text, low contrast, dark mode, several languages, and 100 to 200% display scaling. Results are reported as a miss rate for each group.

**What local detection cannot guarantee:** reading text that recognition cannot read, understanding that a harmless-looking sentence is private, or recognising a face, signature or document by its look. Images with low recognition confidence are treated as UNKNOWN and blocked.
