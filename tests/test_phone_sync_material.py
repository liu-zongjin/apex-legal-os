"""Device pairing credentials. No sockets, installed browser or real user profiles."""

import base64
import hashlib
import os
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import phone_sync_material as material


def _handshake(cert: Path, key: Path, address: str) -> bytes:
    """Exercise certificate pinning, key possession and SAN checks in memory."""
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.load_verify_locations(cafile=cert)
    if client.get_ca_certs():
        raise AssertionError('The pairing leaf must not be a CA')
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    phone = client.wrap_bio(incoming, outgoing, server_hostname=address)
    desktop = server.wrap_bio(outgoing, incoming, server_side=True)
    for _ in range(8):
        for endpoint in (phone, desktop):
            try:
                endpoint.do_handshake()
            except ssl.SSLWantReadError:
                continue
            if endpoint is phone:
                return phone.getpeercert(binary_form=True)
    raise AssertionError('TLS handshake stalled')


class PhoneSyncMaterialTests(unittest.TestCase):
    def setUp(self):
        base = TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.directory = Path(base.name) / '测试 连接'

    def test_browser_fingerprint_address_permissions_and_reuse(self):
        ip = '192.168.1.123'
        cert, key, fingerprint = material.ensure_tls(self.directory, ip)
        der = _handshake(cert, key, ip)
        self.assertEqual(fingerprint, hashlib.sha256(der).digest().hex(':').upper())
        with self.assertRaises(ssl.SSLCertVerificationError):
            _handshake(cert, key, '192.168.1.12')
        self.assertEqual((cert, key, fingerprint), material.ensure_tls(self.directory, ip))
        if os.name != 'nt':
            self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        cert, key, replacement = material.ensure_tls(self.directory, '192.168.1.12')
        self.assertNotEqual(fingerprint, replacement)
        _handshake(cert, key, '192.168.1.12')

    def test_unreadable_key_is_replaced_and_renewal_window_is_checked(self):
        ip = '127.0.0.1'
        cert, key, fingerprint = material.ensure_tls(self.directory, ip)
        key.write_bytes(b'incomplete')
        cert, key, replacement = material.ensure_tls(self.directory, ip)
        self.assertNotEqual(fingerprint, replacement)
        _handshake(cert, key, ip)
        with patch.object(material, '_RENEW_BEFORE', 365 * 86400):
            self.assertFalse(material._valid(self.directory, ip, material._openssl()))

    def test_generation_failure_preserves_existing_identity(self):
        previous = material.ensure_tls(self.directory, '10.0.0.2')
        with patch.object(material, '_issue', side_effect=subprocess.TimeoutExpired('openssl', 20)):
            with self.assertRaises(RuntimeError):
                material.ensure_tls(self.directory, '10.0.0.3')
        self.assertEqual(previous, material.ensure_tls(self.directory, '10.0.0.2'))

    def test_invalid_ip_is_rejected_before_issuing(self):
        with self.assertRaises(ValueError):
            material.ensure_tls(self.directory, '192.168.0.1\nDNS=example.invalid')
        self.assertFalse(self.directory.exists())

    def test_qr_preserves_the_full_local_url_including_its_fragment(self):
        import cv2
        import numpy as np

        url = 'https://192.168.123.213:18865/pair#code=abcdef0123456789-ABC_ABC0123456789f'
        header, payload = material.qr_data_uri(url).split(',', 1)
        self.assertEqual(header, 'data:image/png;base64')
        image = cv2.imdecode(np.frombuffer(base64.b64decode(payload), np.uint8), cv2.IMREAD_GRAYSCALE)
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(image)[0], url)
