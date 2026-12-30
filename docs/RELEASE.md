# Distributing TerraMind

The experimental alpha uses version `0.2.0a2` (Python pre-release syntax) and
Git tag `v0.2.0a2`. Apache-2.0 applies to project code; third-party datasets
retain their own terms. Do not distribute research Vaults, user data or credentials.

## Build and verify

From the source checkout, run:

```bash
python -m unittest discover -s tests -q
python -m pip install build twine
python -m build
python -m twine check dist/*
```

Install the wheel in a clean virtual environment and run `terramind --help`,
`terramind-service --help` and `terramind-private --help`. The core distribution
uses the standard library; see the optional requirements files for other engines.

## GitHub

After review, create a pre-release from the verified main commit with tag
`v0.2.0a2`, mark it as a pre-release, and attach the wheel, source tarball
and SHA-256 checksums. Use the changelog as the release notes.

## PyPI

The proposed distribution name is `terramind-research`. Its availability
and owner permissions must be verified before publication. Use an authorized
PyPI publishing account / Trusted Publisher. Test publishing separately
and upload only the verified distribution. Do not commit upload credentials.

## Container registries

```bash
docker build -t terramind-research:0.2.0a2 .
docker compose up -d
docker compose ps
```

After testing the image and confirming registry ownership, tag the same image
for an authorized GitHub Container Registry or Docker Hub namespace, authenticate
using the registry's supported method, then push. Configure a persistent private
Vault volume; see [autonomous deployment](AUTONOMOUS_SERVICE.md).

## Other source forges

Mirror the public Git repository (including the tested release tag) to an
authorized Codeberg or GitLab project. Preserve commit history and the license.
Do not claim a platform release until its public artifact has been verified.
