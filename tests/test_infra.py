"""Validation tests for infra/cloudbuild.yaml, infra/cloudrun.yaml, renderer, and Terraform."""

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INFRA_DIR = ROOT / "infra"
TERRAFORM_DIR = INFRA_DIR / "terraform"


def _load_renderer():
    path = INFRA_DIR / "render_cloudrun.py"
    spec = importlib.util.spec_from_file_location("infra_render_cloudrun", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["infra_render_cloudrun"] = module
    spec.loader.exec_module(module)
    return module


def test_cloudbuild_config_lives_under_infra_and_is_valid():
    assert not (ROOT / "cloudbuild.yaml").exists()
    cloudbuild = yaml.safe_load((INFRA_DIR / "cloudbuild.yaml").read_text(encoding="utf-8"))
    assert cloudbuild["substitutions"]["_TDX_ENABLED"] == "false"
    assert cloudbuild["substitutions"]["_TDX_CLIENT_ID_SECRET"] == "tdx-client-id"
    assert cloudbuild["substitutions"]["_TDX_CLIENT_SECRET_SECRET"] == "tdx-client-secret"

    step_ids = [step["id"] for step in cloudbuild["steps"]]
    assert step_ids == [
        "validate-and-test",
        "Build",
        "Push",
        "PushRelease",
        "RenderCloudRun",
        "Deploy",
    ]

    render_step = next(s for s in cloudbuild["steps"] if s["id"] == "RenderCloudRun")
    assert "infra/render_cloudrun.py" in render_step["args"]
    assert "infra/cloudrun.yaml" in render_step["args"]
    assert "--tdx-client-secret-secret" in render_step["args"]

    deploy_step = next(s for s in cloudbuild["steps"] if s["id"] == "Deploy")
    assert deploy_step["args"][:3] == ["run", "services", "replace"]
    assert "/workspace/cloudrun.rendered.yaml" in deploy_step["args"]


def test_cloudrun_template_uses_root_probe_and_omits_port_env():
    template = yaml.safe_load((INFRA_DIR / "cloudrun.yaml").read_text(encoding="utf-8"))
    assert template["apiVersion"] == "serving.knative.dev/v1"
    assert template["kind"] == "Service"

    container = template["spec"]["template"]["spec"]["containers"][0]
    assert container["ports"] == [{"name": "http1", "containerPort": 5000}]
    for probe_name in ("startupProbe", "livenessProbe"):
        probe = container[probe_name]["httpGet"]
        assert probe["path"] == "/"
        assert probe["port"] == 5000
        assert "/ping" not in probe["path"]

    env_names = [entry["name"] for entry in container["env"]]
    assert "PORT" not in env_names
    assert {"TDX_ENABLED", "TDX_CACHE_TTL", "TDX_CLIENT_ID", "TDX_CLIENT_SECRET"} <= set(env_names)


def test_render_cloudrun_disabled_strips_secrets_and_omits_empty_sa():
    renderer = _load_renderer()
    template_text = (INFRA_DIR / "cloudrun.yaml").read_text(encoding="utf-8")
    rendered = renderer.render_manifest(
        template_text,
        service_name="nthu-data-api",
        image="asia-east1-docker.pkg.dev/proj/repo/img:sha",
        commit_sha="ABCDEF1234",
        build_id="Build.123",
        trigger_id="Trig_1",
        release_tag="v3.2.0",
        runtime_sa="",
        tdx_enabled="false",
    )

    assert rendered["metadata"]["name"] == "nthu-data-api"
    assert rendered["metadata"]["labels"]["release"] == "v3-2-0"
    assert rendered["metadata"]["labels"]["commit-sha"] == "abcdef1234"
    assert rendered["metadata"]["labels"]["gcb-build-id"] == "build-123"

    pod_spec = rendered["spec"]["template"]["spec"]
    assert "serviceAccountName" not in pod_spec

    env_map = {entry["name"]: entry for entry in pod_spec["containers"][0]["env"]}
    assert env_map["TDX_ENABLED"]["value"] == "false"
    assert "TDX_CLIENT_ID" not in env_map
    assert "TDX_CLIENT_SECRET" not in env_map


def test_render_cloudrun_enabled_keeps_secret_refs_and_runtime_sa():
    renderer = _load_renderer()
    template_text = (INFRA_DIR / "cloudrun.yaml").read_text(encoding="utf-8")
    rendered = renderer.render_manifest(
        template_text,
        service_name="nthu-data-api",
        image="asia-east1-docker.pkg.dev/proj/repo/img:sha",
        commit_sha="deadbeef",
        build_id="build-1",
        trigger_id="trig-1",
        release_tag="v3.2.0",
        runtime_sa="nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com",
        tdx_enabled="true",
        tdx_client_id_secret="custom-tdx-id",
        tdx_client_secret_secret="custom-tdx-secret",
    )

    pod_spec = rendered["spec"]["template"]["spec"]
    assert (
        pod_spec["serviceAccountName"]
        == "nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com"
    )
    env_map = {entry["name"]: entry for entry in pod_spec["containers"][0]["env"]}
    assert env_map["TDX_ENABLED"]["value"] == "true"
    assert env_map["TDX_CLIENT_ID"]["valueFrom"]["secretKeyRef"] == {
        "name": "custom-tdx-id",
        "key": "latest",
    }
    assert env_map["TDX_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"] == {
        "name": "custom-tdx-secret",
        "key": "latest",
    }


def test_render_cloudrun_cli_and_guardrails(tmp_path, monkeypatch):
    renderer = _load_renderer()
    template = tmp_path / "infra" / "cloudrun.yaml"
    template.parent.mkdir()
    template.write_text((INFRA_DIR / "cloudrun.yaml").read_text(encoding="utf-8"))
    output = tmp_path / "out.yaml"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "render_cloudrun.py",
            "--template",
            str(template),
            "--output",
            str(output),
            "--service-name",
            "nthu-data-api",
            "--image",
            "example.com/img:1",
            "--commit-sha",
            "abc123",
            "--build-id",
            "b1",
            "--trigger-id",
            "t1",
            "--runtime-sa",
            "runtime@example.iam.gserviceaccount.com",
            "--tdx-enabled",
            "true",
        ],
    )
    assert renderer.main() == 0
    parsed = yaml.safe_load(output.read_text(encoding="utf-8"))
    assert parsed["spec"]["template"]["spec"]["containers"][0]["image"] == "example.com/img:1"

    bad_template = (INFRA_DIR / "cloudrun.yaml").read_text(encoding="utf-8") + "\n# marker\n"
    assert renderer.sanitize_label("...") == "unknown"
    with pytest.raises(ValueError, match="Unreplaced placeholder"):
        renderer.render_manifest(
            bad_template.replace("error", "__LEFT_OVER__"),
            service_name="svc",
            image="img",
            commit_sha="abc",
            build_id="1",
            trigger_id="2",
        )
    with pytest.raises(ValueError, match="runtime service account"):
        renderer.render_manifest(
            template.read_text(encoding="utf-8"),
            service_name="svc",
            image="img",
            commit_sha="abc",
            build_id="1",
            trigger_id="2",
            runtime_sa="",
            tdx_enabled="true",
        )
    with pytest.raises(ValueError, match="outside the working directory"):
        renderer.safe_path(tmp_path.parent / "outside.yaml")
    with pytest.raises(ValueError, match="reserved PORT"):
        renderer.render_manifest(
            bad_template.replace("DEV_MODE", "PORT"),
            service_name="svc",
            image="img",
            commit_sha="abc",
            build_id="1",
            trigger_id="2",
        )


def test_terraform_files_structure_and_security():
    expected_files = {
        "versions.tf",
        "providers.tf",
        "variables.tf",
        "apis.tf",
        "artifact_registry.tf",
        "iam.tf",
        "secrets.tf",
        "cloud_run.tf",
        "cloudbuild.tf",
        "outputs.tf",
        "terraform.tfvars.example",
    }
    actual_files = {p.name for p in TERRAFORM_DIR.iterdir() if p.is_file()}
    assert expected_files <= actual_files

    combined = ""
    for tf_file in sorted(TERRAFORM_DIR.glob("*.tf")):
        text = tf_file.read_text(encoding="utf-8")
        assert text.count("{") == text.count("}"), tf_file.name
        assert "secret_data" not in text, tf_file.name
        assert "automatic = true" not in text, tf_file.name
        combined += f"\n{text}"

    assert "google_secret_manager_secret" in combined
    assert "roles/secretmanager.secretAccessor" in combined
    assert 'filename        = "infra/cloudbuild.yaml"' in combined
    cloud_run = (TERRAFORM_DIR / "cloud_run.tf").read_text(encoding="utf-8")
    assert "ignore_changes" in cloud_run
    assert "scaling," in cloud_run
    assert "google_project_iam_custom_role" in combined
    assert "roles/run.developer" not in combined
    assert "run.services.create" not in combined
