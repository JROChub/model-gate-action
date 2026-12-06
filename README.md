# MFENX model-gate action

Verify a signed release receipt, its exact model artifact and an independently
approved evaluation-contract digest. All checks run on your runner. The action
does not upload model files, create an account, issue receipts or replay inference.

Verification is free, including commercial use. The action requires the
separately installed **MFENX Gate 1.3.1** CLI and Bash.

The v5 action defaults to Gate 1.3.1 and preserves the four required inputs and
Receipt v1 verification transcript. Existing v1 revisions remain unchanged.
An explicit `gate-version` may select 1.0.0, 1.0.1 or retained 1.1.0 release
candidates when reproducing historical qualification. Installing a current
verifier does not rewrite receipts or qualify a different measured runtime.

## Release Receipt v2 and post-quantum signatures

From v5.1, `gate-version` may also select Gate 1.4.0 or 1.5.0, which verify
Release Receipt v2 alongside Receipt v1. A Receipt v2 is signed with ML-DSA-87
alone or with a hybrid ECDSA P-256 + ML-DSA-87 signature and binds SHA-256,
SHA-384 and SHA-512 artifact digests. The trusted key file is the matching
v2 trust key (a hybrid trust key or an ML-DSA-87 SPKI DER), provisioned
independently of the change exactly like the P-256 key. The v5 default stays
Gate 1.3.1, so existing workflows are unchanged.

Two optional inputs constrain what is accepted:

- `require-algorithm`: space-separated signature profiles (`ecdsa-p256`,
  `hybrid`, `ml-dsa-87`). `ml-dsa-87` alone refuses classical-only receipts;
  `hybrid ml-dsa-87` accepts either post-quantum profile. Gate 1.4.0 or later.
- `expected-environment-sha256`: the independently approved measured-boot
  reference digest. The receipt must be a Receipt v2 whose `environment`
  binds that reference (`environmentStatus: MATCH`). Gate 1.5.0 only. This
  compares the receipt with your approved reference; hardware evidence is still
  verified by your attestation service.

```yaml
      - uses: JROChub/model-gate-action@<reviewed commit> # v5.1
        with:
          receipt: release/release-receipt.json
          model: release/model.onnx
          trusted-public-key: ${{ runner.temp }}/issuer-ml-dsa-87.der
          approved-contract-sha256: ${{ vars.MFENX_APPROVED_CONTRACT_SHA256 }}
          gate-version: '1.5.0'
          require-algorithm: ml-dsa-87
          expected-environment-sha256: ${{ vars.MFENX_APPROVED_ENVIRONMENT_SHA256 }}
```

The Gate 1.5.0 wheel has SHA-256
`f3feb9079c42b1aa80baf037ec01965e1279231728ae8c7aa7a19f29d9545213`; the 1.4.0
wheel has SHA-256
`be706a687417eb7c00042555706b928c266066709fe2912e16a296a40c9ece77`. Promotion
applies the same signature-profile and environment policy to the private
snapshot. Gate 1.5.0 also provides `mfenx-gate load` and `mfenx_gate.load`
for verifying the exact bytes handed to ONNX Runtime or Safetensors at load time.

## Release verification

The example below runs from a protected release workflow. Put the candidate
model and signed receipt at `release/model.onnx` and
`release/release-receipt.json`, or change those two paths.

Configure a protected `model-release` environment that permits only your trusted
release branch. Store these environment variables through your release authority:

| Variable | Value |
| --- | --- |
| `MODEL_RELEASE_TRUST_SPKI_BASE64` | Base64-encoded P-256 SPKI DER public key |
| `MODEL_RELEASE_CONTRACT_SHA256` | Approved digest, in `sha256:` plus 64 lowercase hexadecimal characters |

Neither value may be supplied by the candidate change or copied from its receipt.
Restrict who can change the workflow, environment and approval configuration.
Use the action's reviewed full commit SHA in production; the version tag below
identifies the release family.

```yaml
name: Verify model release
on:
  workflow_dispatch:

permissions:
  contents: read

jobs:
  verify:
    runs-on: ubuntu-24.04
    environment: model-release
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          ref: ${{ github.event.repository.default_branch }}
          persist-credentials: false

      - name: Install the checksum-pinned verifier
        shell: bash
        run: |
          set -euo pipefail
          python3 -c 'import sys; assert sys.version_info >= (3, 11)'
          wheel="$RUNNER_TEMP/mfenx_gate-1.3.1-py3-none-any.whl"
          curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 \
            https://mfenx.com/gate/downloads/mfenx_gate-1.3.1-py3-none-any.whl \
            --output "$wheel"
          printf '%s  %s\n' '62e287f10189599535533be8fce506e5c9f2dd6c86d84d882d8e51499c544704' "$wheel" | sha256sum --check --strict
          python3 -m venv "$RUNNER_TEMP/mfenx-gate"
          "$RUNNER_TEMP/mfenx-gate/bin/python" -m pip install --disable-pip-version-check "$wheel"
          printf '%s\n' "$RUNNER_TEMP/mfenx-gate/bin" >> "$GITHUB_PATH"

      - name: Materialize the independently trusted public key
        shell: bash
        env:
          MFENX_TRUST_SPKI: ${{ vars.MODEL_RELEASE_TRUST_SPKI_BASE64 }}
        run: |
          set -euo pipefail
          test -n "$MFENX_TRUST_SPKI"
          printf '%s' "$MFENX_TRUST_SPKI" | base64 --decode > "$RUNNER_TEMP/mfenx-issuer.der"

      - uses: JROChub/model-gate-action@a88ca3afa8246918f67a37e4c0417ef42f12d39a # Gate 1.3.1 implementation
        with:
          receipt: release/release-receipt.json
          model: release/model.onnx
          trusted-public-key: ${{ runner.temp }}/mfenx-issuer.der
          approved-contract-sha256: ${{ vars.MODEL_RELEASE_CONTRACT_SHA256 }}
```

The pinned wheel is checked before installation. Its dependencies follow the
versions declared in that release. Preinstall the same verified package in your
runner image when network access is unavailable.

## Acceptance

The job succeeds only when the receipt's structure, trusted-key signature,
validity, artifact binding and expected contract digest verify. The CLI reports
`ATTESTATION_VERIFIED`, `artifactStatus: MATCH` and `contractStatus: MATCH`.

`replayStatus` remains `NOT_PERFORMED`. A signature authenticates an issuer's
finite-evaluation statement; this action does not independently establish that
the evaluation ran or that a model is safe. Use the local CKODMK workflow when
your release policy requires behavioral replay.

Keep the verified artifact immutable between this check and deployment. This
action validates the supplied file; it does not supervise later model loading.
An invalid receipt, wrong key, changed model, expired statement or policy mismatch
fails the job. Input values are passed through environment variables and a
positional-argument delimiter, not interpolated into shell commands.

## Local tests

With Gate 1.3.1 on `PATH`, supply the public demonstration fixture directory:

```sh
python3 tests/test_action.py --fixtures /path/to/verify/example
```

With Gate 1.5.0 on `PATH`, `tests/test_action_v2.py --fixtures <same directory>`
re-signs the demonstration statement as hybrid and ML-DSA-87 Receipt v2 with
throwaway keys and exercises signature-profile, environment and promotion policy.

The fixture must contain `release-receipt.json`, `issuer-public.der` and
`model.onnx`. The test fixture's key and contract are test data, not production
trust configuration. Tests exercise the actual composite-action shell block,
including wrong-policy and leading-option rejection.

[Local verifier](https://mfenx.com/verify/) · [Documentation](https://mfenx.com/docs/)

## Rights

The [wrapper permission](LICENSE) covers this repository only. The Gate SDK and
other dependencies retain their own terms and notices; no broader MFENX product
rights are granted by this wrapper.

Content-bound promotion preparation

The four original inputs remain unchanged. The v5 default is Gate 1.3.1.
Optional `gate-version` selects an explicitly installed retained release; the
action does not install or implicitly upgrade Gate.

The rc3 wheel has SHA-256
`d2d57b482605539a1fb17f0da8890d036da7a270074b62b2d2e1446ea3509503`.
Its Receipt v1 verification remains compatible with this action. The action's
`model` input still identifies the plaintext receipt subject; ciphertext is not
silently substituted for that subject. The separate
[encrypted runtime profile](https://mfenx.com/docs/admission/encrypted/)
requires independently approved distribution and broker policy. Wrapper success
does not qualify confidential execution or authorize key release.

Set `promotion-directory` to prepare private snapshots before verification.
The action verifies those snapshots and returns `artifact-sha256`,
`receipt-sha256`, `verified-model`, `verified-receipt`, `promotion-manifest` and
`promotion-manifest-sha256`. The manifest uses `mfenx/verified-promotion/v1` and
explicitly reports `deployment_authorized: false` and `replay_status:
NOT_PERFORMED`. Original-path replacement cannot change the snapshots.

The directory is private staging, not an immutable repository or a boundary
against other malicious code running as the same runner user. Run promotion on
a protected runner without untrusted build steps. A publisher must store the
exact staged bytes under a content identity; a deployment must independently
verify the receipt, candidate and approved contract again, then enforce its
own release/runtime/policy admission. Never rebuild after verification, obtain
trust from the staged key file, or select a replacement object by filename or
mutable tag. This action does not configure a customer's registry, promote a
production artifact, replay inference or authorize serving by itself.

Immutable publication qualification

The CI qualification workflow uploads the verified demonstration snapshot to
GitHub Actions artifact storage and passes its immutable artifact ID to a
separate runner. The consumer downloads that ID, compares the model, receipt
and promotion-record SHA-256 values with the producer job outputs, and repeats
Gate verification with an independently fetched, checksum-pinned demonstration
public key. Same-size model, receipt and record mutations and an unauthorized
issuer must fail. Artifact retention is seven days; this transport is not a
permanent customer release registry.

`scripts/verify_download.py` accepts independently retained digest pins and a
separately provisioned public key. It never selects authority from a downloaded
key file. A successful check does not authorize serving. Production publication
must run under the protected release environment described above, with its own
release authority and policy; the public fixture authority is test-only.

Protected immutable release observation

The manual `protected-publication.yml` workflow runs only on `main`, under the
`mfenx-publication-qualification` environment. Its independently enrolled public
key, approved contract and fixture digests are protected configuration. The
branch requires the wrapper and download-boundary checks; administrators are
subject to those checks. This is a public demonstration authority, not a
customer production issuer.

[Run 43584975561](https://github.com/JROChub/model-gate-action/actions/runs/43584975561)
passed all three jobs. After independent download verification, the publisher
created [immutable release 445208667](https://github.com/JROChub/model-gate-action/releases/tag/publication-qualification-43584975561-1).
Asset 747114439 has SHA-256
`06a64a1e220967630a52741882a5b01b7801213f3e4013a8c0881554e6b99230`.
The credential successfully edited the draft asset, then a published-asset edit
was rejected. A fresh download contained the exact verified model, receipt and
promotion record. Release/asset identities and independently retained content
digests are required; filenames alone are insufficient. A missing release must
fail retrieval rather than select a replacement by name.

Repository administrators enroll release immutability through the administration
API. The publication job has contents-write permission, not administration
permission; protected enrollment does not replace observation of the actual
published immutable state and negative mutation test. The workflow neither
rebuilds the model after verification nor authorizes model serving.

The explicitly selected `1.1.0rc4` candidate retains the same action interface.
Its 39,999-byte wheel has SHA-256
`0d426d3ed5ba0209617e1585fc3360fc78c6145408b4cfeef862621d9008e35c`.
The v5 default is `1.3.1`; historical revisions keep their original defaults.
The action does not install or implicitly upgrade the verifier. Measured-boot reference support does not qualify confidential
model execution or change the action's artifact verification guarantee.

Gate 1.3.1 supports signed qualification-status inspection and status-enforced CPU
admission, including the bounded sealed external-ONNX distribution adapter. This action still verifies Receipt v1, artifact and contract bindings;
it does not verify execution proofs, replay inference, enroll a customer, or
authorize serving. Those operations retain separate decisions under the
[signed qualification procedure](https://mfenx.com/docs/qualification/).
Explicit `gate-version: '1.1.0'` preserves the previous stable SDK selection.

The v2 major retains its original Gate 1.1.0 default. The v3 major retains its
Gate 1.1.4 default. The v4 major retains its Gate 1.2.0 default; previous major tags remain unchanged. Selecting v5 is an explicit
verifier-version migration; the existing four inputs and promotion schema remain
compatible, and retained SDK versions require an explicit selection.

Current protected-publication observation

[Workflow 44237415493](https://github.com/JROChub/model-gate-action/actions/runs/44237415493)
completed with Gate 1.3.1 at action revision
`61b7c8e84617d1ff2c2238ec04f21c66cae2a407`. The provider returned immutable
release `449524694` and asset `761893262`. Downloading that exact asset matched
archive SHA-256
`06a64a1e220967630a52741882a5b01b7801213f3e4013a8c0881554e6b99230`.
Publisher and repository-owner controls each edited a draft asset successfully
and were denied published-asset mutation. The temporary owner control was
removed. A fresh anonymous download after that control matched the same bytes;
the anonymously installed current verifier authenticated the receipt, model and
independently configured contract. This is the public demonstration artifact;
replay and serving authorization remain separate operations.

The [signed observation](https://mfenx.com/evidence/qualification-status-v1/sequence-8/protected-publication.json)
uses the established publisher identity and the domain
`MFENX-PROTECTED-PUBLICATION-OBSERVATION-V1`, LF and the exact JSON bytes.
Its [detached signature](https://mfenx.com/evidence/qualification-status-v1/sequence-8/protected-publication.json.sig)
authenticates the operator's retained observation.
