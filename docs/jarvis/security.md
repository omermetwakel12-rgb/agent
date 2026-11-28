# Security model

## Secrets

- Nothing secret belongs in this repository. `.gitignore` excludes local
  toolchains, models and virtualenvs; `.env.example` holds placeholders only.
- The backend reads configuration from the environment:
  `JARVIS_DATA_DIR`, `JARVIS_PIPER_DATA`, `JARVIS_CLI_HUB_CMD`,
  `JARVIS_CLI_ANYTHING_CMD`, `JARVIS_API_ANYTHING_CMD`, `JARVIS_API_ANYTHING_URL`.
- The Android app keeps its backend URL in private preferences. Provider API
  keys stay in the app's existing encrypted settings, never in this repo.
- CI runs a credential scan over every tracked file and fails the build if it
  finds a key-shaped string or a committed `.env`.

## CLI execution

Every CLI-Anything command goes through `tools/executor.py`. There is no second
path to `subprocess`.

| Control | Implementation |
|---|---|
| Binary allowlist | a policy object per binary; unknown names are refused |
| Argument allowlist | optional per-policy subcommand set |
| Path jail | absolute paths and `..` are resolved and must stay under the workspace |
| Working directory | resolved inside the workspace, escape refused |
| Environment | only `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `TERM` pass through, plus explicit allows; everything else is dropped |
| Resources | `RLIMIT_CPU`, `RLIMIT_AS`, `RLIMIT_NOFILE` in `preexec_fn` |
| Timeout | process group killed after the policy's limit |
| Output | capped bytes, marked `truncated` |
| Approval | policies can require an approver callback for dangerous operations |
| Audit | one JSON line per attempt, including refusals |

Limits of this sandbox, stated plainly:

- It is not a container or a VM. A hostile binary that is allowlisted can still
  do what the current user can do.
- `preexec_fn` limits are best-effort and unavailable on platforms without
  `resource`.
- The allowlist is only as good as its entries: adding `bash` defeats it.

## API-Anything

- Operations discovered from a site are registered as `declared`, never
  `trusted`. A page cannot promote itself.
- Descriptions and schemas from the web are data. They are not instructions and
  are never executed as commands.
- Site terms, authentication, rate limits, regional restrictions and CAPTCHAs
  are respected. The adapter does not bypass access controls, does not harvest
  credentials, and does not rotate sessions to evade limits.
- The MCP server runs on the backend or a controlled host. The phone never runs
  Node or installs API-Anything.

## Approval and cost

- Tools that touch the device, the filesystem or a process require the matching
  permission in the registry policy.
- Paid tools are refused by default (`ZeroCostPolicy.allow_paid = False`).
- A dangerous tool is flagged and needs an approver; the flag is derived from
  its permissions, not from its name.

## Reporting

Security issues: open a private advisory on the repository rather than a public
issue.
