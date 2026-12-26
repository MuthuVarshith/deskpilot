# System architecture

Owner of: components, how they connect, routes and the capability registry.

**The agent has no permission of its own. It proposes actions, and the harness is the only component allowed to reach application drivers.**

## 1. Components

```mermaid
flowchart LR
    U([User]) --> D[Desktop shell<br/>button, panel, pointer]
    U -. Stop .-> S[Supervisor]
    D --> C
    A[Agent host<br/>scripted or model] -->|proposal| C
    A -->|masked request| MG[Model gateway]
    MG --> P[(NVIDIA, Gemini)]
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

The model planner (`agent_host/planner.py`) works one action at a time: the model sees the request, the tools and the masked results so far, and answers with one action. It ends when the model says so, when the model gives no usable answer, when the same failed proposal comes 3 times, when Stop is pressed, or after 60 steps. An action that FAILED with the effect ABSENT may be proposed once more, as the contract allows. The core decides whether a person must approve that.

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

Teaching and correction produce workflow versions. A workflow is a list of proposals with inputs, so replay passes through the same gateway, approvals and verification. A workflow cannot carry an approval, a permission or a lower risk. This arrives in Phase 5 and needs no change to the harness.

## 7. Tasks at a set time

A task can be planned for later, once, daily, on weekdays or weekly. The person asks for it by voice or typing, and the model proposes `schedule.create`, or the panel adds it directly. Code: `core/schedule.py`.

- **The person always agrees first.** A proposed plan is shown with its task, time and repetition.
- **A plan holds a request and a time, nothing else.** Each is one small file in `schedule` in the data folder. It holds no approval, and a request with a secret in it is refused. When the time comes, the task starts as if the person had typed it then, and every approval is still asked.
- **Never twice.** The plan is marked as missed on the disk before the task starts, and the mark is taken away once it has started. After a crash in between it shows as missed, and the person decides.
- **Never silently late.** If DeskPilot was closed, stopped or busy for more than 15 minutes after the time, the task is not started. It shows as missed. A repeating one goes on at its next time.
- The clock on the wall counts, so 9:00 stays 9:00 when daylight saving changes. At most 50 plans.

Limits: the laptop must be on, awake and signed in, and DeskPilot must be running. DeskPilot does not wake a sleeping laptop. A locked screen blocks mouse and keyboard. If nobody is there to answer a question, the task waits.
