import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

REPO = Path(__file__).parents[1]


class InstallerIntegrationTests(unittest.TestCase):
    def test_failed_service_activation_restores_the_previous_installation(self):
        bash = (
            r"C:\Program Files\Git\bin\bash.exe"
            if os.name == "nt"
            else shutil.which("bash")
        )
        if not bash or not Path(bash).exists():
            self.skipTest("Bash is not installed")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "installer.sh").write_text(
                (REPO / "3x-ui_reverse_install.sh").read_text(encoding="utf-8"),
                encoding="utf-8",
                newline="\n",
            )
            script = r"""
set -e
cd "$1"
export XUI_REVERSE_LIB_ONLY=1
source installer.sh
trap - EXIT ERR
BASE=$PWD/state
LOG=$BASE/install.log
UI_MODE=''
PROXY=caddy
PROXY_INSTALLED=1
TLS_MODE=proxy
CONTROL_PATH=abcdefghijklmnopqrstuvwxyz1234567890
CONTROL_PORT=45678
mkdir -p "$BASE/controlplane"
printf 'old code' >"$BASE/controlplane/previous.txt"
printf '{"machine_token":"previous"}' >"$BASE/controlplane.json"
printf 'old proxy' >"$BASE/Caddyfile"
run(){ return 0; }
install_self(){ return 0; }
flock(){ return 0; }
control_assets(){ mkdir -p "$1/package"; printf 'new code' >"$1/package/new.txt"; }
control_activate(){ printf 'changed proxy' >"$BASE/Caddyfile"; return 1; }
reload_proxy(){ return 0; }
if control_install; then exit 20; fi
[[ $(cat "$BASE/Caddyfile") == 'old proxy' ]]
[[ $(cat "$BASE/controlplane/previous.txt") == 'old code' ]]
[[ ! -e "$BASE/controlplane/new.txt" ]]
[[ $(cat "$BASE/controlplane.json") == '{"machine_token":"previous"}' ]]
"""
            result = subprocess.run(
                [str(bash), "--noprofile", "--norc", "-s", "--", str(path)],
                input=script,
                text=True,
                encoding="utf-8",
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_config_sync_preserves_credentials_and_updates_domain(self):
        spec = importlib.util.spec_from_file_location(
            "deploy", REPO / "controlplane/deploy.py"
        )
        deploy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deploy)
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "controlplane.json"
            config.write_text(
                json.dumps({"machine_token": "secret", "password_hash": "hash"}),
                encoding="utf-8",
            )
            args = SimpleNamespace(
                config=str(config),
                domain="new.example.com",
                path="a" * 36,
                port=12345,
                panel_port=23456,
                panel_path="panel",
                sub_port=34567,
                sub_path="sub",
                json_path="json",
                clash_path="clash",
            )
            self.assertTrue(deploy.sync_config(args))
            saved = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(saved["machine_token"], "secret")
            self.assertEqual(saved["password_hash"], "hash")
            self.assertEqual(saved["public_origin"], "https://new.example.com")
            self.assertEqual(saved["subscription_upstream"], "http://127.0.0.1:34567")
            self.assertFalse(deploy.sync_config(args))

    def test_both_proxy_templates_preserve_original_urls(self):
        bash = (
            r"C:\Program Files\Git\bin\bash.exe"
            if os.name == "nt"
            else shutil.which("bash")
        )
        if not bash or not Path(bash).exists():
            self.skipTest("Bash is not installed")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "installer.sh").write_text(
                (REPO / "3x-ui_reverse_install.sh").read_text(encoding="utf-8"),
                encoding="utf-8",
                newline="\n",
            )
            script = r"""
set -e
cd "$1"
export XUI_REVERSE_LIB_ONLY=1
source installer.sh
trap - EXIT ERR
BASE=$PWD
SITE=$BASE/site
DOMAIN=panel.example.com
SUB_PORT=23456
SUB_PATH=subtest
JSON_PATH=jsontest
CLASH_PATH=clashtest
PANEL_PORT=34567
PANEL_PATH=paneltest
CONTROL_PORT=45678
CONTROL_PATH=abcdefghijklmnopqrstuvwxyz1234567890
OLD_DOMAINS=''
mkdir -p "$BASE/caddy/sites"
mkdir(){ [[ "$*" == *'/etc/nginx/'* ]] || command mkdir "$@"; }
write_caddy_body "$BASE/legacy.caddy"
printf '{}\n' >"$BASE/controlplane.json"
WEBUI_ENABLED=0
write_caddy_body "$BASE/core.caddy"
write_nginx full "$BASE/core.nginx"
WEBUI_ENABLED=1
write_caddy_body "$BASE/current.caddy"
write_nginx full "$BASE/current.nginx"
HELPER=$BASE/helper.py
write_helper
"""
            result = subprocess.run(
                [str(bash), "--noprofile", "--norc", "-s", "--", str(path)],
                input=script,
                text=True,
                encoding="utf-8",
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            caddy = (path / "current.caddy").read_text(encoding="utf-8")
            nginx = (path / "current.nginx").read_text(encoding="utf-8")
            legacy = (path / "legacy.caddy").read_text(encoding="utf-8")
            core = (path / "core.caddy").read_text(encoding="utf-8")
            core_nginx = (path / "core.nginx").read_text(encoding="utf-8")
            self.assertNotIn("@controlplane", core)
            self.assertNotIn("/abcdefghijklmnopqrstuvwxyz1234567890/", core_nginx)
            self.assertIn("reverse_proxy 127.0.0.1:45678", core)
            self.assertIn("proxy_pass http://127.0.0.1:45678;", core_nginx)
            self.assertIn("reverse_proxy 127.0.0.1:23456", legacy)
            self.assertIn("reverse_proxy 127.0.0.1:45678", caddy)
            self.assertIn("/subtest/* /jsontest/* /clashtest/*", caddy)
            self.assertIn("reverse_proxy 127.0.0.1:34567", caddy)
            self.assertIn("location ^~ /subtest/", nginx)
            self.assertIn("proxy_pass http://127.0.0.1:45678;", nginx)
            self.assertIn("proxy_pass http://127.0.0.1:34567;", nginx)
            self.assertIn("/abcdefghijklmnopqrstuvwxyz1234567890/", nginx)
            compile(
                (path / "helper.py").read_text(encoding="utf-8"), "helper.py", "exec"
            )


if __name__ == "__main__":
    unittest.main()
