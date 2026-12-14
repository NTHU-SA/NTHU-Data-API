"""Render infra/cloudrun.yaml for Cloud Build deployment or local inspection."""

import argparse
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

PLACEHOLDER_PATTERN = re.compile(r"__[A-Z0-9_]+__")
TDX_SECRET_ENV_NAMES = {"TDX_CLIENT_ID", "TDX_CLIENT_SECRET"}


def sanitize_label(value: str) -> str:
    """Normalize a string to a valid GCP label value (lowercase, max 63 chars)."""
    cleaned = re.sub(r"[^a-z0-9_-]", "-", value.strip().lower()).strip("-")[:63].rstrip("-")
    return cleaned or "unknown"


def is_truthy(value: str | bool) -> bool:
    """Interpret string or boolean feature-flag inputs."""
    if isinstance(value, bool):
        return value
    return value.strip().lower() in {"1", "true", "yes", "on"}


def safe_path(path: Path) -> Path:
    """Resolve a CLI path and reject locations outside the working directory."""
    base_dir = os.path.realpath(os.getcwd())
    resolved = os.path.realpath(path)
    if resolved != base_dir and not resolved.startswith(base_dir + os.sep):
        raise ValueError(f"Path is outside the working directory: {path}")
    return Path(resolved)


def _replace_placeholders(node: Any, mapping: dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {k: _replace_placeholders(v, mapping) for k, v in node.items()}
    if isinstance(node, list):
        return [_replace_placeholders(item, mapping) for item in node]
    if isinstance(node, str):
        result = node
        for placeholder, replacement in mapping.items():
            result = result.replace(placeholder, replacement)
        return result
    return node


def _find_unreplaced(node: Any) -> str | None:
    if isinstance(node, dict):
        for value in node.values():
            found = _find_unreplaced(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _find_unreplaced(item)
            if found:
                return found
    elif isinstance(node, str):
        match = PLACEHOLDER_PATTERN.search(node)
        if match:
            return match.group(0)
    return None


def render_manifest(
    template_text: str,
    *,
    service_name: str,
    image: str,
    commit_sha: str,
    build_id: str,
    trigger_id: str,
    release_tag: str = "",
    runtime_sa: str = "",
    tdx_enabled: str | bool = "false",
    tdx_client_id_secret: str = "tdx-client-id",
    tdx_client_secret_secret: str = "tdx-client-secret",
) -> dict[str, Any]:
    """Substitute Cloud Build parameters into the Cloud Run service YAML."""
    data = deepcopy(yaml.safe_load(template_text))
    if not isinstance(data, dict):
        raise ValueError("Cloud Run template must parse to a YAML mapping")

    enabled = is_truthy(tdx_enabled)
    if enabled and not runtime_sa.strip():
        raise ValueError("A runtime service account is required when TDX is enabled")
    release_source = release_tag.strip() or commit_sha.strip() or "manual"
    replacements = {
        "__SERVICE_NAME__": service_name.strip(),
        "__IMAGE__": image.strip(),
        "__COMMIT_SHA__": sanitize_label(commit_sha),
        "__BUILD_ID__": sanitize_label(build_id),
        "__TRIGGER_ID__": sanitize_label(trigger_id),
        "__RELEASE_LABEL__": sanitize_label(release_source),
        "__RUNTIME_SA__": runtime_sa.strip(),
        "__TDX_ENABLED__": "true" if enabled else "false",
        "__TDX_CLIENT_ID_SECRET__": tdx_client_id_secret.strip(),
        "__TDX_CLIENT_SECRET_SECRET__": tdx_client_secret_secret.strip(),
    }

    rendered = _replace_placeholders(data, replacements)
    template_spec = rendered["spec"]["template"]["spec"]
    if not runtime_sa.strip():
        template_spec.pop("serviceAccountName", None)

    container = template_spec["containers"][0]
    env_entries = container.get("env") or []
    if any(entry.get("name") == "PORT" for entry in env_entries):
        raise ValueError("Cloud Run env must not declare reserved PORT variable")
    if not enabled:
        env_entries = [
            entry for entry in env_entries if entry.get("name") not in TDX_SECRET_ENV_NAMES
        ]
    container["env"] = env_entries

    leftover = _find_unreplaced(rendered)
    if leftover:
        raise ValueError(f"Unreplaced placeholder remains in Cloud Run manifest: {leftover}")
    return rendered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=Path("infra/cloudrun.yaml"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--service-name", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--commit-sha", required=True)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--trigger-id", required=True)
    parser.add_argument("--release-tag", default="")
    parser.add_argument("--runtime-sa", default="")
    parser.add_argument("--tdx-enabled", default="false")
    parser.add_argument("--tdx-client-id-secret", default="tdx-client-id")
    parser.add_argument("--tdx-client-secret-secret", default="tdx-client-secret")
    args = parser.parse_args()

    template_path = safe_path(args.template)
    output_path = safe_path(args.output)
    rendered = render_manifest(
        template_path.read_text(encoding="utf-8"),
        service_name=args.service_name,
        image=args.image,
        commit_sha=args.commit_sha,
        build_id=args.build_id,
        trigger_id=args.trigger_id,
        release_tag=args.release_tag,
        runtime_sa=args.runtime_sa,
        tdx_enabled=args.tdx_enabled,
        tdx_client_id_secret=args.tdx_client_id_secret,
        tdx_client_secret_secret=args.tdx_client_secret_secret,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        yaml.safe_dump(rendered, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
