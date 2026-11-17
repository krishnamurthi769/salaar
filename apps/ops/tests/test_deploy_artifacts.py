"""Validate the deployment artifacts.

Nothing here needs a container runtime: it checks the things that actually break a
deploy — a YAML file that does not parse, an alert with no runbook, a COPY of a path
that does not exist, a shell script with a syntax error.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
DEPLOY = REPO / "deploy"


def _yaml_files():
    return sorted(p for p in DEPLOY.rglob("*.yml")) + sorted(p for p in DEPLOY.rglob("*.yaml"))


def test_every_deploy_yaml_parses():
    files = _yaml_files()
    assert files, "no deployment YAML found"
    for path in files:
        with path.open() as handle:
            assert yaml.safe_load(handle) is not None, path


def test_the_workflows_parse_and_gate_on_the_right_things():
    workflows = sorted((REPO / ".github" / "workflows").glob("*.yml"))
    assert {p.name for p in workflows} >= {"ci.yml", "deploy.yml"}
    for path in workflows:
        data = yaml.safe_load(path.read_text())
        assert "jobs" in data and data["jobs"], path

    deploy = yaml.safe_load((REPO / ".github" / "workflows" / "deploy.yml").read_text())
    steps = [step for job in deploy["jobs"].values() for step in job.get("steps", [])]
    runs = " ".join(str(step.get("run", "")) for step in steps)
    assert "preflight" in runs, "a release must pass the preflight"
    assert "smoke.sh" in runs, "a release must be smoke tested"
    # The release job must be gated on a protected environment, not run on every push.
    assert deploy["jobs"]["release"]["environment"]
    assert "tags" in deploy[True] or "push" in deploy[True]


def test_the_compose_files_declare_the_expected_services():
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        data = yaml.safe_load((DEPLOY / name).read_text())
        services = set(data["services"])
        assert {"db", "redis", "api", "web"} <= services, name
        assert "pgvector" in data["services"]["db"]["image"], name
        # The API must not start serving without passing its own gate.
        assert "preflight" in str(data["services"]["api"].get("command", "")), name


def test_the_local_compose_is_not_production_and_vice_versa():
    local = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())
    prod = yaml.safe_load((DEPLOY / "docker-compose.prod.yml").read_text())
    assert local["services"]["api"]["environment"]["LLM_DEFAULT_PROVIDER"] == "fake"
    assert "env_file" in prod["services"]["api"], "production must take config from a file"
    assert prod["services"]["db"].get("restart") == "unless-stopped"


def test_alert_rules_have_a_severity_and_a_runbook():
    data = yaml.safe_load((DEPLOY / "prometheus/rules.yml").read_text())
    groups = data["groups"]
    assert groups
    alerts = 0
    for group in groups:
        for rule in group["rules"]:
            if "alert" not in rule:
                continue
            alerts += 1
            assert rule.get("for"), rule["alert"]
            assert rule["labels"]["severity"] in {"warning", "critical"}, rule["alert"]
            assert "runbook" in rule["annotations"], rule["alert"]
    assert alerts >= 5


def test_every_alert_runbook_anchor_exists_in_the_runbook():
    runbook = (REPO / "docs" / "RUNBOOK.md").read_text()
    data = yaml.safe_load((DEPLOY / "prometheus/rules.yml").read_text())
    for group in data["groups"]:
        for rule in group["rules"]:
            if "alert" not in rule:
                continue
            anchor = rule["annotations"]["runbook"].split("#")[-1]
            heading = anchor.replace("-", " ")
            assert heading.lower() in runbook.lower(), f"missing runbook section: {anchor}"


def test_the_grafana_dashboard_is_valid_and_has_panels():
    dashboard = json.loads((DEPLOY / "grafana/dashboard.json").read_text())
    assert dashboard["title"]
    assert len(dashboard["panels"]) >= 6
    for panel in dashboard["panels"]:
        assert panel["type"] and panel["title"] and panel["targets"]


def test_shell_scripts_are_syntactically_valid():
    if not shutil.which("bash"):
        pytest.skip("bash is not installed on this host")
    scripts = sorted((DEPLOY / "scripts").glob("*.sh"))
    assert scripts
    for script in scripts:
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_the_restore_script_refuses_without_confirmation():
    script = (DEPLOY / "scripts" / "restore.sh").read_text()
    assert "CONFIRM" in script
    assert "exit 2" in script, "restore must refuse, not warn"


def test_the_dockerfile_is_hardened_and_its_copy_sources_exist():
    text = (DEPLOY / "Dockerfile").read_text()
    assert text.startswith("# syntax=docker/dockerfile:1")
    assert "USER salaar" in text, "the runtime must not be root"
    assert "HEALTHCHECK" in text
    assert "CMD [" in text
    assert "AS builder" in text and "AS runtime" in text
    # No floating base image.
    for line in text.splitlines():
        if line.startswith("FROM "):
            assert ":latest" not in line and ":" in line.split()[1], line

    # Every COPY from the build context must point at something that exists.
    for line in text.splitlines():
        match = re.match(r"^COPY\s+(?:--from=\S+\s+)?(\S+)\s+(\S+)$", line.strip())
        if not match:
            continue
        if "--from=" in line:
            continue  # comes from the builder stage, not the context
        source = match.group(1)
        assert (REPO / source).exists(), f"Dockerfile copies a missing path: {source}"


def test_the_kubernetes_manifests_are_well_formed():
    manifests = sorted((DEPLOY / "k8s").glob("*.yaml"))
    assert manifests
    for path in manifests:
        data = yaml.safe_load(path.read_text())
        assert data["apiVersion"] and data["kind"], path
        assert data["metadata"]["name"], path
    deployment = yaml.safe_load((DEPLOY / "k8s/deployment.yaml").read_text())
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert "readinessProbe" in container and "livenessProbe" in container
    assert deployment["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 0


def test_the_secret_template_holds_no_real_secrets():
    text = (DEPLOY / "k8s/secret.example.yaml").read_text()
    assert "REPLACE_ME" in text
    assert not re.search(r"[A-Za-z0-9]{32,}", text.replace("REPLACE_ME", "")), \
        "the secret template must not contain anything that looks like a real key"


def test_production_runs_the_celery_worker_and_beat_as_services():
    """DEPLOY-01: `worker` and `beat` once sat under the top-level `volumes:` key, so document processing and
    scheduled jobs never ran. They are services, and `volumes:` holds only named volumes."""
    prod = yaml.safe_load((DEPLOY / "docker-compose.prod.yml").read_text())
    services = prod["services"]
    assert {"worker", "beat"} <= set(services)
    assert "worker" in str(services["worker"]["command"])
    assert "beat" in str(services["beat"]["command"])
    for name in ("worker", "beat"):
        assert services[name]["environment"]["DJANGO_SETTINGS_MODULE"] == "config.settings.prod", name
        assert "env_file" in services[name], name
    for name, volume in (prod.get("volumes") or {}).items():
        assert volume is None or not {"build", "image", "command"} & set(volume), f"volumes: holds a service: {name}"


PROD_NGINX = DEPLOY / "nginx" / "frontend.prod.conf.template"


def _server_blocks(text: str) -> list[str]:
    """Top-level `server { ... }` blocks, by brace depth."""
    blocks, depth, start = [], 0, None
    for index, char in enumerate(text):
        if char == "{":
            if depth == 0:
                start = text.rfind("server", 0, index)
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and start is not None:
                blocks.append(text[start:index + 1])
                start = None
    return blocks


def test_production_nginx_serves_https_and_redirects_http():
    """DEPLOY-02: production forces HTTPS, so nginx must serve it. Port 80 only redirects, except certbot's
    renewal challenge, which must keep working while nginx holds the port."""
    text = PROD_NGINX.read_text()
    assert text.count("{") == text.count("}")
    blocks = _server_blocks(re.sub(r"(?m)#.*$", "", text))
    plain = [b for b in blocks if re.search(r"listen 80;", b)]
    tls = [b for b in blocks if re.search(r"listen 443 ssl;", b)]
    assert len(plain) == 1 and len(tls) == 1

    assert "/.well-known/acme-challenge/" in plain[0] and "root /var/www/certbot;" in plain[0]
    assert "return 301 https://$host$request_uri;" in plain[0]
    assert "proxy_pass" not in plain[0], "nothing is served over plain HTTP"

    assert "ssl_certificate /etc/letsencrypt/live/${SALAAR_DOMAIN}/fullchain.pem;" in tls[0]
    assert "ssl_certificate_key /etc/letsencrypt/live/${SALAAR_DOMAIN}/privkey.pem;" in tls[0]
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in tls[0]
    assert "proxy_pass http://api:8000;" in tls[0]
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in tls[0]
    assert "proxy_buffering off;" in tls[0], "answers must still stream"
    assert "Strict-Transport-Security" in tls[0]


def test_only_the_domain_is_substituted_into_the_nginx_template():
    """nginx's image substitutes environment variables into templates; nginx's own `$host` etc. must survive."""
    names = set(re.findall(r"\$\{(\w+)\}", PROD_NGINX.read_text()))
    assert names == {"SALAAR_DOMAIN"}


def test_production_compose_mounts_the_tls_template_and_certificates():
    web = yaml.safe_load((DEPLOY / "docker-compose.prod.yml").read_text())["services"]["web"]
    volumes = web["volumes"]
    assert "./nginx/frontend.prod.conf.template:/etc/nginx/templates/default.conf.template:ro" in volumes
    assert "/etc/letsencrypt:/etc/letsencrypt:ro" in volumes
    assert "/var/www/certbot:/var/www/certbot:ro" in volumes
    assert not any(v.endswith("/etc/nginx/conf.d/default.conf:ro") for v in volumes), \
        "a mounted default.conf would hide the rendered template"
    assert "SALAAR_DOMAIN" in str(web["environment"]["SALAAR_DOMAIN"])
    assert {"80:80", "443:443"} <= set(web["ports"])


def test_the_local_stack_keeps_plain_http():
    local = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())["services"]["web"]
    assert "./nginx/frontend.conf:/etc/nginx/conf.d/default.conf:ro" in local["volumes"]
    assert "listen 443" not in (DEPLOY / "nginx" / "frontend.conf").read_text()
