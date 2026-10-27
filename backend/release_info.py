"""Public source identity; never expose arbitrary environment configuration."""
import os
import re

VERSION = "0.14.2"


def release_identity():
    commit = os.environ.get("RENDER_GIT_COMMIT", "")
    return {"version": VERSION,
            "git_commit": commit if re.fullmatch(r"[a-f0-9]{40}", commit) else None}
