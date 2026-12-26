# SPDX-License-Identifier: Apache-2.0
"""Real stdio MCP and Unix broker. Set SAOS_TEST_INSTANCE to run guest checks."""

import contextlib
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path("rootfs/usr/local/lib/superagentos").resolve()))
import mcpfs


class Projection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.secret = secrets.token_hex(24)
        self.audit = self.root/"audit"
        self.policy = self.root/"policy"
        self.policy.write_text(json.dumps({"demo":{
            "command":[sys.executable, str(Path("tests/mcp-fixture.py").resolve())],
            "env":["FIXTURE_SECRET"], "tools":{"double":"read","remove":"write"},
            "resources":{"docs/example":"docs://example"},
            "skills":{"billing/SKILL.md":"skill://billing/SKILL.md"},
            "requests":6}}))

    @contextlib.contextmanager
    def proxy(self, instance=None):
        args = ["--instance",instance] if instance else ["--listen",self.root/"socket"]
        with subprocess.Popen([sys.executable,"-I","tools/broker.py","--mcp","--audit",self.audit,
                               "--policy",self.policy,*args],stdout=subprocess.PIPE,
                              env=dict(os.environ,FIXTURE_SECRET=self.secret)) as proc:
            try:
                yield json.loads(proc.stdout.readline())
            finally:
                proc.terminate()
                proc.wait(timeout=10)

    def test_projection(self):
        tree = self.root/"view"
        with self.proxy() as conn, patch.object(mcpfs,"ROOT",tree):
            mcpfs.stage(tree,conn,["demo"],False)
            server = tree/"demo"
            tool = server/"tools/double"
            self.assertEqual(list((server/"tools").iterdir()), [tool])
            self.assertTrue(os.access(tool,os.X_OK))
            self.assertEqual((server/"resources/docs/example").read_text(),"invoice")
            self.assertEqual((server/"skills/billing/SKILL.md").read_text(),"check totals")
            self.assertEqual(mcpfs.invoke(tool,["--help"])[0]["access"],"read")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                mcpfs.invoke(tool,["--n=21","--label","001"])
            self.assertEqual(json.loads(out.getvalue()),{"answer":42,"label":"001"})
            for name in ["hidden","remove"]:
                with self.assertRaisesRegex(ValueError,"403"):
                    mcpfs.request(conn,"demo",op="call",name=name,arguments={})
            for path in tree.rglob("*"):
                if path.is_file():
                    self.assertNotIn(self.secret.encode(),path.read_bytes())
        with self.proxy() as conn:
            for _ in range(2):
                mcpfs.request(conn,"demo",op="catalog")
            with self.assertRaisesRegex(ValueError,"429"):
                mcpfs.request(conn,"demo",op="catalog")
        self.assertNotIn(self.secret,self.audit.read_text())
        self.assertIn("exhausted",self.audit.read_text())

    @unittest.skipUnless(os.environ.get("SAOS_TEST_INSTANCE"), "needs disposable VM")
    def test_guest(self):
        name = os.environ["SAOS_TEST_INSTANCE"]
        with self.proxy(Path(os.environ["SAOS_VM_HOME"])/name) as conn:
            subprocess.run(["tools/saos-vm","ssh",name,"bash","-se","--",conn["socket"]],
                           timeout=120,check=True,text=True,input=r"""
test -z "${FIXTURE_SECRET:-}"
sudo -n saos mcpfs mount demo --socket "$1"
trap 'sudo -n saos mcpfs unmount' EXIT
findmnt -nro OPTIONS /mcp | grep -w ro
test "$(ls /mcp/demo/tools)" = double
/mcp/demo/tools/double --help | jq -e '.inputSchema.properties.n.type == "integer"'
/mcp/demo/tools/double --label 001 --n 21 | jq -e '.answer == 42 and .label == "001"'
printf '%s' '{"n":7,"label":"test"}' | /mcp/demo/tools/double | jq -e '.answer == 14'
test "$(cat /mcp/demo/resources/docs/example)" = invoice
test "$(saos mcpfs read demo resources docs/example)" = invoice
grep -F 'check totals' /mcp/demo/skills/billing/SKILL.md
test "$(curl -s --unix-socket "$1" -o /dev/null -w '%{http_code}' -d '{"op":"call","name":"remove","arguments":{}}' http://localhost/v1/demo)" = 403
""")
        self.assertIn("denied",self.audit.read_text())
        self.assertEqual(self.audit.read_text().count('"outcome": "ok"'),6)
        print("PASS restricted VM read-only /mcp, live stdio tools, resources, skills and blocked writes")


if __name__ == "__main__":
    unittest.main()
