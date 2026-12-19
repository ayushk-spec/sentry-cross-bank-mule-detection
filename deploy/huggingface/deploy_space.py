"""Deploy the SENTRY backend to a Hugging Face Space (Docker SDK).

Prerequisites (once):
    pip install huggingface_hub
    hf auth login            # paste a token with "write" permission when asked

Usage, from the repository root:
    python deploy/huggingface/deploy_space.py <hf-username>/sentry-api \
        --frontend-origin https://<your-project>.vercel.app

What it does:
- creates the public Space if it does not exist yet;
- uploads backend/Dockerfile, backend/requirements.txt and backend/app (no tests, data or .env);
- uploads deploy/huggingface/README.md as the Space card;
- sets the Space variables FIN06_DEMO_MODE and FIN06_CORS_ORIGINS (and FIN06_CORS_ORIGIN_REGEX if given);
- on the first deployment, or with --rotate-secret, stores a new random FIN06_PSEUDONYM_SECRET as a
  Space secret. The secret is generated here, sent only to Hugging Face and never printed or saved.
"""

import argparse
import json
import secrets
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SPACE_CARD = Path(__file__).resolve().parent / "README.md"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("space", help="Space ID, for example my-name/sentry-api")
    parser.add_argument("--frontend-origin", action="append", default=[],
                        help="Allowed browser origin, for example https://sentry.vercel.app (repeatable)")
    parser.add_argument("--origin-regex", help="Extra allowed origins as a regular expression (Vercel previews)")
    parser.add_argument("--rotate-secret", action="store_true", help="Store a new pseudonym secret")
    args = parser.parse_args()

    api = HfApi()
    is_new = not api.repo_exists(args.space, repo_type="space")
    api.create_repo(args.space, repo_type="space", space_sdk="docker", private=False, exist_ok=True)

    api.upload_folder(
        folder_path=BACKEND,
        repo_id=args.space,
        repo_type="space",
        allow_patterns=["Dockerfile", ".dockerignore", "requirements.txt", "app/**"],
        ignore_patterns=["**/__pycache__/**", "**/*.pyc"],
        delete_patterns=["app/**"],
        commit_message="Deploy SENTRY backend",
    )
    api.upload_file(path_or_fileobj=SPACE_CARD, path_in_repo="README.md", repo_id=args.space,
                    repo_type="space", commit_message="Update Space card")

    api.add_space_variable(args.space, "FIN06_DEMO_MODE", "true")
    if args.frontend_origin:
        origins = [origin.rstrip("/") for origin in args.frontend_origin]
        api.add_space_variable(args.space, "FIN06_CORS_ORIGINS", json.dumps(origins))
    if args.origin_regex:
        api.add_space_variable(args.space, "FIN06_CORS_ORIGIN_REGEX", args.origin_regex)
    if is_new or args.rotate_secret:
        api.add_space_secret(args.space, "FIN06_PSEUDONYM_SECRET", secrets.token_urlsafe(48))
        print("Stored a new FIN06_PSEUDONYM_SECRET as a Space secret.")

    owner, name = args.space.split("/", 1)
    print(f"Space:   https://huggingface.co/spaces/{args.space}")
    print(f"API URL: https://{owner.lower()}-{name.lower().replace('_', '-').replace('.', '-')}.hf.space")


if __name__ == "__main__":
    main()
