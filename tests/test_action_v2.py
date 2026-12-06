#!/usr/bin/env python3
"""Exercise the action block with Release Receipt v2 (Gate 1.5.0).

The public demonstration statement is re-signed here with throwaway hybrid and
ML-DSA-87 keys; nothing in this test is production trust.
"""

import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile

from mfenx_gate.receipt import (ALGORITHM_HYBRID, ALGORITHM_ML_DSA_87, _sign, generate_keypair,
                                hash_artifact_digests)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--gate-version", default="1.5.0")
    args = parser.parse_args()
    fixtures = args.fixtures.resolve()
    root = Path(__file__).resolve().parents[1]
    action = (root / "action.yml").read_text()
    marker = "      run: |\n"
    assert action.count(marker) == 1, "Review test extraction if the action structure changes"
    script = "\n".join(line[8:] for line in action.split(marker, 1)[1].splitlines())
    model = fixtures / "model.onnx"
    v1 = json.loads((fixtures / "release-receipt.json").read_text())
    statement = copy.deepcopy(v1["statement"])
    digests, size = hash_artifact_digests(model)
    statement["artifact"] = {"format": statement["artifact"]["format"], **digests, "bytes": size}
    reference = "sha256:" + "ab" * 32
    measured = dict(statement, environment={
        "profile": "tdx-efi-ram-cpu/v1", "reference_sha256": reference, "minimum_tcb_evaluation_number": 17,
        "measurements": {"mr_td": "11" * 48, "mr_config_id": "00" * 48, "xfam": "e702060000000000",
                         "rtmr_0": "22" * 48, "rtmr_1": "33" * 48, "rtmr_2": "44" * 48, "rtmr_3": "00" * 48}})
    approved = statement["contract_sha256"]

    with tempfile.TemporaryDirectory(prefix="mfenx-action-v2-") as temporary:
        work = Path(temporary)
        keys = {}
        for name, algorithm in (("hybrid", ALGORITHM_HYBRID), ("ml-dsa-87", ALGORITHM_ML_DSA_87)):
            private, public = generate_keypair(algorithm)
            (work / f"{name}.trust").write_bytes(public)
            (work / f"{name}.json").write_bytes(_sign(statement, private, "Action test issuer"))
            keys[name] = private
        (work / "measured.json").write_bytes(_sign(measured, keys["ml-dsa-87"], "Action test issuer"))

        def run(receipt, key, **overrides):
            env = {**os.environ, "MFENX_EXPECTED_GATE_VERSION": args.gate_version, "MFENX_ACTION_PATH": str(root),
                   "MFENX_RECEIPT": str(work / receipt), "MFENX_MODEL": str(model),
                   "MFENX_TRUST_KEY": str(work / key), "MFENX_APPROVED_CONTRACT": approved,
                   "MFENX_REQUIRE_ALGORITHM": "", "MFENX_EXPECTED_ENVIRONMENT": "", **overrides}
            return subprocess.run(["bash", "-c", script], env=env, cwd=temporary,
                                  capture_output=True, text=True, timeout=60)

        def accepted(result, environment="NOT_BOUND"):
            assert result.returncode == 0, result.stderr
            verified = json.loads(result.stdout)
            assert (verified["status"], verified["artifactStatus"], verified["contractStatus"]) == (
                "ATTESTATION_VERIFIED", "MATCH", "MATCH"), verified
            assert verified.get("environmentStatus") == environment, verified
            return verified

        def rejected(result, code=None):
            assert result.returncode != 0, "accepted: " + result.stdout
            if code is not None:
                assert result.returncode == code, (result.returncode, result.stderr)

        accepted(run("hybrid.json", "hybrid.trust"))
        accepted(run("ml-dsa-87.json", "ml-dsa-87.trust"))
        accepted(run("ml-dsa-87.json", "ml-dsa-87.trust", MFENX_REQUIRE_ALGORITHM="ml-dsa-87"))
        accepted(run("hybrid.json", "hybrid.trust", MFENX_REQUIRE_ALGORITHM="hybrid ml-dsa-87"))
        # Signature-profile policy refuses receipts outside it, including the classical v1 fixture.
        rejected(run("hybrid.json", "hybrid.trust", MFENX_REQUIRE_ALGORITHM="ml-dsa-87"))
        rejected(run("ml-dsa-87.json", "hybrid.trust"))
        v1_run = run("unused", "unused", MFENX_RECEIPT=str(fixtures / "release-receipt.json"),
                     MFENX_TRUST_KEY=str(fixtures / "issuer-public.der"))
        accepted(v1_run, environment=None)
        rejected(run("unused", "unused", MFENX_RECEIPT=str(fixtures / "release-receipt.json"),
                     MFENX_TRUST_KEY=str(fixtures / "issuer-public.der"), MFENX_REQUIRE_ALGORITHM="hybrid ml-dsa-87"))
        rejected(run("hybrid.json", "hybrid.trust", MFENX_REQUIRE_ALGORITHM="rsa"), 2)
        rejected(run("hybrid.json", "hybrid.trust", MFENX_REQUIRE_ALGORITHM="--help"), 2)
        # Measured environment binding.
        accepted(run("measured.json", "ml-dsa-87.trust"), environment="NOT_CHECKED")
        accepted(run("measured.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT=reference), environment="MATCH")
        rejected(run("measured.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT="sha256:" + "cd" * 32))
        rejected(run("ml-dsa-87.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT=reference))
        rejected(run("measured.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT="sha256:AB"), 2)
        rejected(run("measured.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT="x\n--help"), 2)
        # Promotion applies the same policy to the private snapshot.
        output = work / "github-output"
        stage = {"MFENX_PROMOTION_DIRECTORY": str(work / "private-stage"), "GITHUB_OUTPUT": str(output)}
        promoted = run("measured.json", "ml-dsa-87.trust", MFENX_REQUIRE_ALGORITHM="ml-dsa-87",
                       MFENX_EXPECTED_ENVIRONMENT=reference, **stage)
        assert promoted.returncode == 0, promoted.stderr
        assert json.loads(promoted.stdout)["deployment_authorized"] is False
        rejected(run("hybrid.json", "hybrid.trust", MFENX_REQUIRE_ALGORITHM="ml-dsa-87", **stage))
        rejected(run("ml-dsa-87.json", "ml-dsa-87.trust", MFENX_EXPECTED_ENVIRONMENT=reference, **stage))
        assert len(list((work / "private-stage").iterdir())) == 1, "rejected promotions must leave no snapshot"
    print("PASS: hybrid and ML-DSA-87 receipts; signature-profile policy; measured environment; promotion policy")


if __name__ == "__main__":
    main()
