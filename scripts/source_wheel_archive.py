"""Write a deterministic, uncompressed wheel from verified pure Python inputs."""
import base64
import hashlib
import zipfile


def write_wheel(target, info, members):
    # Fixed dates, order and Unix attributes keep the locked hash independent
    # of the OS, archive tool, compression library and installation date.
    with zipfile.ZipFile(target, 'x') as output:
        def write(name, data):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            output.writestr(entry, data)

        rows = []
        for name, data in members:
            checksum = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')
            rows.append(f'{name},sha256={checksum},{len(data)}\n')
            write(name, data)
        rows.append(info+'RECORD,,\n')
        write(info+'RECORD', ''.join(rows).encode('utf-8'))
