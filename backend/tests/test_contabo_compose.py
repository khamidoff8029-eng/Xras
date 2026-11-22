"""Static checks only; these do not replace docker compose or TLS tests."""
from pathlib import Path
import re
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_compose_keeps_database_and_backend_unpublished():
    config = yaml.safe_load((ROOT / "compose.contabo.yml").read_text(encoding="utf-8"))
    services = config["services"]
    assert set(services) == {"web", "backend"}
    assert "ports" not in services["backend"]
    assert set(services["web"]["ports"]) == {"80:80", "443:443"}
    assert services["backend"]["environment"]["XRAS_LOCAL_MUSIC_DIR"] == "/var/lib/xras/music"
    assert services["backend"]["environment"]["XRAS_STORAGE_BACKEND"] == "local"
    assert all("music" not in str(volume).lower() for volume in services["web"]["volumes"])
    assert services["backend"]["restart"] == "unless-stopped"


def test_proxy_and_backend_are_separate_users():
    caddy = (ROOT / "deploy/Caddyfile").read_text(encoding="utf-8")
    backend = (ROOT / "Dockerfile.backend").read_text(encoding="utf-8")
    assert re.search(r"@api\s+path\s+/api\s+/api/\*", caddy)
    api_handle = re.search(r"handle\s+@api\s*\{([^{}]*)\}", caddy)
    assert api_handle is not None
    assert "reverse_proxy backend:8000" in api_handle.group(1)
    assert "try_files" not in api_handle.group(1)
    assert re.search(r"(?m)^\s*handle\s*\{", caddy[api_handle.end():])
    assert "try_files {path} /index.html" in caddy[api_handle.end():]
    assert "root * /srv" in caddy
    assert "USER 10001:10001" in backend
    assert '"172.31.42.2"' in backend


def test_container_base_images_are_digest_pinned():
    for filename, count in (("Dockerfile.backend", 1), ("Dockerfile.web", 2)):
        text = (ROOT / filename).read_text(encoding="utf-8")
        images = re.findall(r"(?m)^FROM\s+([^\s]+)", text)
        assert len(images) == count
        assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images)


def test_production_local_storage_needs_no_emergent_key(tmp_path):
    from production import validate_config
    config = validate_config({"XRAS_ENV": "production", "MONGO_URL": "mongodb://isolated.invalid",
                              "DB_NAME": "synthetic", "JWT_SECRET": "synthetic-local-tests-only-0123456789abcdef",
                              "CORS_ORIGINS": "https://test.example.invalid", "XRAS_STORAGE_BACKEND": "local",
                              "XRAS_LOCAL_MUSIC_DIR": str(tmp_path)})
    assert config["storage_mode"] == "local"
