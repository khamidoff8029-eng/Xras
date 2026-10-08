"""Credential-free TLS probe; no config/settings reads and no HTTP requests."""
import argparse
import json
import platform
import socket
import ssl
import sys
from urllib.parse import urlsplit

from compatibility import secure_tls_context, tls_error_message
from errors import PlayerError


def probe(address, tls12=False):
    parts = urlsplit(address)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise PlayerError("Yalnızca kimlik bilgisi veya query içermeyen public HTTPS adresi kullanın.")
    context = secure_tls_context()
    if tls12:
        context.maximum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection((parts.hostname, parts.port or 443), timeout=15) as raw:
        with context.wrap_socket(raw, server_hostname=parts.hostname) as connection:
            cert = connection.getpeercert()
            return {"os": platform.platform(), "python": sys.version.split()[0],
                    "openssl": ssl.OPENSSL_VERSION, "tls": connection.version(),
                    "cipher": connection.cipher()[0], "certificate_verified": True,
                    "certificate_expires": cert.get("notAfter"),
                    "trusted_ca_count": context.cert_store_stats()["x509_ca"]}


def main():
    parser = argparse.ArgumentParser(description="Public HTTPS TLS probe (no device credentials).")
    parser.add_argument("address")
    parser.add_argument("--tls12", action="store_true", help="Test TLS 1.2 specifically.")
    args = parser.parse_args()
    try:
        print(json.dumps(probe(args.address, args.tls12), ensure_ascii=True))
        return 0
    except (OSError, ValueError, PlayerError) as exc:
        message = str(exc) if isinstance(exc, PlayerError) else tls_error_message(exc)
        print(message or "HTTPS testi başarısız: ağ, DNS, proxy veya adresi kontrol edin.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
