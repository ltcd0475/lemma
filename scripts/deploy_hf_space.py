"""Deploy Lemma directly to a Hugging Face Docker Space (CPU Basic Free: 2 vCPU, 16 GB RAM).

Uses ``huggingface_hub.HfApi`` so binary assets in ``demo_seed/`` (PNGs, embedded Qdrant)
upload cleanly without needing ``git-lfs`` on Windows, and injects the required Space YAML
frontmatter into the Space's ``README.md`` without modifying the local/GitHub README.

Usage:
    python scripts/deploy_hf_space.py --repo-id <hf_username>/lemma
    python scripts/deploy_hf_space.py --repo-id <hf_username>/lemma --token hf_xxx
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from typing import Optional

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent

SPACE_IGNORE_PATTERNS = [
    ".git",
    ".git/**",
    ".venv",
    ".venv/**",
    "venv",
    "venv/**",
    ".env",
    ".env.*",
    "**/__pycache__",
    "**/__pycache__/**",
    "**/*.pyc",
    "frontend/node_modules",
    "frontend/node_modules/**",
    "frontend/dist",
    "frontend/dist/**",
    "data",
    "data/**",
    "storage",
    "storage/**",
    "demo_seed/data/llm_settings.json",
    "runtime_traces",
    "runtime_traces/**",
    "promo",
    "promo/**",
    "tests",
    "tests/**",
    "ppcm_research",
    "ppcm_research/**",
    ".agents",
    ".agents/**",
    ".pytest_cache",
    ".pytest_cache/**",
    "README.md",
]


def build_space_readme(
    raw_readme: str,
    *,
    title: str = "Lemma",
    app_port: int = 7860,
) -> str:
    """Prepend Hugging Face Docker Space YAML frontmatter while keeping body intact."""
    stripped = raw_readme
    if stripped.startswith("---\n") or stripped.startswith("---\r\n"):
        end_match = re.search(r"\r?\n---\r?\n", stripped[3:])
        if end_match:
            stripped = stripped[3 + end_match.end():]
    frontmatter = (
        "---\n"
        f"title: {title}\n"
        "emoji: 🦊\n"
        "colorFrom: blue\n"
        "colorTo: indigo\n"
        "sdk: docker\n"
        f"app_port: {app_port}\n"
        "short_description: 1-on-1 Socratic AI Tutor with Symbolic Math Verification\n"
        "pinned: false\n"
        "---\n\n"
    )
    return frontmatter + stripped.lstrip("\r\n")


def direct_space_url(repo_id: str) -> str:
    """Compute the direct full-screen https://<owner>-<space>.hf.space URL."""
    parts = repo_id.strip().split("/", 1)
    if len(parts) != 2:
        return f"https://huggingface.co/spaces/{repo_id}"
    slug = re.sub(r"[^a-z0-9-]+", "-", f"{parts[0]}-{parts[1]}".lower()).strip("-")
    return f"https://{slug}.hf.space"


def deploy_to_hf_space(
    repo_id: str,
    *,
    token: Optional[str] = None,
    private: bool = False,
    title: str = "Lemma",
) -> None:
    seed_graph = ROOT / "demo_seed" / "data" / "graph_local.json"
    seed_secret = ROOT / "demo_seed" / "data" / "llm_settings.json"
    if not seed_graph.exists():
        raise FileNotFoundError(
            "demo_seed/data/graph_local.json not found. "
            "Run `python scripts/prepare_demo_seed.py --courses course_8cce9652` first."
        )
    if seed_secret.exists():
        raise RuntimeError(
            "Refusing to deploy: demo_seed/data/llm_settings.json exists and may contain API keys."
        )

    resolved_token = (token or os.getenv("HF_TOKEN") or "").strip() or None
    api = HfApi(token=resolved_token)

    print(f"[HF] Ensuring Docker Space exists: {repo_id} (private={private})...")
    api.create_repo(
        repo_id=repo_id,
        repo_type="space",
        space_sdk="docker",
        private=private,
        exist_ok=True,
    )

    print("[HF] Uploading Lemma workspace + demo_seed/ (excluding local secrets/data/tests)...")
    api.upload_folder(
        repo_id=repo_id,
        repo_type="space",
        folder_path=str(ROOT),
        ignore_patterns=SPACE_IGNORE_PATTERNS,
        commit_message="Deploy Lemma web demo",
    )

    raw_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    space_readme = build_space_readme(raw_readme, title=title, app_port=7860)
    print("[HF] Uploading Space README.md with Docker SDK frontmatter...")
    api.upload_file(
        path_or_fileobj=space_readme.encode("utf-8"),
        path_in_repo="README.md",
        repo_id=repo_id,
        repo_type="space",
        commit_message="Configure Hugging Face Docker Space README",
    )

    print("\nDeploy uploaded successfully!")
    print(f"  Space page : https://huggingface.co/spaces/{repo_id}")
    print(f"  Direct URL : {direct_space_url(repo_id)}")
    print("\nNext step on Hugging Face Space -> Settings -> Variables and secrets:")
    print("  1. New secret   : GOOGLE_API_KEY = <your_gemini_key_1,your_gemini_key_2>")
    print("  2. New variable : LLM_PROVIDER = gemini")
    print("  3. New variable : LLM_MODEL_NAME = gemini-3.5-flash")
    print("  4. New variable : DEMO_MODE = true")


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy Lemma to a Hugging Face Docker Space.")
    parser.add_argument("--repo-id", required=True, help="Target Space ID, e.g. minhquang0407/lemma")
    parser.add_argument("--token", default=None, help="Hugging Face Write token (or set HF_TOKEN env var)")
    parser.add_argument("--private", action="store_true", help="Create Space as private")
    parser.add_argument("--title", default="Lemma", help="Display title in Space metadata")
    args = parser.parse_args()
    deploy_to_hf_space(args.repo_id, token=args.token, private=args.private, title=args.title)


if __name__ == "__main__":
    main()
