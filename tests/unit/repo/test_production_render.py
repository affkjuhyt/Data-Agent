"""GEN-05 and GEN-06: the production manifests bake in no pilot address, no localhost and no dev
server; what differs per install comes from the inventory and a missing value stops the deploy."""

from __future__ import annotations

import json
import pathlib
import re
import shlex
import subprocess

import pytest
import yaml

pytestmark = [pytest.mark.unit]

REPO = pathlib.Path(__file__).parents[3]
PRODUCTION = REPO / "deploy" / "k8s" / "production"
DEFAULTS = REPO / "deploy" / "rollout" / "roles" / "k8s_common" / "defaults" / "main.yml"
# A whole placeholder, not a double underscore inside a name (QDRANT__SERVICE__HTTP_PORT).
PLACEHOLDER = re.compile(r"(?<![A-Za-z0-9_])__([A-Z][A-Z0-9_]*)__(?![A-Za-z0-9_])")


def _manifests() -> dict[pathlib.Path, str]:
    return {p: p.read_text() for p in sorted(PRODUCTION.rglob("*.yaml"))}


def test_no_pilot_address_or_localhost_is_baked_into_production() -> None:
    for path, text in _manifests().items():
        assert "10.10.55.101" not in text, path
        assert not re.search(r"localhost:30\d{3}", text), path


def test_every_placeholder_is_an_inventory_value_and_rendering_leaves_none() -> None:
    values = yaml.safe_load(DEFAULTS.read_text())["manifest_values"]
    used = {name for text in _manifests().values() for name in PLACEHOLDER.findall(text)}
    assert used == set(values), "a placeholder without a value, or a value nothing uses"
    sample = dict.fromkeys(values, "rendered")
    for path, text in _manifests().items():
        rendered = PLACEHOLDER.sub(lambda m: sample[m.group(1)], text)
        assert not PLACEHOLDER.search(rendered), path


def test_a_production_deploy_stops_on_a_missing_address() -> None:
    defaults = yaml.safe_load(DEFAULTS.read_text())
    named = re.findall(r"\{\{ (\w+)", " ".join(defaults["manifest_values"].values()))
    derived = {"app_hosts", "frontend_origins"}  # templates over app_domain, empty while it is
    assert all(
        defaults[name] in ("", []) for name in set(named) - derived
    ), "an address has a default"
    assert defaults["app_domain"] == "", "a domain has a default"
    preflight = yaml.safe_load(
        (REPO / "deploy/rollout/roles/k8s_preflight/tasks/main.yml").read_text()
    )
    check = next(t for t in preflight if t["name"] == "Check the addresses of a production install")
    assert check["when"] == "k8s_env == 'production'"
    assert check["loop"] == "{{ manifest_values | dict2items }}"


def test_retrieval_reaches_its_models_in_production() -> None:
    for name in ("api", "worker-agent", "worker-document"):
        assert (
            "DOCUMENT_EMBED_URL: __DOCUMENT_EMBED_URL__"
            in (PRODUCTION / "service" / f"{name}.yaml").read_text()
        )
    assert (
        "DOCUMENT_RERANK_URL: __DOCUMENT_RERANK_URL__"
        in (PRODUCTION / "service" / "worker-agent.yaml").read_text()
    )
    assert (
        "DOCUMENT_RERANK_URL: __DOCUMENT_RERANK_URL__"
        in (PRODUCTION / "service" / "api.yaml").read_text()
    )
    policies = [
        d for d in yaml.safe_load_all((PRODUCTION / "networkpolicy-service.yaml").read_text()) if d
    ]
    (models,) = (p for p in policies if p["metadata"]["name"] == "allow-egress-document-models")
    assert set(models["spec"]["podSelector"]["matchExpressions"][0]["values"]) == {
        "api",
        "worker-agent",
        "worker-document",
    }


def test_production_serves_the_built_frontend_with_its_settings_at_runtime() -> None:
    docs = [
        d for d in yaml.safe_load_all((PRODUCTION / "service" / "frontend.yaml").read_text()) if d
    ]
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    (container,) = deployment["spec"]["template"]["spec"]["containers"]
    command = " ".join(container["command"])
    assert "npm run preview" in command and "write-runtime-config.mjs" in command
    assert "npm run dev" not in command
    mounts = {m["mountPath"] for m in container["volumeMounts"]}
    assert {"/app/dist/runtime", "/app/node_modules/.vite-temp"} <= mounts
    overrides = yaml.safe_load(DEFAULTS.read_text())["image_dockerfile_overrides"]
    assert overrides["frontend"] == "{{ 'Dockerfile.dev' if k8s_env == 'dev' else 'Dockerfile' }}"
    dockerfile = (REPO / "frontend" / "Dockerfile").read_text()
    assert "npm run build" in dockerfile and "write-runtime-config.mjs" in dockerfile
    assert (
        '<script src="/runtime/config.js"></script>' in (REPO / "frontend/index.html").read_text()
    )


def test_the_eval_job_names_no_demo_data_space() -> None:
    assert "EVAL_DATA_SPACE_ID: ''" in (PRODUCTION / "job" / "eval.yaml").read_text()


def _overlay_patch_value(target: str, path: str) -> str:
    overlay = yaml.safe_load(
        (REPO / "deploy/k8s/overlays/production/kustomization.yaml").read_text()
    )
    for patch in overlay["patches"]:
        if patch["target"].get("name") == target:
            for op in yaml.safe_load(patch["patch"]):
                if op["path"] == path:
                    return op["value"]
    raise AssertionError(f"no patch of {path} on {target}")


def test_the_overlay_allows_every_app_host_as_a_frontend_origin() -> None:
    hosts = json.loads(_overlay_patch_value("frontend-env", "/data/VITE_APP_HOSTS"))
    origins = _overlay_patch_value("setup-env", "/data/FRONTEND_ORIGINS").split(",")
    assert sorted(origins) == sorted(f"https://{host}" for host in hosts.values())


def _keycloak_service(text: str) -> dict:
    return next(
        d
        for d in yaml.safe_load_all(text)
        if d and d["kind"] == "Service" and d["metadata"]["name"] == "keycloak"
    )


def test_behind_the_ingress_keycloak_is_reached_only_through_it() -> None:
    manifest = PRODUCTION / "service" / "keycloak.yaml"
    assert _keycloak_service(manifest.read_text())["spec"]["ports"][0]["nodePort"] == 30110
    defaults = yaml.safe_load(DEFAULTS.read_text())
    assert defaults["keycloak_behind_ingress"] == (
        "{{ k8s_env == 'production' and app_domain | length > 0 }}"
    )
    rewritten = subprocess.run(
        [*shlex.split(defaults["keycloak_clusterip_sed"]), str(manifest)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    service = _keycloak_service(rewritten)
    assert service["spec"]["type"] == "ClusterIP"
    assert not any("nodePort" in port for port in service["spec"]["ports"])
    play = (REPO / "deploy" / "rollout" / "deploy.yml").read_text()
    assert "{% if keycloak_behind_ingress | bool %}" in play
    assert "{{ keycloak_clusterip_sed }}" in play
    overlay = yaml.safe_load(
        (REPO / "deploy/k8s/overlays/production/kustomization.yaml").read_text()
    )
    (patch,) = (
        p for p in overlay["patches"] if p["target"] == {"kind": "Service", "name": "keycloak"}
    )
    assert yaml.safe_load(patch["patch"]) == [
        {"op": "replace", "path": "/spec/type", "value": "ClusterIP"},
        {"op": "remove", "path": "/spec/ports/0/nodePort"},
    ]
