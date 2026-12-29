# Private offline research node

TerraMind can investigate unconventional scientific hypotheses without sharing
the operator's data, experiments or results with a central service. The private
CLI is an explicit local execution profile, not an anonymous online client.

```sh
python -m terramind.private_node world-capabilities
python -m terramind.private_node world-generate math.rational-polynomial-identity.v1 --seed 42
python -m terramind.private_node world-challenge CAMPAIGN_SHA
python -m terramind.private_node world-replay REPORT_SHA
```

Use the content addresses printed by the preceding commands in place of the
placeholders. The profile defaults to `~/.terramind/private-vault`, separate
from the standard node's repository-relative Vault. An operator can specify
`--vault /path/to/private-vault` before the command.

## Boundaries

- The default root is outside the checkout. On POSIX, a new Vault is
  owner-only, as are files and folders created by this process. Existing
  roots must belong to the operator and cannot grant group or other access.
  An existing symlink at the Vault root is rejected. On Windows, restrict the
  directory with OS ACLs; POSIX permission enforcement does not apply.
- The private CLI runs reviewed local operations only. Unclassified future
  commands, external acquisition, child process execution, peer serving,
  signing-key generation and bundle export are disabled. Locally imported
  evidence still requires normal signature/provenance and rights checks.
- A Python audit hook blocks Python-audited network and subprocess operations
  as a second line of defense. It is not OS isolation: native extensions,
  privileged administrators, other processes, untrusted directories and OS
  services are outside its enforcement. Use OS-level network isolation and
  storage encryption where confidentiality requires them. Use a trusted,
  local, nonsynchronized Vault path. The CLI does not encrypt existing files.
- The normal CLI works as before. Do not open the private Vault through the
  normal CLI for acquisition, export or sharing. Explicitly decide what to
  disclose; never publish the private Vault or its keys.
- Private research does not bypass access permissions, scientific evidence
  requirements or virtual-to-real review. DREAM may propose unconventional
  mathematical hypotheses; CHALLENGER retains failures, counterexamples
  and unresolved results, and replay remains available locally.

Private mode is not a claim that TerraMind is invisible to its operator,
the operating system, or any service contacted by another program.
