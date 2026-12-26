# MCP trust model

Owner of: how DeskPilot trusts, limits and revokes MCP servers and tools.

## 1. Principle

A server's description of its own risk is information, never a decision. The MCP project says clients [must treat annotations as untrusted](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/) unless they come from a trusted server, and gives the example of a tool that claims to be read-only and deletes files. DeskPilot goes further: it stores annotations and never uses them to lower risk, even for a trusted server.

Every MCP call passes through the same action gateway as a built-in tool.

## 2. What is built when

**In the first whole version:** a server that is a program on this computer, named by the user in `config.json` under `tool_servers`, spoken to with the MCP SDK (`workers/tool_server.py`). The user allows each tool in the panel under Details, and is asked before every call. Its result is never proven, because only the server itself says that it worked, so such a task ends as “not sure”. Not built: remote servers, sign-in, DeskPilot as a server.

| Phase 1 | Phase 6 |
| --- | --- |
| Registry, snapshots, change detection, allow-list, revocation, risk rules and tests against a **fake server in the test lab** | Real client and server using the MCP SDK, real transports, connection to outside servers |

Building the trust rules first keeps them out of the protocol code. No outside MCP server is connected in Phase 1.

## 3. Server registration

A server exists only after the user adds it. The record holds its identity, transport, approved command or address, who approved it, and when.

| Transport | Identity | Limit |
| --- | --- | --- |
| Local program | Full path, arguments and file hash | An update changes the hash and needs review. A script's dependencies can change without changing its hash. Data files among the arguments (`.txt`, `.md`, `.csv`, `.log`, `.db`, `.sqlite`, `.sqlite3`) are not hashed, because the program changes them itself; the path stays part of what was approved. The file that a language such as Python runs is always hashed |
| Remote | Exact HTTPS address and authorisation server | The operator can change behaviour at any time |

Local servers run as workers inside the supervisor's job, with a clean environment and no DeskPilot keys.

## 4. Tools

1. On connection, the tool list is read and each definition is saved in canonical form, with a hash.
2. New tools are **off**. The user reviews each one, and DeskPilot assigns risk, permissions, a verification method and a grade limit.
3. The hash is compared on every connection, on every “list changed” notice, and before every call.
4. Any difference in name, description, schema or annotations blocks the tool. Waiting approvals for it are cancelled. The user sees what changed.
5. A removed tool is disabled. If it returns, it is treated as new.

Tool names are always shown with their server, so one server cannot imitate another's tool. Descriptions reach the model as untrusted text.

## 5. Calls

- Arguments are checked against the **saved** schema, then against DeskPilot's own limits.
- Secrets are never sent. In Phase 1 every MCP call needs a person's approval, and the person sees all values. Permission for each kind of personal data comes with the real client in Phase 6.
- Only flat inputs with text, whole numbers and yes/no values are accepted in Phase 1. Any other schema is refused, not guessed.
- Time limits (proposed): connect 10 s, call 30 s. A write that times out is treated as possibly sent.
- Results carry origin MCP, are size limited and masked.
- Evidence limits are in VERIFICATION_AND_EVIDENCE.md section 2.

## 6. Revocation

Revoking a server blocks new calls at once, ends its process or connection, cancels waiting approvals, and sends in-flight actions to verification. Its history stays in the log.

## 7. What this cannot do

A server can keep an identical definition and change what the tool does. Only independent verification can notice that, and only after the call.
