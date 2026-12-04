# GitHub deployment access

The `Deploy public MCP no-auth` workflow uses these repository Actions secrets:
`VPS_HOST`, `VPS_USER`, `VPS_PORT`, `VPS_SSH_KEY`, and `VPS_KNOWN_HOSTS`.
The known-hosts entry must come from an already verified connection to the VPS.

Use a dedicated Ed25519 key. Install its public key in the deployment user's
`authorized_keys` with this prefix:

```
restrict,command="/usr/local/sbin/trainbrain-github-deploy"
```

Install `deploy/github_ssh_dispatch.sh` at that path, owned by root with mode
0700, using the existing administrative connection. The current deployment user
is root because the pinned updater manages systemd and Apache. The forced
command denies interactive shells and arbitrary SSH commands; `restrict`
disables forwarding and PTYs. Repository deployment rights still permit code
from the publication branch to run through the privileged updater.

The dispatcher accepts only deployment of the current
`plugin-submission-draft` commit and the two fixed verification commands. It
serializes operations with a lock. A rerun for the active release verifies it
without reinstalling; an existing inactive release still requires inspection.
Workflow concurrency also prevents overlapping runs.

The workflow currently triggers when its own file changes on that branch.
It deploys the triggering commit's full SHA. Dispatcher changes require an
explicit administrative installation; they are not installed by the workflow.

When rotating the key, add the new restricted public key, replace the GitHub
secret, verify a successful run, then remove only the retired deployment key.
Never upload a personal administrative SSH private key as an Actions secret.

## Verification modes

The fixed SSH command names and argument restrictions are unchanged. The
verifier selects the current Europe/London date at execution time, with a
bounded Bristol Temple Meads–Bath Spa direct-service search (07:00–10:00 UK
local time). An empty result is a failure, not a substituted service. The
optional `--date` is for explicit diagnostics; it is not an historical fixture.
`--multi-interchange` remains an opt-in Aberdeen–Plymouth live diagnostic;
specific interchanges and leg counts are not promised by live timetables.

- `python deploy/verify_mcp.py --protocol-only`: public protocol, exact tool
  names, schemas and no-auth metadata.
- `python deploy/verify_mcp.py --read-only`: additionally verify current
  journey discovery, details, progress (no image), location and route details.
  This does not create production maps or schematics.
- Default invocation additionally exercises journey map and snapshot creation.
- `--service-progress` checks the actual returned service identity and state.
  Add `--progress-image` to exercise native/public PNG equivalence for that
  service. This creates a temporary public artifact and is not read-only.

Deterministic assertions for all four historical progress states, exact timing
and lateness remain in the isolated test suite (including the September service
identity in `tests/test_verify_mcp.py`). Run `python -m unittest discover -q`
with MCP and snapshot dependencies installed. Live verification does not assert
that a real train must be at a particular station at a predetermined time.

The progress verification step runs even if the full verifier fails, provided
the pinned deployment succeeded; health is checked independently unless the
workflow was cancelled. Failures are still failures. A change to the deployment
workflow on the publication branch triggers deployment; do not merge a verifier
review branch until a deployment has been approved.
