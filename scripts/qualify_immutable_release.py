"""Publish only the public qualification fixture and observe asset immutability."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlencode, urlsplit
import zipfile


def gh(*args):
    result = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=120, check=True)
    return result.stdout


def create_draft(repo, tag, commit, bundle, notes):
    """Retain API-returned object identities; listings are not read-after-write authority."""
    payload={'tag_name':tag,'target_commitish':commit,'name':'Immutable model publication qualification',
             'body':notes.read_text(),'draft':True,'prerelease':True}
    request=bundle.parent/'create-release.json'
    request.write_text(json.dumps(payload,allow_nan=False))
    release=json.loads(gh('api','--method','POST',f'repos/{repo}/releases','--input',str(request)))
    identity=release.get('id')
    if (type(identity) is not int or identity<=0 or release.get('draft') is not True
            or release.get('tag_name')!=tag or release.get('target_commitish')!=commit):
        raise ValueError('created release identity does not match the requested draft')
    endpoint=release.get('upload_url','').split('{',1)[0]
    parsed=urlsplit(endpoint)
    if (parsed.scheme!='https' or parsed.netloc!='uploads.github.com'
            or parsed.path!=f'/repos/{repo}/releases/{identity}/assets' or parsed.query or parsed.fragment):
        raise ValueError('unexpected release asset endpoint')
    asset=json.loads(gh('api','--method','POST',endpoint+'?'+urlencode({'name':bundle.name}),
        '-H','Content-Type: application/zip','--input',str(bundle)))
    if (type(asset.get('id')) is not int or asset['id']<=0 or asset.get('name')!=bundle.name
            or asset.get('size')!=bundle.stat().st_size
            or asset.get('digest')!='sha256:'+hashlib.sha256(bundle.read_bytes()).hexdigest()):
        raise ValueError('uploaded release asset identity differs from retained bytes')
    return release,asset


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory', type=Path, required=True)
    args = p.parse_args()
    repo = os.environ['GITHUB_REPOSITORY']
    if repo != 'JROChub/model-gate-action' or os.environ['GITHUB_REF'] != 'refs/heads/main':
        raise SystemExit('This test publisher is scoped to the qualification repository and main branch')
    # Administration API is intentionally unavailable to the scoped release token.
    # Enrollment is protected operator configuration; actual immutability and
    # mutation denial are independently observed below, never inferred from it.
    if os.environ.get('MFENX_IMMUTABILITY_ENROLLED') != 'true':
        raise SystemExit('Operator enrollment in immutable releases is required')
    names = ('model.onnx', 'release-receipt.json', 'promotion.json')
    with tempfile.TemporaryDirectory(prefix='mfenx-release-') as directory:
        root = Path(directory)
        bundle = root / 'model-publication-qualification.zip'
        with zipfile.ZipFile(bundle, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name in names:
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, (args.directory/name).read_bytes())
        expected = 'sha256:' + hashlib.sha256(bundle.read_bytes()).hexdigest()
        notes = root / 'notes.txt'
        notes.write_text('Immutable publication qualification using the public demonstration model.\n'
                         'Receipt verification does not authorize serving or establish general model safety.\n'
                         f'Archive identity: {expected}\n')
        tag = 'publication-qualification-' + os.environ['GITHUB_RUN_ID'] + '-' + os.environ['GITHUB_RUN_ATTEMPT']
        release,asset=create_draft(repo,tag,os.environ['GITHUB_SHA'],bundle,notes)
        path = f'repos/{repo}/releases/assets/{asset["id"]}'
        # Positive control proves that this identity can edit draft assets.
        gh('api', '--method', 'PATCH', path, '-f', 'name=draft-edit-control.zip')
        gh('api', '--method', 'PATCH', path, '-f', 'name=' + bundle.name)
        gh('api','--method','PATCH',f'repos/{repo}/releases/{release["id"]}',
           '-F','draft=false','-f','make_latest=false')
        published = json.loads(gh('api', f'repos/{repo}/releases/{release["id"]}'))
        assert (published['id']==release['id'] and published['tag_name']==tag
                and published['draft'] is False and published['immutable'] is True)
        asset = next(x for x in published['assets'] if x['id'] == asset['id'])
        assert asset['digest'] == expected
        denied = subprocess.run(['gh', 'api', '--method', 'PATCH', path, '-f', 'name=forbidden-replacement.zip'],
                                capture_output=True, text=True, timeout=30)
        assert denied.returncode != 0 and ('HTTP 403' in denied.stderr or 'HTTP 422' in denied.stderr), denied.stderr
        retained = json.loads(gh('api', path))
        assert retained['name'] == bundle.name and retained['digest'] == expected
        destination = root / 'downloaded'
        destination.mkdir()
        with (destination/bundle.name).open('wb') as output:
            subprocess.run(['gh','api',path,'-H','Accept: application/octet-stream'],
                           stdout=output,stderr=subprocess.PIPE,timeout=120,check=True)
        actual = (destination/bundle.name).read_bytes()
        assert 'sha256:' + hashlib.sha256(actual).hexdigest() == expected
        with zipfile.ZipFile(destination/bundle.name) as archive:
            assert tuple(archive.namelist()) == names
            for name in names:
                assert archive.read(name) == (args.directory/name).read_bytes()
        result = {'schema':'mfenx/immutable-publication-observation/v1', 'release_url':published['html_url'],
                  'release_id':published['id'], 'asset_id':asset['id'], 'archive_sha256':expected,
                  'draft_mutation_succeeded':True, 'published_mutation_rejected':True,
                  'exact_download_match':True, 'deployment_authorized':False}
        print(json.dumps(result, indent=2))
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as output:
            output.write('```json\n' + json.dumps(result, indent=2) + '\n```\n')


if __name__ == '__main__':
    main()
