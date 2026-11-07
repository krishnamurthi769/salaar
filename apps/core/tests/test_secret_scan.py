"""The secret scanner. Runs against a throwaway Git repository with synthetic values."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "deploy" / "scripts" / "scan_secrets.py"

# Built in pieces so this file holds no complete credential-shaped value.
FAKE_API_KEY = "sk" + "_" + "syntheticvalue1234567890abcd"
FAKE_SIGNING_KEY = "syntheticKey" + "9x7Q2mP4vL8tZ3bNc6Wd1Yf5Jh0Gs"


def scanner_module():
    spec = importlib.util.spec_from_file_location("scan_secrets", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_secrets"] = module
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c",
                    "core.autocrlf=false", *args],
                   cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "README.md").write_text("clean\n", encoding="utf-8")
    git(tmp_path, "add", "README.md")
    git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


def run(repo: Path, *args: str):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=repo,
                          capture_output=True, text=True, timeout=60)


def stage(repo: Path, name: str, text: str):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repo, "add", "-f", name)


class TestItCatches:
    @pytest.mark.parametrize("name", [".env", "config/.env", ".env.local", ".env.prod"])
    def test_environment_files(self, repo, name):
        stage(repo, name, "HARMLESS=1\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "environment file" in result.stdout

    def test_a_real_looking_signing_key(self, repo):
        stage(repo, "settings.txt", f"DJANGO_SECRET_KEY={FAKE_SIGNING_KEY}\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "signing key value" in result.stdout

    def test_other_supported_patterns(self, repo):
        stage(repo, "notes.txt", f"key: {FAKE_API_KEY}\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "API key" in result.stdout

    def test_added_lines_in_a_diff(self, repo):
        stage(repo, "notes.txt", f"key: {FAKE_API_KEY}\n")
        git(repo, "commit", "-q", "-m", "second")
        result = run(repo, "--diff", "HEAD~1", "HEAD")
        assert result.returncode == 1
        assert "notes.txt:1" in result.stdout

    def test_a_diff_reports_the_real_line_number(self, repo):
        stage(repo, "notes.txt", "one\ntwo\nthree\nfour\nfive\n")
        git(repo, "commit", "-q", "-m", "second")
        stage(repo, "notes.txt", f"one\nchanged\nthree\nfour\nkey: {FAKE_API_KEY}\n")
        git(repo, "commit", "-q", "-m", "third")
        result = run(repo, "--diff", "HEAD~1", "HEAD")
        assert result.returncode == 1
        assert "notes.txt:5" in result.stdout

    def test_a_diff_line_that_looks_like_a_file_header_hides_nothing(self, repo):
        stage(repo, "notes.txt", f"++ looks like a header\nkey: {FAKE_API_KEY}\n")
        git(repo, "commit", "-q", "-m", "second")
        result = run(repo, "--diff", "HEAD~1", "HEAD")
        assert result.returncode == 1
        assert "notes.txt:2" in result.stdout

    def test_a_diff_covers_non_ascii_paths(self, repo):
        stage(repo, "café.txt", f"key: {FAKE_API_KEY}\n")
        git(repo, "commit", "-q", "-m", "second")
        result = run(repo, "--diff", "HEAD~1", "HEAD")
        assert result.returncode == 1
        assert "API key" in result.stdout

    def test_utf16_files(self, repo):
        path = repo / "notes.txt"
        path.write_text(f"key: {FAKE_API_KEY}\n", encoding="utf-16")
        git(repo, "add", "notes.txt")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "API key" in result.stdout

    def test_utf16_files_in_a_diff(self, repo):
        (repo / "notes.txt").write_text(f"key: {FAKE_API_KEY}\n", encoding="utf-16")
        git(repo, "add", "notes.txt")
        git(repo, "commit", "-q", "-m", "second")
        result = run(repo, "--diff", "HEAD~1", "HEAD")
        assert result.returncode == 1
        assert "API key" in result.stdout

    @pytest.mark.parametrize("line", [
        # Built in pieces so the scanner doesn't report this file's own templates.
        "SECRET" + '_KEY: str = "{value}"',
        "SECRET" + '_KEY = "#{value}"',
        "SECRET" + '_KEY = ")a{value}"',
        "SECRET" + '_KEY = "$a{value}"',
    ])
    def test_signing_keys_in_python_forms(self, repo, line):
        stage(repo, "notes.txt", line.format(value=FAKE_SIGNING_KEY) + "\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "signing key value" in result.stdout

    @pytest.mark.parametrize("name", ["RAZORPAY_WEBHOOK_SECRET", "SARVAM_API_KEY"])
    def test_this_projects_named_credentials(self, repo, name):
        stage(repo, "notes.txt", f"{name}=plainvalueofsomelength1234\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "credential value" in result.stdout

    def test_prefixed_signing_key_names(self, repo):
        stage(repo, "notes.txt", f"JWT_SECRET_KEY={FAKE_SIGNING_KEY}\n")
        assert run(repo, "--staged").returncode == 1

    def test_a_real_value_in_the_template(self, repo):
        stage(repo, ".env.example", f"DJANGO_SECRET_KEY={FAKE_SIGNING_KEY}\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "signing key value" in result.stdout

    @pytest.mark.parametrize("name", [".github/workflows/ci.yml", "config/settings/test.py"])
    def test_a_new_value_in_a_file_with_allowed_synthetics(self, repo, name):
        """The allowlist exempts exact values, so a real key in these files is still caught."""
        stage(repo, name, f"DJANGO_SECRET_KEY: {FAKE_SIGNING_KEY}\n")
        result = run(repo, "--staged")
        assert result.returncode == 1
        assert "signing key value" in result.stdout

    def test_an_exact_value_from_an_env_file(self, repo, tmp_path_factory):
        value = "plainvalue-with-no-known-shape-123"
        stage(repo, "notes.txt", f"oops {value}\n")
        env_file = tmp_path_factory.mktemp("env") / "local.env"
        env_file.write_text(f"MY_API_KEY={value}\n", encoding="utf-8")
        result = run(repo, "--staged", "--env-file", str(env_file))
        assert result.returncode == 1
        assert "MY_API_KEY" in result.stdout

    def test_tracked_files(self, repo):
        stage(repo, "notes.txt", f"key: {FAKE_API_KEY}\n")
        git(repo, "commit", "-q", "-m", "second")
        assert run(repo, "--tracked").returncode == 1


class TestItAllows:
    def test_the_template_with_a_placeholder(self, repo):
        stage(repo, ".env.example", "DJANGO_SECRET_KEY=REPLACE_WITH_A_UNIQUE_RANDOM_KEY\n")
        result = run(repo, "--staged")
        assert result.returncode == 0, result.stdout

    @pytest.mark.parametrize("line", [
        "DJANGO_SECRET_KEY: ${{ secrets.DJANGO_SECRET_KEY }}",
        "DJANGO_SECRET_KEY=...",
        'SECRET_KEY = env("DJANGO_SECRET_KEY")',
        "if settings.SECRET_KEY == os.environ.get('X'):",
        'DJANGO_SECRET_KEY=$signingKey',
    ])
    def test_references_that_hold_no_value(self, repo, line):
        stage(repo, "deploy.txt", line + "\n")
        result = run(repo, "--staged")
        assert result.returncode == 0, result.stdout

    def test_a_clean_change(self, repo):
        stage(repo, "notes.txt", "nothing sensitive\n")
        assert run(repo, "--staged").returncode == 0


class TestOutput:
    def test_findings_never_contain_the_value(self, repo, tmp_path_factory):
        value = "plainvalue-with-no-known-shape-123"
        stage(repo, "a.txt", f"key: {FAKE_API_KEY}\n{value}\nDJANGO_SECRET_KEY={FAKE_SIGNING_KEY}\n")
        env_file = tmp_path_factory.mktemp("env") / "local.env"
        env_file.write_text(f"MY_API_KEY={value}\n", encoding="utf-8")
        result = run(repo, "--staged", "--env-file", str(env_file))
        output = result.stdout + result.stderr
        assert result.returncode == 1
        for secret in (FAKE_API_KEY, FAKE_SIGNING_KEY, value):
            assert secret not in output


class TestWiring:
    def test_placeholder_rules_match_the_settings_guard(self):
        from config.settings.signing_key import PLACEHOLDER_PREFIXES

        assert scanner_module().PLACEHOLDER_PREFIXES == PLACEHOLDER_PREFIXES

    def test_ci_runs_the_scan_on_tracked_files(self):
        workflow = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
        steps = workflow["jobs"]["secrets"]["steps"]
        commands = [step.get("run", "") for step in steps]
        assert any("scan_secrets.py --tracked" in command for command in commands)

    def test_the_scan_does_not_depend_on_other_ci_jobs(self):
        """A lint failure elsewhere must not stop secrets from being checked."""
        workflow = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
        assert "needs" not in workflow["jobs"]["secrets"]
