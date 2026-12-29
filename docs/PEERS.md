# Decentralized evidence exchange — independent TerraMind nodes

Every node maintains its own Vault, signing identity, research tools and
active model. No blockchain, single cloud service, central brain or
account is required. This first distributed building block transfers
immutable research evidence between explicitly chosen peers and lets
the receiver independently reproduce supported results with the sender
offline. It is not yet global peer discovery, decentralized consensus,
federated training or network-wide automatic model promotion.

## Create independent identities and explicitly share evidence

```sh
python -m pip install -r requirements-peer.txt
python -m terramind peer-keygen /private/location/node-a.key
python -m terramind --vault /local/node-a-vault peer-export evidence.zip ROOT_SHA \
  --key /private/location/node-a.key --acknowledge-rights
python -m terramind --vault /local/node-b-vault peer-import evidence.zip \
  --trusted NODE_A_FINGERPRINT
python -m terramind --vault /local/node-b-vault peer-replay ROOT_SHA
```

Generate separate Ed25519 identities on each node. Keep private keys in
operator-controlled private storage: POSIX mode 0600, no overwriting,
and never included in bundles. The node ID is SHA-256 of its public key.
Exchange that fingerprint through a separate trusted route; a fingerprint
learned only from an untrusted incoming bundle does not authenticate the
sender. Locally pinned peer trust does not establish global identity.

Select root research addresses instead of exposing an entire Vault.
Export walks the exact known manifest dependency graph, including raw
originals and derived observations, deduplicates by SHA-256, signs a
canonical index of content addresses and byte sizes, and writes a portable
stored ZIP. Unknown schemas fail closed. No private keys, arbitrary local
files, credentials, or model-registry database are included.

**Data rights and audience review are the operator's responsibility.**
Explicit acknowledgement is required for every export. This version
refuses local-origin raw data, non-native GHCN snapshots, and URLs with
credential-like query fields. Known WDC-SILSO noncommercial sources
require both sender `--noncommercial` and receiver
`--allow-noncommercial` and remain subject to the original attribution
and usage terms. These checks do not confer rights or verify that
additional provider restrictions are satisfied. Raw observation archives
are never committed to the public code repository by this workflow.

## Direct peer pull instead of a centralized service

For a local demonstration, one peer serves the one selected bundle:

```sh
python -m terramind peer-serve evidence.zip --host 127.0.0.1 --port 8765
# On another independently operating node:
python -m terramind --vault /local/node-b-vault peer-fetch \
  http://127.0.0.1:8765/bundle.zip --trusted NODE_A_FINGERPRINT
```

HTTP is restricted to literal loopback; network-facing serving requires
an explicitly configured TLS certificate and private TLS key.
Remote fetch uses normal verified HTTPS, no redirects or credentials in
the URL. This simple server exposes only the explicitly selected bundle,
has no mutable/upload endpoint and no directory listing; **it is not an
access-control service**. Use public/reviewed material only for network-
facing serving; use independent file transfer for private evidence.
Do not expose the local Vault or signing keys. No scanning or automatic
discovery of unknown hosts.

Default payload budget 512 MiB, configurable up to 4 GiB; per-object,
file-count and dependency-depth bounds protect independent nodes from
resource exhaustion. Larger evidence may be split into individually
verifiable selections after supporting appropriate streaming decoders.
The import checks the signer pin, signature, exact ZIP membership,
sizes, hashes, schema, rights markers and full dependency closure in
an isolated temporary Vault before publishing to the recipient. No
untrusted archive path extraction. Identical objects are deduplicated;
dependencies publish before manifests. Interrupted import may leave
unreferenced immutable objects, not an invalid accepted root.
A content-addressed signed receipt is retained for each transfer.
A signed bundle authenticates bytes and the pinned node's assertion,
**not** the correctness of provider metadata or scientific claims.

Explicit `peer-replay` supports textual GHCN, solar, temporal, symbolic,
ORACLE and selected research artifacts. Native NetCDF/FITS products
may be integrity-verified through exchange, but native decoding of
peer-supplied files is not automatically performed. Only replay trusted
and properly isolated native source artifacts using existing commands.
A peer cannot remotely execute a formula, promote its own model on
the recipient, or force its scientific conclusions.

## Evidence

Two different Ed25519 identities, independent Vault directories, one
explicit loopback peer transfer: real Reykjavik GHCN temporal research
root. Recipient received the signed 75,070,881-byte (11-content-member)
bundle, verified the entire dependency closure, shut down sender server,
then independently rebuilt the exact same research result offline.
This is a real local transport and independent storage/replay test,
not a test across geographically separate computers or a production WAN.
Future nodes may be hosted by contributors individually, with explicit
trusted-peer exchange and independent scientific challenge.
