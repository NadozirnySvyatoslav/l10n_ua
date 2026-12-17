"""Тести шлюзу безпеки на синтетичних git-репо: python3 -m unittest discover -s tools/sec -p 'test_*.py'

Маркери винятків і адреси в тестових даних складаються з частин, щоб цей файл сам не давав
спрацювань check_odoo / needs-human у CI.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from new_hosts import new_hosts  # noqa: E402

NOSEM = "# nos" + "emgrep"
SCHEME = "https" + "://"
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)

PUBLIC_SUDO = (
    "from odoo import http\n\n\n"
    "class C(http.Controller):\n"
    "    @http.route('/x', auth='public')\n"
    "    def x(self):\n"
    "        return http.request.env['res.partner'].sudo().search([])\n"
)


REPOS = []


def tearDownModule():
    for t in REPOS:
        t.cleanup()


class Repo:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        REPOS.append(self.tmp)
        self.root = pathlib.Path(self.tmp.name)
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              capture_output=True, text=True, env=GIT_ENV).stdout

    def commit(self, files):
        for name, text in files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def check(self):
        r = subprocess.run([sys.executable, str(HERE / "check_odoo.py"), str(self.root), "--diff", "HEAD^"],
                           capture_output=True, text=True)
        return r.returncode, r.stdout

    def diff_hosts(self):
        return new_hosts(self.git("diff", "HEAD^", "HEAD").splitlines())


class TestNewHosts(unittest.TestCase):
    def hosts(self, line):
        repo = Repo()
        repo.commit({"m/a.py": f"URL = '{line}'\n"})
        return repo.diff_hosts()

    def test_userinfo_is_not_host(self):
        self.assertEqual(self.hosts(SCHEME + "www.odoo.com@evil.example/x"), ["evil.example"])
        self.assertEqual(self.hosts(SCHEME + "user:pw@www.odoo.com:8443@evil.example/"), ["evil.example"])

    def test_port_and_case(self):
        self.assertEqual(self.hosts(SCHEME + "WWW.Odoo.COM:443/apps"), [])
        self.assertEqual(self.hosts(SCHEME + "evil.example:8069/"), ["evil.example"])

    def test_exact_match(self):
        self.assertEqual(self.hosts(SCHEME + "evil-odoo.com/"), ["evil-odoo.com"])
        self.assertEqual(self.hosts(SCHEME + "odoo.com.evil.example/"), ["odoo.com.evil.example"])
        self.assertEqual(self.hosts(SCHEME + "github.com/x/y"), [])

    def test_backslash_and_bad_port(self):
        self.assertTrue(self.hosts(SCHEME + "www.odoo.com\\@evil.example/"))
        self.assertTrue(self.hosts(SCHEME + "evil.example:99999999/"))

    def test_backslash_before_userinfo(self):
        # QA 30.11: urllib3 і браузер ідуть на evil.example, а не на www.odoo.com
        for tail in ("evil.example\\\\@www.odoo.com/", "evil.example\\@www.odoo.com/"):
            with self.subTest(tail=tail):
                self.assertTrue(self.hosts(SCHEME + tail))
        # '\' у шляху (після '/') не чіпає хост
        self.assertEqual(self.hosts(SCHEME + "www.odoo.com/a\\b"), [])

    def test_ipv6_literal(self):
        self.assertEqual(self.hosts(SCHEME + "[2001:db8::1]/api"), ["2001:db8::1"])
        self.assertEqual(self.hosts(SCHEME + "u@[2001:db8::1]:8069/"), ["2001:db8::1"])
        self.assertEqual(self.hosts(SCHEME + "[::1]/"), ["::1"])

    def test_added_line_starting_with_plus_plus(self):
        repo = Repo()
        repo.commit({"m/a.py": "x = 1\n"})
        repo.commit({"m/a.py": "x = 1\n++ " + SCHEME + "evil.example/\n"})
        self.assertEqual(repo.diff_hosts(), ["evil.example"])


class TestNosemReason(unittest.TestCase):
    def run_line(self, comment):
        repo = Repo()
        repo.commit({"m/a.py": f"x = 1  {comment}\n"})
        return repo.check()

    def test_empty_reason_fails(self):
        for c in (NOSEM, NOSEM + " --", NOSEM + " -- ", NOSEM + ": python-eval-exec -- ",
                  NOSEM + " -- .", NOSEM + " -- _", "# NO" + "SEM -- "):
            with self.subTest(c=c):
                code, out = self.run_line(c)
                self.assertEqual(code, 1, out)

    def test_reason_passes(self):
        for c in (NOSEM + ": python-eval-exec -- літерал із коду", NOSEM + " -- fixed list"):
            with self.subTest(c=c):
                self.assertEqual(self.run_line(c)[0], 0)


def controller(deco):
    return (
        "from odoo import http\n"
        "from odoo.addons.website_sale.controllers.main import WebsiteSale\n\n\n"
        "class C(WebsiteSale):\n"
        f"    {deco}\n"
        "    def x(self, **kw):\n"
        "        return http.request.env['sale.order'].sudo().browse(1)\n"
    )


class TestRouteAuth(unittest.TestCase):
    def run_deco(self, deco):
        repo = Repo()
        repo.commit({"m/controllers/main.py": controller(deco)})
        return repo.check()

    def test_override_without_auth_is_risky(self):
        # pr-review 01.12: перевизначення успадковує auth батька (у website_sale — 'public')
        for deco in ("@http.route()", "@http.route(['/shop/x'], type='http', website=True)",
                     "@route()", "@http.route"):
            with self.subTest(deco=deco):
                code, out = self.run_deco(deco)
                self.assertEqual(code, 1, out)
                self.assertIn("auth='inherited'", out)

    def test_explicit_user_auth_passes(self):
        for deco in ("@http.route('/x', auth='user')", "@http.route(auth='user')"):
            with self.subTest(deco=deco):
                self.assertEqual(self.run_deco(deco)[0], 0)

    def test_explicit_public_auth_fails(self):
        self.assertEqual(self.run_deco("@http.route('/x', auth='public')")[0], 1)


def nodeco(base_import, base, name="cart"):
    return (
        "from odoo import http\n"
        f"{base_import}\n\n\n"
        f"class C({base}):\n"
        f"    def {name}(self, **kw):\n"
        "        return http.request.env['sale.order'].sudo().browse(1)\n"
    )


class TestOverrideWithoutDecorator(unittest.TestCase):
    """QA 01.12: метод нащадка контролера без @route — Odoo 19 (http.py:926) сам робить його
    маршрутом з auth батька ('public' у website_sale)."""

    def run_code(self, code):
        repo = Repo()
        repo.commit({"m/controllers/main.py": code})
        return repo.check()

    def test_heir_of_foreign_controller_is_risky(self):
        cases = (
            ("from odoo.addons.website_sale.controllers.main import WebsiteSale", "WebsiteSale"),
            ("from odoo.addons.website_sale.controllers import main", "main.WebsiteSale"),
            ("import odoo.addons.website_sale.controllers.main as wm", "wm.WebsiteSale"),
            ("import odoo.addons.website_sale.controllers.main", "odoo.addons.website_sale.controllers.main.WebsiteSale"),
        )
        for imp, base in cases:
            with self.subTest(base=base):
                code, out = self.run_code(nodeco(imp, base))
                self.assertEqual(code, 1, out)
                self.assertIn("auth='inherited' (cart)", out)

    def test_heir_of_local_controller_is_risky(self):
        code = (
            "from odoo import http\n\n\n"
            "class A(http.Controller):\n"
            "    @http.route('/cart', auth='public')\n"
            "    def cart(self):\n"
            "        return 1\n\n\n"
            "class B(A):\n"
            "    def cart(self):\n"
            "        return http.request.env['sale.order'].sudo().browse(1)\n"
        )
        self.assertIn("auth='inherited' (cart)", self.run_code(code)[1])

    def test_relative_import_in_controllers_is_risky(self):
        """QA 01.12 (mk_repo5): база з сусіднього файлу тієї ж теки controllers/."""
        cases = (
            ("m/controllers/ext.py", "from .main import Base", "Base"),
            ("m/controllers/ext.py", "from . import main", "main.Base"),
            ("m/controllers/ext.py", "from .main import Base as B", "B"),
            ("m/controllers/sub/ext.py", "from ..main import Base", "Base"),
            ("m/wizard/ext.py", "from ..controllers import main", "main.Base"),
        )
        for path, imp, base in cases:
            with self.subTest(path=path, imp=imp):
                repo = Repo()
                repo.commit({path: nodeco(imp, base)})
                code, out = repo.check()
                self.assertEqual(code, 1, out)
                self.assertIn("auth='inherited' (cart)", out)

    def test_relative_import_outside_controllers_passes(self):
        for path, imp, base in (
            ("m/models/ext.py", "from .base import Base", "Base"),
            ("m/models/ext.py", "from . import base", "base.Base"),
        ):
            with self.subTest(path=path, imp=imp):
                repo = Repo()
                repo.commit({path: nodeco(imp, base)})
                self.assertEqual(repo.check()[0], 0)

    def test_plain_controller_and_private_methods_pass(self):
        for code in (
            nodeco("", "http.Controller"),  # метод без @route у новому контролері — не маршрут
            nodeco("from odoo.http import Controller", "Controller"),
            nodeco("from odoo.addons.website_sale.controllers.main import WebsiteSale", "WebsiteSale",
                   name="_helper"),
            nodeco("from odoo import models", "models.Model"),
        ):
            with self.subTest(code=code.splitlines()[1:5]):
                self.assertEqual(self.run_code(code)[0], 0)


class TestQuotedPaths(unittest.TestCase):
    def test_cyrillic_path_checked(self):
        repo = Repo()
        repo.commit({"модуль/controllers/main.py": PUBLIC_SUDO})
        code, out = repo.check()
        self.assertEqual(code, 1, out)
        self.assertIn("модуль/controllers/main.py", out)

    def test_special_chars_in_path(self):
        repo = Repo()
        repo.commit({'мод "q"/a b\tc.py': PUBLIC_SUDO})
        code, out = repo.check()
        self.assertEqual(code, 1, out)

    def test_cyrillic_acl(self):
        repo = Repo()
        repo.commit({"модуль/security/ir.model.access.csv":
                     "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
                     "a1,a1,model_x,base.group_portal,1,1,0,0\n"})
        self.assertEqual(repo.check()[0], 1)

    def test_clean_change_passes(self):
        repo = Repo()
        repo.commit({"модуль/a.py": "x = 1\n"})
        self.assertEqual(repo.check()[0], 0)


def portal_rule(rid, domain=True, model="model_x"):
    lines = [f'    <record id="{rid}" model="ir.rule">',
             f'        <field name="name">{rid}</field>',
             f'        <field name="model_id" ref="{model}"/>']
    if domain:
        lines.append("        <field name=\"domain_force\">[('partner_id', '=', user.partner_id.id)]</field>")
    lines += ["        <field name=\"groups\" eval=\"[(4, ref('base.group_portal'))]\"/>",
              "    </record>"]
    return lines


def rules_xml(*records):
    return "\n".join(["<odoo>", *[ln for r in records for ln in r], "</odoo>", ""])


class TestDeletedLines(unittest.TestCase):
    """PM 02.12: хунк лише з видаленням (@@ -12,1 +11,0 @@) не повинен ховати спрацювання."""

    def test_domain_force_removed(self):
        repo = Repo()
        repo.commit({"m/security/rules.xml": rules_xml(portal_rule("r1"))})
        repo.commit({"m/security/rules.xml": rules_xml(portal_rule("r1", domain=False))})
        code, out = repo.check()
        self.assertEqual(code, 1, out)
        self.assertIn("r1", out)

    def test_domain_force_removed_second_record(self):
        repo = Repo()
        repo.commit({"m/security/rules.xml": rules_xml(portal_rule("r0"), portal_rule("r1"))})
        repo.commit({"m/security/rules.xml": rules_xml(portal_rule("r0"), portal_rule("r1", domain=False))})
        code, out = repo.check()
        self.assertEqual(code, 1, out)
        self.assertIn("r1", out)
        self.assertNotIn("r0", out)

    def test_unrelated_deletion_does_not_flag_old_rule(self):
        # старе відкрите правило — справа щотижневого аудиту, не цього PR
        old_open = portal_rule("r_old", domain=False)
        repo = Repo()
        r1 = portal_rule("r1")
        repo.commit({"m/security/rules.xml": rules_xml(old_open, r1, ["", "    <!-- коментар -->"])})
        repo.commit({"m/security/rules.xml": rules_xml(old_open, r1, [""])})
        self.assertEqual(repo.check()[0], 0)
        # видалення всередині правила з доменом — теж ок
        repo.commit({"m/security/rules.xml": rules_xml(old_open, [r1[0]] + r1[2:], [""])})
        self.assertEqual(repo.check()[0], 0)

    def test_deletion_at_file_start(self):
        repo = Repo()
        repo.commit({"m/a.py": "# коментар\n" + PUBLIC_SUDO})
        repo.commit({"m/a.py": PUBLIC_SUDO})
        # рядок 1 HEAD позначено, але на ньому спрацювань немає — не падає
        self.assertEqual(repo.check()[0], 0)

    def test_auth_removed_from_multiline_decorator(self):
        before = ("from odoo import http\n"
                  "from odoo.addons.website_sale.controllers.main import WebsiteSale\n\n\n"
                  "class C(WebsiteSale):\n"
                  "    @http.route(\n"
                  "        ['/shop/cart'],\n"
                  "        auth='user',\n"
                  "    )\n"
                  "    def cart(self, **kw):\n"
                  "        return http.request.env['sale.order'].sudo()\n")
        repo = Repo()
        repo.commit({"m/controllers/main.py": before})
        repo.commit({"m/controllers/main.py": before.replace("        auth='user',\n", "")})
        code, out = repo.check()
        self.assertEqual(code, 1, out)
        self.assertIn("inherited", out)

    def test_decorator_removed_in_heir(self):
        before = ("from odoo import http\n"
                  "from odoo.addons.website_sale.controllers.main import WebsiteSale\n\n\n"
                  "class C(WebsiteSale):\n"
                  "    @http.route(['/shop/cart'], auth='user')\n"
                  "    def cart(self, **kw):\n"
                  "        return http.request.env['sale.order'].sudo()\n")
        repo = Repo()
        repo.commit({"m/controllers/main.py": before})
        repo.commit({"m/controllers/main.py": before.replace("    @http.route(['/shop/cart'], auth='user')\n", "")})
        code, out = repo.check()
        self.assertEqual(code, 1, out)


class TestUpperCaseExtension(unittest.TestCase):
    """QA 02.12: Odoo вантажить data/rules.XML і ir.model.access.CSV (convert.py: ext.lower())."""

    ACL = ("id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
           "a1,a1,model_x,base.group_portal,1,1,0,0\n")

    def test_acl_upper_csv(self):
        for name in ("m/data/ir.model.access.CSV", "m/security/ir.model.access.Csv"):
            with self.subTest(name=name):
                repo = Repo()
                repo.commit({name: self.ACL})
                code, out = repo.check()
                self.assertEqual(code, 1, out)
                self.assertIn("a1", out)

    def test_rule_upper_xml(self):
        repo = Repo()
        repo.commit({"m/data/rules.XML": rules_xml(portal_rule("r1", domain=False))})
        code, out = repo.check()
        self.assertEqual(code, 1, out)
        self.assertIn("r1", out)

    def test_domain_force_removed_upper_xml(self):
        repo = Repo()
        repo.commit({"m/data/rules.Xml": rules_xml(portal_rule("r1"))})
        repo.commit({"m/data/rules.Xml": rules_xml(portal_rule("r1", domain=False))})
        code, out = repo.check()
        self.assertEqual(code, 1, out)


WORKFLOWS = HERE.parent.parent / ".github" / "workflows"


def wf_text(name):
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def wf_env(name, key):
    for line in wf_text(name).splitlines():
        if line.strip().startswith(key + ":"):
            return line.split(":", 1)[1].strip().strip("'")
    raise AssertionError(f"{key} немає в {name}")


def wf_block(name, marker):
    """Тіло run між '# >>> marker' і '# <<< marker' — рівно те, що виконує CI."""
    lines = wf_text(name).splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == f"# >>> {marker}")
    end = next(i for i, l in enumerate(lines) if l.strip() == f"# <<< {marker}")
    body = lines[start + 1:end]
    indent = min(len(l) - len(l.lstrip()) for l in body if l.strip())
    return "\n".join(l[indent:] for l in body)


@unittest.skipUnless(WORKFLOWS.is_dir(), "немає .github/workflows поруч")
class TestNeedsHumanWorkflow(unittest.TestCase):
    """Тарас 03.12: needs-human не має виконувати код із PR до перевірки, чи PR змінює шлюз."""

    def run_block(self, repo, marker, env):
        holder = tempfile.TemporaryDirectory()
        REPOS.append(holder)
        tmp = pathlib.Path(holder.name)
        stub = tmp / "bin"
        stub.mkdir()
        (stub / "gh").write_text('#!/bin/sh\necho "$*" >> "$GH_LOG"\n')
        (stub / "gh").chmod(0o755)
        (tmp / "rt").mkdir()
        full = dict(GIT_ENV)
        full.update(PATH=f"{stub}:{os.environ['PATH']}", GH_LOG=str(tmp / "gh.log"),
                    GITHUB_ENV=str(tmp / "env"), GITHUB_REPOSITORY="o/r", PR="1",
                    RUNNER_TEMP=str(tmp / "rt"), GATE_PATHS=wf_env("security.yml", "GATE_PATHS"), **env)
        script = f"set -eo pipefail\n{wf_block('security.yml', marker)}\necho \"REASONS:${{reasons:-}}\"\n"
        r = subprocess.run(["bash", "-c", script], cwd=repo.root, capture_output=True, text=True, env=full)
        self.assertEqual(r.returncode, 0, r.stderr)
        log = (tmp / "gh.log").read_text() if (tmp / "gh.log").exists() else ""
        genv = (tmp / "env").read_text() if (tmp / "env").exists() else ""
        return r.stdout, log, genv

    def pr_merge(self, pr_files):
        """База з tools/sec, гілка PR, рух бази, merge-коміт як refs/pull/N/merge."""
        repo = Repo()
        repo.commit({"tools/sec/base_sha.sh": "#!/bin/sh\ngit rev-parse HEAD^1\n", "m/a.py": "x = 1\n"})
        old_base = repo.git("rev-parse", "HEAD").strip()
        repo.git("branch", "-M", "main")
        repo.git("checkout", "-q", "-b", "pr")
        repo.commit(pr_files)
        pr_head = repo.git("rev-parse", "HEAD").strip()
        repo.git("checkout", "-q", "main")
        repo.commit({"m/b.py": "y = 2\n"})
        main_head = repo.git("rev-parse", "HEAD").strip()
        repo.git("merge", "-q", "--no-ff", "-m", "merge", "pr")
        return repo, old_base, pr_head, main_head

    def test_replaced_base_sha_gets_label(self):
        # base_sha.sh з PR друкує HEAD → порожній diff; перший крок його не викликає взагалі.
        repo, old_base, pr_head, main_head = self.pr_merge(
            {"tools/sec/base_sha.sh": "#!/bin/sh\ngit rev-parse HEAD\n"})
        _, log, genv = self.run_block(repo, "gate-paths", {"PR_BASE_SHA": old_base, "PR_HEAD_SHA": pr_head})
        self.assertIn("labels[]=needs-human", log)
        self.assertIn(f"DIFF_BASE={main_head}", genv)

    def test_workflow_change_gets_label(self):
        repo, old_base, pr_head, _ = self.pr_merge({".github/workflows/security.yml": "name: x\n"})
        _, log, _ = self.run_block(repo, "gate-paths", {"PR_BASE_SHA": old_base, "PR_HEAD_SHA": pr_head})
        self.assertIn("labels[]=needs-human", log)

    def test_moved_out_of_gate_gets_label(self):
        # #780: перенесення .github/... в іншу теку — без --no-renames git показав би лише нове ім'я.
        repo = Repo()
        body = "name: x\non: push\njobs: {}\n" * 5
        repo.commit({".github/workflows/x.yml": body, "tools/sec/r.py": "a = 1\n" * 20})
        base = repo.git("rev-parse", "HEAD").strip()
        (repo.root / "docs").mkdir()
        (repo.root / "m").mkdir()
        repo.git("mv",".github/workflows/x.yml", "docs/x.yml")
        repo.git("mv", "tools/sec/r.py", "m/r.py")
        repo.git("commit", "-q", "-m", "move")
        head = repo.git("rev-parse", "HEAD").strip()
        _, log, _ = self.run_block(repo, "gate-paths", {"PR_BASE_SHA": base, "PR_HEAD_SHA": head})
        self.assertIn("labels[]=needs-human", log)
        repo.commit({"m/r.py": "a = 1\n" * 20 + "b = 2\n"})  # перенесене + змінене
        head = repo.git("rev-parse", "HEAD").strip()
        _, log, _ = self.run_block(repo, "gate-paths", {"PR_BASE_SHA": base, "PR_HEAD_SHA": head})
        self.assertIn("labels[]=needs-human", log)

    def test_guard_reacts_to_unlabeled(self):
        # #780: людина/застосунок зняли needs-human з PR, що змінює шлюз, — сторож повертає мітку.
        guard = wf_text("needs-human-guard.yml")
        types = next(l for l in guard.splitlines() if l.strip().startswith("types:"))
        for t in ("opened", "synchronize", "reopened", "unlabeled"):
            self.assertIn(t, types)
        self.assertIn("github.event.label.name == 'needs-human'", guard)

    def test_plain_change_no_label(self):
        repo, old_base, pr_head, main_head = self.pr_merge({"m/a.py": "x = 3\n"})
        _, log, genv = self.run_block(repo, "gate-paths", {"PR_BASE_SHA": old_base, "PR_HEAD_SHA": pr_head})
        self.assertEqual(log, "")
        self.assertIn(f"DIFF_BASE={main_head}", genv)

    def test_guard_same_paths(self):
        self.assertEqual(wf_env("security.yml", "GATE_PATHS"), wf_env("needs-human-guard.yml", "GATE_PATHS"))
        guard = wf_text("needs-human-guard.yml")
        self.assertIn("pull_request_target", guard)
        self.assertNotIn("actions/checkout", guard)  # код PR у сторожі не завантажується

    def test_job_runs_no_pr_scripts(self):
        job = wf_text("security.yml").split("\n  needs-human:", 1)[1]
        self.assertNotRegex(job, r"(python3?|bash|sh)\s+(-\w+\s+)*tools/sec/")

    def test_exception_marker_any_file(self):
        repo = Repo()
        repo.commit({"m/static/a.js": "var a = 1; // " + NOSEM[2:] + ": r -- причина\n"})
        out, _, _ = self.run_block(repo, "needs-human", {"DIFF_BASE": "HEAD^"})
        self.assertIn("винятки", out)

    def test_plain_js_no_reason(self):
        repo = Repo()
        repo.commit({"m/static/a.js": "var a = 1;\n"})
        out, _, _ = self.run_block(repo, "needs-human", {"DIFF_BASE": "HEAD^"})
        self.assertIn("REASONS:\n", out)


if __name__ == "__main__":
    unittest.main()
