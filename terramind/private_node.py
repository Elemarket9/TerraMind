"""An offline research CLI for operator-controlled, unpublished experiments.

This is a privacy profile for trusted TerraMind code, not an OS sandbox.
"""

from pathlib import Path
import os
import stat
import sys

# Explicitly reviewed, local-only operations. New CLI operations must be
# classified before they can run here; external acquisition and sharing are
# intentionally unavailable. All scientific validation remains unchanged.
LOCAL_COMMANDS = frozenset(
    """
ingest-ghcn ingest-ghcn-harvest verify manifest observations replay
question-weather-plan question-weather-analyze question-weather-replay
queue-status catalog-entries replay-catalog decode-glm join-scene
replay-lightning decode-goes replay-raster analyze-raster replay-raster-analysis
analyze analysis-results replay-analysis analyze-temporal associate-temporal
coverage-plan coverage-run coverage-results coverage-replay replay-temporal eagle-eye-plan eagle-eye-run eagle-eye-results eagle-eye-replay eagle-followup-plan eagle-followup-run eagle-followup-results eagle-followup-replay eagle-eye-sky eagle-eye-sky-results eagle-eye-blindspots eagle-eye-tess eagle-eye-tess-results decode-solar replay-solar register-challenge challenge
replay-challenge decode-kepler replay-kepler discover-dimming replay-dimming
challenge-dimming replay-dimming-challenge dream-propose replay-dream
dream-challenge replay-dream-challenge oracle-fit oracle-evaluate oracle-issue
oracle-resolve replay-oracle discover-formula replay-formula challenge-formula
replay-formula-challenge evolution-retrain evolution-assess replay-evolution
evolution-init evolution-apply evolution-rollback evolution-status wild-dream
replay-wild cold-screen replay-cold-screen cold-confirm replay-cold-confirm
peer-import peer-replay invention-capabilities invention-propose invention-assess
invention-generate invention-screen invention-confirm invention-replay
invention-adapt water-generate water-screen water-confirm water-replay
plant-generate plant-screen plant-confirm plant-replay mineral-atlas ocean-summarize ocean-replay world-capabilities
world-create world-generate world-challenge world-replay world-evolve-plan
research-plan research-run research-status research-replay cycle-plan cycle-status cycle-replay biodiversity-decode biodiversity-replay bio-ingest bio-decode bio-plan bio-fit bio-challenge bio-replay bio-status bio-discover bio-discovery-replay planet-screen planet-replay ocean-decode online-plan online-status online-replay
world-evolve-run world-evolve-assess world-evolution-replay world-repair-audit
transfer-policy transfer-dossier transfer-event transfer-import-event
transfer-register transfer-status transfer-untrust transfer-feedback transfer-replay
""".split()
)


def require_local_command(command: str) -> None:
    if command not in LOCAL_COMMANDS:
        raise ValueError(f"Command {command!r} is not enabled for private offline research")


def default_vault() -> Path:
    return Path.home() / ".terramind" / "private-vault"


def prepare_vault(root: Path) -> None:
    """Create a new owner-only POSIX root or reject an unsafe existing root."""
    root = Path(root).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Private Vault must be a real directory, not a symbolic link")
    if os.name == "posix":
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Private Vault must be owned by the current user with mode 0700")


def deny_external(event: str, args: tuple) -> None:
    """Block Python-audited network access and child process execution."""
    if (
        event.startswith("socket.")
        or event
        in {
            "subprocess.Popen",
            "os.system",
            "os.exec",
            "os.posix_spawn",
            "os.spawn",
            "os.fork",
            "os.forkpty",
            "os.startfile",
        }
        or event.startswith("os.startfile/")
    ):
        raise PermissionError("Private research profile blocks network and child process access")


def entrypoint() -> int:
    # Only the standalone CLI changes the process umask and audit hooks.
    # The normal CLI and library calls keep their existing behavior.
    os.umask(0o077)
    sys.addaudithook(deny_external)
    from .__main__ import main

    return main(private=True)


if __name__ == "__main__":
    raise SystemExit(entrypoint())
