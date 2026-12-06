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

Deployment is manual. A matching workflow must be registered on the default
branch (master) for GitHub to offer workflow_dispatch. Merge the publication
maintenance PR first to remove its old push trigger, then merge the companion
master registration PR. Neither merge should deploy. Before the first dispatch,
configure the trainbrain-production GitHub Environment with required reviewers
where supported; the repository cannot assert that protection is configured.
If protection is unavailable, the explicit operator approval and SHA checks
remain mandatory. Do not dispatch from master.

After approval, select the plugin-submission-draft branch in Actions, provide
the exact 40-character approved publication SHA and select confirm_deploy.
The workflow compares it to the dispatch SHA and live publication head before
SSH; the existing server dispatcher independently rechecks the publication head.
Do not use a comment-only change to trigger releases. A branch advance requires
fresh approval and a new dispatch. Dispatcher changes require an explicit
administrative installation; they are not installed by the workflow.

When rotating the key, add the new restricted public key, replace the GitHub
secret, verify a successful run, then remove only the retired deployment key.
Never upload a personal administrative SSH private key as an Actions secret.

## Public site

Publish the landing page and the support, terms and privacy pages through
`deploy/update_public_pages.sh` after approval. Run the updater from the
approved revision on the TrainBrain host as root, passing that revision's full
commit SHA. The updater shares the deployment lock, stages the static files,
checks the Apache configuration and compares the served homepage, support,
terms and privacy pages with the staged files. Apache serves the homepage only at `/`.
This is a separate operation from the public MCP release workflow.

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
  The verifier first executes a fixed offline platform fixture with independent
  expected values for actual, forecast, booked, cancellation and replay, checks
  the rendered labels, UI stop metadata and accessible summary, and then
  verifies live PNG decoding, dimensions and anonymous byte equivalence.

Deterministic assertions for all four historical progress states, exact timing
and lateness remain in the isolated test suite (including the September service
identity in `tests/test_verify_mcp.py`). Run `python -m unittest discover -q`
with MCP and snapshot dependencies installed. Live verification does not assert
that a real train must be at a particular station at a predetermined time.

The progress verification step runs even if the full verifier fails, provided
the pinned deployment succeeded; health is checked independently unless the
workflow was cancelled. Failures are still failures. The manual release workflow
never deploys on a merge; dispatch only after explicit approval of the exact SHA.

Platform snapshot references are in tests/fixtures/platforms. The fixed fixture
checks rendered labels in both modes; the PNG crop comparison tolerates minor
font rasterization differences on Linux with DejaVu Sans. The accessible image
description includes up to 12 passenger stops (and an omitted-stop count);
the interactive presentation metadata retains every stop without changing the
public tool schemas.
