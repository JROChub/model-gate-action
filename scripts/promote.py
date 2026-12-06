"""Verify a private snapshot and expose content-bound promotion candidates.

This prepares artifacts for a protected publisher; it neither publishes nor
authorizes serving. Deployment must independently reverify the downloaded bytes.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


def snapshot(source, destination, maximum):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(source, flags)
    with os.fdopen(fd, "rb") as src:
        before = os.fstat(src.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= maximum:
            raise ValueError("promotion source is not a bounded regular file")
        digest, length = hashlib.sha256(), 0
        with destination.open("xb") as dst:
            while block := src.read(min(1024 * 1024, maximum + 1 - length)):
                length += len(block)
                if length > maximum:
                    raise ValueError("promotion source grew beyond bound")
                digest.update(block); dst.write(block)
            dst.flush(); os.fsync(dst.fileno())
        after = os.fstat(src.fileno())
        if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                or length != before.st_size):
            raise ValueError("promotion source changed during acquisition")
        destination.chmod(0o400)
        return "sha256:" + digest.hexdigest(), length


def policy():
    """Signature-profile and environment options, already validated by the action."""
    options = ["--require-algorithm=" + name for name in os.environ.get("MFENX_REQUIRE_ALGORITHM", "").split()]
    if os.environ.get("MFENX_EXPECTED_ENVIRONMENT"):
        options.append("--expected-environment-sha256=" + os.environ["MFENX_EXPECTED_ENVIRONMENT"])
    return options


def main():
    parent = Path(os.environ["MFENX_PROMOTION_DIRECTORY"]).absolute()
    if any(c in str(parent) for c in "\r\n"):
        raise ValueError("promotion directory must be a single-line path")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="verified-", dir=parent))
    accepted = False
    try:
        model, size = snapshot(os.environ["MFENX_MODEL"], root/"model.onnx", 16 * 1024**3)
        receipt, _ = snapshot(os.environ["MFENX_RECEIPT"], root/"release-receipt.json", 65536)
        snapshot(os.environ["MFENX_TRUST_KEY"], root/"issuer-public.der", 4096)
        command = ["mfenx-gate", "verify", "--trusted-public-key=" + str(root/"issuer-public.der"),
                   "--model=" + str(root/"model.onnx"),
                   "--expected-contract-sha256=" + os.environ["MFENX_APPROVED_CONTRACT"],
                   *policy(), "--", str(root/"release-receipt.json")]
        result = subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
        verification = json.loads(result.stdout)
        if (verification.get("status") != "ATTESTATION_VERIFIED"
                or verification.get("artifactStatus") != "MATCH" or verification.get("contractStatus") != "MATCH"):
            raise ValueError("complete verification required for promotion")
        if os.environ.get("MFENX_EXPECTED_ENVIRONMENT") and verification.get("environmentStatus") != "MATCH":
            raise ValueError("bound environment required for promotion")
        decision = {"schema": "mfenx/verified-promotion/v1", "model_sha256": model, "model_bytes": size,
                    "receipt_sha256": receipt, "contract_sha256": os.environ["MFENX_APPROVED_CONTRACT"],
                    "replay_status": "NOT_PERFORMED", "deployment_authorized": False}
        raw = (json.dumps(decision, sort_keys=True, separators=(",", ":")) + "\n").encode()
        (root/"promotion.json").write_bytes(raw)
        (root/"promotion.json").chmod(0o400)
        outputs = {"artifact-sha256": model, "receipt-sha256": receipt,
                   "verified-model": str(root/"model.onnx"), "verified-receipt": str(root/"release-receipt.json"),
                   "promotion-manifest": str(root/"promotion.json"),
                   "promotion-manifest-sha256": "sha256:" + hashlib.sha256(raw).hexdigest()}
        with open(os.environ["GITHUB_OUTPUT"], "a") as handle:
            for key, value in outputs.items():
                handle.write(f"{key}={value}\n")
        accepted = True
        print(json.dumps(decision, sort_keys=True))
    finally:
        if not accepted:
            # Only this process's unpublished temporary snapshot is removed.
            import shutil
            shutil.rmtree(root)


if __name__ == "__main__":
    main()
