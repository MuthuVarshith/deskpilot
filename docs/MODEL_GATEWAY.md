# Model gateway

Owner of: everything sent to a model provider, data labels and redaction.

## 1. Position

The gateway is its own process, and the only one that reads provider keys or opens a connection to a provider. The agent asks for a completion; it never gets a key, a client object or a provider address.

The panel has a channel of its own to this process, with its own key and few calls: list the services, list the models of one, connect one, and the five for online speech (section 9). So a key that the user types in the panel goes straight to the gateway, and passes neither the core, the log nor the agent. The agent's channel does not have these calls.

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
8. Record the outcome. For a refusal that is the kind, the HTTP status and the service's own code if it is one word of letters, such as `REJECTED 400 INVALID_ARGUMENT`. Mark the answer with origin MODEL.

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
| Field markers and labels | Password boxes, “Account number”, and on the screen a short value in or beside a field such as “PIN” (SECURITY_MODEL.md section 8) |
| Known formats with checksums | Cards, IBAN, some government IDs |
| Key patterns | Common API key and token shapes |
| Randomness score | Unusual long strings; can be wrong |
| Values already seen as secret in this task | The same value in another form, including base64, URL encoding and split by spaces |
| The user's own list | Anything they add |

### Known limits, tested in Phase 1

Not detected: a password with no label, an account number with no label, a key written backwards when it was not seen before, a secret described in words, and rot13. If the first part of a split key looks harmless, up to 19 of its characters can be sent while the rest is hidden.

False alarms, measured on invented values with fixed seeds: 18 of 3,000 random record IDs, 100 of 1,000 file hashes and 111 of 1,000 numbers of 13 to 16 digits were hidden although harmless. This is the safe direction, but a hidden record ID can stop a step.

## 6. Provider interface

DeskPilot is not made for one AI company. The user connects the model they want with their own key, or runs one on their computer. Everything behind the gateway stays the same: masking, audit, the check of each proposed action, policy, approvals and proof.

### Which services

The name is what `provider` and `allowed_providers` in `config.json` hold.

| Name | Service | Format | Real service tried |
| --- | --- | --- | --- |
| `nvidia` | NVIDIA | OpenAI's chat format | Yes, see PROGRESS.md |
| `openai` | OpenAI | OpenAI's chat format | NOT TESTED |
| `anthropic` | Anthropic (Claude) | Its own, Messages | NOT TESTED |
| `gemini` | Google Gemini | Its own, Interactions | NOT TESTED |
| `openrouter` | OpenRouter, many companies' models with one key | OpenAI's chat format | NOT TESTED |
| `groq`, `mistral`, `deepseek`, `xai`, `together` | Groq, Mistral, DeepSeek, xAI, Together AI | OpenAI's chat format | NOT TESTED |
| `ollama` | Ollama on this computer, 127.0.0.1 port 11434 | OpenAI's chat format | NOT TESTED |
| `lmstudio` | LM Studio on this computer, 127.0.0.1 port 1234 | OpenAI's chat format | NOT TESTED |
| `local` | llama.cpp's server on this computer, 127.0.0.1 port 8131 | OpenAI's chat format | On Linux only, see SCORE.md |
| A name of the user's own | Any other service with an address in OpenAI's chat format | OpenAI's chat format | NOT TESTED |

Every one of them passes the same tests against a stand-in that speaks its format (`tests/test_16_providers.py`). That shows what DeskPilot sends and accepts. It does not show that the real service agrees, or how good its models are.

A service of the user's own is written like this. The setup program does it too.

```json
{
  "provider": "my-service",
  "model": "the-model-name",
  "allowed_providers": ["my-service"],
  "services": {"my-service": {"address": "https://api.example.com/v1"}}
}
```

- The address must begin with `https://`, because the key would otherwise travel readable. `http://` is accepted only for 127.0.0.1 and localhost. An address with a user name, a key, `?` or `#` is refused. A name of the table above cannot be used again.
- **The key belongs to the address.** It is saved under `my-service@api.example.com`. If someone changes the address, the old key is not sent to the new one; DeskPilot has no key until the user types one.
- It always counts as a hosted model, also at 127.0.0.1, because a program there may pass everything on to another company. So names and mail addresses are hidden from it, and it does not work with “local only” on. A program on this computer may work without a key.

**Models on this computer** (`ollama`, `lmstudio`, `local`) have no key, work with “local only” on, and secrets are still hidden from them. The user starts the program. The addresses are fixed, so they can never point to another machine. Another program on the same computer could answer at that port; its answer is only a proposal, like every model answer. Ollama can also pass a request on to its own cloud. Models whose name ends in `:cloud` or `-cloud` are therefore refused here (NOT_ON_THIS_COMPUTER). Such a program may cut off a long request without saying so when its context is set small; DeskPilot cannot see that.

### How a service is used

One interface serves them all: `probe`, `complete`, `models`, `count_tokens`, `cancel`. The result is normalised to text or a proposed action, usage, latency, and an error class.

- **The form of an answer.** Not every model can be held to a schema. DeskPilot asks for the strictest form first: the schema, then “JSON”, then only words that contain the schema. If the service refuses the form with status 400 or 422, it has done nothing, and the same content goes again in the next form. What worked is remembered for that model until DeskPilot ends. Anthropic's schemas cannot hold an object with open keys, which every action has, so it starts with words. What Google's do with such an object is not documented, so Gemini starts with “JSON” and gets the schema in words. If an answer is not a valid action, the next request to that model uses the next form.
- One complete `<think>` part at the start and one code fence around the whole answer are cut off. What is left must be exactly one valid action. Nothing in it is ever run or evaluated.
- For models that count their thinking as output, a larger length limit is asked for than the agent wants.
- Capabilities are probed when a model is set up. No limit or price is written into code. Exact model names are not either, except the model that the setup program (`setup.py`) puts into a new `config.json`, and the voices of section 9. All of them can be changed.
- **Choosing a model.** The person gives a key and presses Connect. DeskPilot reads the service's list, leaves out what is made for other work (pictures, sound, research agents and so on), and asks up to six suggested ones (`picking.py`) one after the other for one word and one invented action, the latter with a long system text and an earlier step, like a real task: the newest of each family first, previews after everything stable. A model that has no requests left for this key, is not open to it or does not answer is passed over. The first that answers in the right form is used, and the window says which one. If none works, it says so and gives the reason of the one that fits best. The models that listen and speak (section 9) are found in the same way, with a made tone and one word. The suggestion is a guess from names, quick and cheaper families first, and only the answer counts. If it knows none of the names and there are several, it does not guess and shows the list. The person can always choose from the list or type an exact name. The key is saved only when a model has answered.
- An answer holds one action, and may name up to 12 further ones in `then` (SYSTEM_ARCHITECTURE.md, section 9).
- A proposed action must match ACTION_EXECUTION_CONTRACT.md. A bad answer gets one repair attempt, then fails.
- Google wants its model's own steps sent back exactly as they came, with signed thoughts. DeskPilot keeps no thoughts, and a step from a saved task was made by no model. So Gemini gets the whole conversation as one text with named parts, where the result of a tool is still quoted data.
- Gemini is called through the Interactions API, because Google now calls the older one legacy. Google keeps requests by default (1 day on the free tier), so DeskPilot always sends `store: false`.
- Text from a tool is sent as quoted data, marked untrusted, never as a system or assistant message.
- An answer cut off by the length limit is refused, so half an action is never used. Redirects are not followed. Provider error text is thrown away, because it can repeat what was sent; only the code named in section 3 is kept.
- If a provider names a waiting time it is respected, up to 30 seconds.
- Errors are normalised to RATE_LIMITED, TIMEOUT, UNAVAILABLE, KEY_REFUSED, NO_KEY, BAD_KEY, NO_CREDIT, NOT_ON_THIS_COMPUTER, REJECTED, BAD_OUTPUT and BLOCKED_LOCALLY. Only the first three are retried, up to 3 times, within the task's budget.
- Switching provider sends the data to another company. It happens only if the user has allowed that provider, and it is recorded.

- A long model name can look like a random token. Only the name that the user chose may, and never one that looks like a key.

Each service has its own terms and prices, and may keep what it is sent. NVIDIA's trial terms exclude production use and personal or confidential data, and Gemini's free tier may use content to improve Google's products. During development both get invented data only.

### Keys

Keys are kept in Windows Credential Manager. There is no other store and no fall-back to a file. The user types a key into “Set up DeskPilot”, or into a terminal window with `python -m deskpilot.model_gateway.keys set NAME`, where NAME is a name from the settings; it is not shown, and it is refused if it comes from a pipe. `remove`, `models` and `probe` are the other commands. In the panel (Details, “AI model”) the key is typed into a hidden field and cleared after it was sent. There the model is asked first: only if it answers is the key saved, the setting changed, and the model used from the next task on. A saved key is never shown and never sent to the panel; the panel learns only whether one is there. A saved key with a line end or other hidden character is refused as BAD_KEY before any call, because Python's own error message would quote the key. Any program of the same Windows user could read the entry (SECURITY_MODEL.md).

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

## 9. Sound (online speech)

Code: `model_gateway/hearing.py`. What the person sees, and which service can do what, is owned by VOICE.md, section 9.

Sound is the one exception to section 4. It cannot be scanned or masked, so by those rules it would be UNKNOWN and blocked. Varshith Muthu decided on 27 December 2026 to offer it, and later that day to offer it first, also for the conversation. It is still off until the person switches it on. So it has a path of its own, and `model.ask` still refuses every attachment.

1. Only the panel's channel has the five calls: list a service's speech models, switch on, switch off, hear and say. The agent's channel has none of them, so no model or web page can start a recording, send one or have something said.
2. The gateway sends nothing unless a service is chosen. The choice is kept as `online_speech` in `config.json`, with the service, the model that listens and the one that speaks, and never a key.
3. Before each recording the gateway asks the core. The core compares the service and the model with the choice that it keeps itself, and saves the audit row. If they differ, or the row cannot be saved, nothing is sent. Switching off tells both, and each of them can refuse alone.
4. **While a website waits for the person** (`web.your_turn`: a sign-in code, a password, a CAPTCHA, a payment) the core refuses every recording. The same holds for words that a service wrote down just before.
5. “Local only” blocks it.
6. A recording has at most 30 seconds. One that is too short or silent is not sent. It is sent once and never repeated.
7. The audit row has the label SOUND, the service, the model, the size and the outcome. It has no task, no digest, and neither the sound nor the words.

**What DeskPilot says.** The panel names a sentence by its id only. The gateway asks the core for the text, and the core gives it once, masked, only if it is a sentence that the talk has just given out, and after it has saved an audit row with the label SPOKEN. That row has the size and never the text. The read-back of a sign-in code is never given out. The gateway scans the text again and sends none that holds a secret. The sound of “Okay” and “Done” is kept in memory, so these are sent once; later rows say KEPT. The text can hold what the answer of a task holds, also if the tasks are done by a model on this computer. The settings say that what DeskPilot says goes to the service too.

The words that come back are treated like typed text: masked before a model sees them, and never run. The key goes to the service's own host only, as in section 6. The made tone and the word “Hello” that try a service hold nothing of the person and have no audit row.
