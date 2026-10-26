"""Python 3.8 baseline and TLS policy shared by legacy and modern Windows."""
import ssl
import sys
from urllib.error import URLError

from errors import PlayerError


LEGACY_REFERENCE_PYTHON = "3.8.10"  # Compatibility reference, NOT a maintained security runtime.


def validate_runtime(python_version=None, windows_version=None, service_pack_major=None):
    python_version = python_version or sys.version_info
    if python_version[:2] < (3, 8):
        raise PlayerError("XRAS Player Python 3.8 veya daha yeni bir sürüm gerektirir.")
    if windows_version is None and hasattr(sys, "getwindowsversion"):
        version = sys.getwindowsversion()
        windows_version = (version.major, version.minor)
        service_pack_major = version.service_pack_major
    if windows_version is not None:
        if windows_version < (6, 1):
            raise PlayerError("XRAS Player minimum Windows 7 gerektirir.")
        if windows_version == (6, 1) and service_pack_major is not None and service_pack_major < 1:
            raise PlayerError("XRAS Player Windows 7 Service Pack 1 gerektirir.")
        if windows_version in ((6, 1), (6, 2), (6, 3)) and python_version[:2] != (3, 8):
            raise PlayerError("Windows 7/8/8.1 için Python 3.8 uyumluluk ortamını kullanın.")


def secure_tls_context():
    # Manual construction avoids create_default_context's SSLKEYLOGFILE behavior.
    # Never export TLS session secrets, even if an inherited environment requests it.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        context.verify_flags |= ssl.VERIFY_X509_STRICT
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    context.set_alpn_protocols(["http/1.1"])
    return context


def tls_error_message(exc):
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "HTTPS sertifikası doğrulanamadı. Sistem saatini ve güvenilir kök sertifikaları kontrol edin."
    if isinstance(reason, ssl.SSLError):
        return "HTTPS TLS bağlantısı kurulamadı. Python/OpenSSL sürümünü ve sunucunun TLS desteğini kontrol edin."
    return None
