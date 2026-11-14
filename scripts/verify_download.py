"""Reverify downloaded publication bytes against independently retained pins."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from promote import snapshot


def digest_argument(value):
    if re.fullmatch(r'sha256:[0-9a-f]{64}', value) is None:
        raise argparse.ArgumentTypeError('expected sha256:<64 lowercase hexadecimal digits>')
    return value


def verify(root, *, model_sha256, receipt_sha256, manifest_sha256, contract_sha256, trusted_public_key):
    with tempfile.TemporaryDirectory(prefix='mfenx-download-') as directory:
        staged = Path(directory)
        for name, maximum, expected in [
            ('model.onnx', 16 * 1024**3, model_sha256),
            ('release-receipt.json', 65536, receipt_sha256),
            ('promotion.json', 65536, manifest_sha256),
        ]:
            actual, _ = snapshot(root / name, staged / name, maximum)
            if actual != expected:
                raise ValueError('downloaded publication does not match retained ' + name + ' pin')
        # The package's issuer-public.der is never a trust root for this operation.
        snapshot(trusted_public_key, staged / 'trusted-public.der', 4096)
        decision = json.loads((staged / 'promotion.json').read_bytes())
        expected = {'schema': 'mfenx/verified-promotion/v1', 'model_sha256': model_sha256,
                    'model_bytes': (staged / 'model.onnx').stat().st_size,
                    'receipt_sha256': receipt_sha256, 'contract_sha256': contract_sha256,
                    'replay_status': 'NOT_PERFORMED', 'deployment_authorized': False}
        if decision != expected:
            raise ValueError('publication record does not match independently retained decision')
        result = subprocess.run([
            'mfenx-gate', 'verify', '--trusted-public-key=' + str(staged / 'trusted-public.der'),
            '--model=' + str(staged / 'model.onnx'),
            '--expected-contract-sha256=' + contract_sha256,
            '--', str(staged / 'release-receipt.json'),
        ], capture_output=True, text=True, timeout=180, check=True)
        verified = json.loads(result.stdout)
        if (verified.get('status'), verified.get('artifactStatus'), verified.get('contractStatus')) != (
                'ATTESTATION_VERIFIED', 'MATCH', 'MATCH'):
            raise ValueError('downloaded artifact failed cryptographic verification')
        return expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--trusted-public-key', required=True, type=Path)
    for name in ['model-sha256', 'receipt-sha256', 'manifest-sha256', 'contract-sha256']:
        parser.add_argument('--' + name, required=True, type=digest_argument)
    args = vars(parser.parse_args())
    root = args.pop('directory')
    print(json.dumps(verify(root, **args), sort_keys=True))


if __name__ == '__main__':
    main()
