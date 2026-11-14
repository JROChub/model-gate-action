"""Observe exact-ID download acceptance and content-substitution rejection."""
import json
import os
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from verify_download import verify

pins = {name: os.environ[key] for name, key in [
    ('model_sha256', 'MODEL_DIGEST'), ('receipt_sha256', 'RECEIPT_DIGEST'),
    ('manifest_sha256', 'MANIFEST_DIGEST'), ('contract_sha256', 'CONTRACT_DIGEST')]}
pins['trusted_public_key'] = Path('independent-test-public.der')
root = Path('downloaded')
assert os.environ['ARTIFACT_ID'].isdigit(), 'missing immutable artifact ID'
assert os.environ['ARCHIVE_DIGEST'], 'missing provider archive digest'
accepted = verify(root, **pins)
rejections = []
with tempfile.TemporaryDirectory() as temporary:
    for index, name in enumerate(['model.onnx', 'release-receipt.json', 'promotion.json']):
        changed = Path(temporary) / str(index)
        shutil.copytree(root, changed)
        target = changed / name
        target.chmod(0o600)
        raw = bytearray(target.read_bytes())
        raw[len(raw) // 2] ^= 1  # Same-size substitution, not just a filename mismatch.
        target.write_bytes(raw)
        try:
            verify(changed, **pins)
        except ValueError:
            rejections.append(name)
        else:
            raise AssertionError('substituted ' + name + ' was accepted')
    bad_key = Path(temporary) / 'untrusted.der'
    bad_key.write_bytes(b'candidate-controlled authority')
    try:
        verify(root, **{**pins, 'trusted_public_key': bad_key})
    except (ValueError, subprocess.CalledProcessError):
        rejections.append('unauthorized issuer')
    else:
        raise AssertionError('unauthorized issuer was accepted')
assert len(rejections) == 4
print(json.dumps({'schema': 'mfenx/publication-qualification/v1',
                  'artifact_id': os.environ['ARTIFACT_ID'],
                  'provider_archive_digest': os.environ['ARCHIVE_DIGEST'],
                  'verified': accepted, 'rejected_substitutions': rejections,
                  'production_authorized': False}, sort_keys=True))
