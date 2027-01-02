"""Synthetic wire records for client tests. No release tools or network required."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def fixture_record(key, revision, sequence, inputs, issued, *, delegated=False, openssl='openssl'):
    """Build an independent sample, including intentionally invalid test values."""
    def wrap(fields, signer):
        payload = json.dumps(fields, sort_keys=True).encode('ascii')
        signature = subprocess.check_output([openssl, 'dgst', '-sha256', '-sign', signer],
                                            input=payload, timeout=10)
        return {'payload': base64.b64encode(payload).decode('ascii'),
                'signature': base64.b64encode(signature).decode('ascii')}

    fields = dict(schema=1, repository='https://github.com/liu-zongjin/apex-legal-os.git',
                  ref='refs/heads/stella-stable', revision=revision, sequence=sequence,
                  inputs=inputs, issued=issued, expires=issued + 7 * 86400)
    if not delegated:
        return json.dumps(wrap(fields, key)).encode('ascii')
    with tempfile.TemporaryDirectory() as folder:
        ephemeral = Path(folder) / 'fixture.key'
        subprocess.run([openssl, 'genrsa', '-out', ephemeral, '2048'], check=True,
                       stderr=subprocess.PIPE, timeout=30)
        public = subprocess.check_output([openssl, 'rsa', '-in', ephemeral, '-pubout'],
                                         stderr=subprocess.PIPE, timeout=10).decode('ascii')
        fields.update(schema=2, role='stella-stable-approval', renewal_key=public)
        approval = wrap(fields, key)
        digest = hashlib.sha256(base64.b64decode(approval['payload'])).hexdigest()
        stamp = wrap(dict(approval_sha256=digest, issued=issued, expires=issued + 86400,
                          sequence=sequence), ephemeral)
        return json.dumps(dict(approval=approval, timestamp=stamp)).encode('ascii')
