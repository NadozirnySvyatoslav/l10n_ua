#!/usr/bin/env python3
"""Перевірки безпеки Odoo, яких не вміє semgrep. Код повернення 1 = збірка червона.

1. ACL (ir.model.access*.csv): запис/створення/видалення для portal, public або без групи.
   Виняток — рядок у .security-exceptions.txt:  <id запису ACL> -- причина
2. Record rules (XML): правило для portal/public, домен якого нічого не обмежує —
   [(1,'=',1)] (будь-які лапки), [], порожній або відсутній domain_force. Порядок атрибутів
   <record> не важливий. Виняток — те саме, за xml id правила.
3. sudo() у контролерах auth='public'/'none' або з auth не-літералом (змінна, **kwargs —
   вважаємо публічним; константу модуля AUTH = '...' розпізнаємо) або без auth (перевизначення
   @http.route() бере auth батька, напр. 'public' у website_sale), а також у публічних методах
   (без '_' на початку) нащадка чужого контролера БЕЗ @route — Odoo сам робить їх маршрутом з auth
   батька, якщо батько має такий маршрут; без маркера на тому ж або попередньому рядку:
       # sudo-ok: причина
   Те саме для обхідних форм суперкористувача: with_user(SUPERUSER_ID|1), env(su=True),
   with_env(... su=True), api.Environment(cr, SUPERUSER_ID, ...).
4. nosemgrep / коротка форма nosem без пояснення (" -- причина").

Запуск:
  python3 tools/sec/check_odoo.py <корінь>               — повний аудит (щотижневий огляд)
  python3 tools/sec/check_odoo.py <корінь> --diff <BASE>  — лише рядки, додані/змінені
                                                            між BASE і HEAD (CI на PR);
                                                            місце видалення = сусідні рядки HEAD
У режимі --diff спрацювання в старому коді не валять PR: їх розбирає щотижневий аудит.
"""
import argparse
import ast
import csv
import pathlib
import re
import subprocess
import sys

ap = argparse.ArgumentParser()
ap.add_argument("root", nargs="?", default=".")
ap.add_argument("--diff", metavar="BASE", help="перевіряти лише зміни BASE..HEAD")
args = ap.parse_args()

ROOT = pathlib.Path(args.root).resolve()
SKIP = {".git", "node_modules", "__pycache__"}
RISKY_GROUPS = {"", "base.group_portal", "base.group_public", "group_portal", "group_public"}
EXC_FILE = ".security-exceptions.txt"
errors = []  # (шлях відносно ROOT, перший рядок, останній рядок, текст)


C_ESC = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote_path(s):
    """Шлях із заголовка diff: git бере в лапки імена з не-ASCII/спецсимволами ("b/\\320\\272...")."""
    if not (len(s) >= 2 and s[0] == s[-1] == '"'):
        return s
    out, i, body = bytearray(), 0, s[1:-1]
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "01234567":
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            out.append(C_ESC.get(nxt, ord(nxt)))
            i += 2
            continue
        out.extend(c.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="surrogateescape")


def changed_lines(base):
    """{шлях: множина номерів рядків у HEAD, доданих або змінених відносно base}."""
    # quotePath=false — кирилиця без лапок; решту (лапки, \t у назві) розбирає unquote_path.
    out = subprocess.run(
        ["git", "-C", str(ROOT), "-c", "core.quotePath=false", "diff", "-U0", "--no-color",
         "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", base, "HEAD"],
        check=True, capture_output=True, text=True).stdout
    result, cur, in_hunk = {}, None, False
    for line in out.splitlines():
        if line.startswith("diff --git "):
            cur, in_hunk = None, False
        elif line.startswith("+++ ") and not in_hunk:
            path = unquote_path(line[4:].rstrip("\t"))  # git дописує \t після імен із пробілами
            cur = None if path == "/dev/null" else path[2:]  # "b/шлях"
            if cur is not None:
                result.setdefault(cur, set())
        elif line.startswith("@@") and cur is not None:
            in_hunk = True
            m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
            start, count = int(m.group(1)), int(m.group(2) or 1)
            if count:
                result[cur].update(range(start, start + count))
            else:
                # Хунк лише з видаленням (@@ -12,1 +11,0 @@): у HEAD рядків немає, start — рядок
                # перед видаленим. Позначаємо його і наступний, щоб спрацювання на записі, з якого
                # прибрали рядок (domain_force з ir.rule, auth з декоратора), не відкинув фільтр.
                result[cur].update(n for n in (start, start + 1) if n >= 1)
    return result


CHANGED = changed_lines(args.diff) if args.diff else None


def files(pattern):
    # case_sensitive=False: Odoo вантажить data/rules.XML і ir.model.access.CSV як звичайні
    # (odoo/tools/convert.py переводить розширення в нижній регістр) — шлюз мусить їх бачити.
    for p in ROOT.rglob(pattern, case_sensitive=False):
        if SKIP.intersection(p.relative_to(ROOT).parts):
            continue
        if CHANGED is not None and rel(p) not in CHANGED:
            continue
        yield p


def rel(p):
    return p.relative_to(ROOT).as_posix()


def report(path, first, last, msg):
    errors.append((path, first, last, msg))


def load_exceptions():
    ex = {}
    f = ROOT / EXC_FILE
    if f.exists():
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition(" -- ")
            if not re.search(r"\w", reason):
                report(EXC_FILE, n, n, "виняток без причини")
            ex[key.strip()] = reason.strip()
    return ex


EXC = load_exceptions()


def check_acl():
    for p in files("ir.model.access*.csv"):
        with p.open(encoding="utf-8") as fh:
            for n, row in enumerate(csv.DictReader(fh), 2):
                group = (row.get("group_id:id") or row.get("group_id/id") or "").strip()
                if group not in RISKY_GROUPS:
                    continue
                perms = [k for k in ("perm_write", "perm_create", "perm_unlink") if (row.get(k) or "").strip() == "1"]
                rid = (row.get("id") or "").strip()
                if perms and rid not in EXC:
                    who = group or "усі користувачі (група порожня)"
                    report(rel(p), n, n, f"{rid}: {','.join(perms)} для {who}")


# Атрибути <record> — у будь-якому порядку і з будь-якими лапками.
RECORD_RE = re.compile(r"<record\b([^>]*)>(.*?)</record>", re.S)
ATTR_RE = re.compile(r"""\b([\w:.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
DOMAIN_RE = re.compile(r"""<field\b[^>]*\bname\s*=\s*["']domain_force["'][^>]*?(?:/>|>(.*?)</field>)""", re.S)
EVAL_RE = re.compile(r"""\beval\s*=\s*(?:"([^"]*)"|'([^']*)')""")
# Домен, що нічого не обмежує: [] або [(N, '=', N)] з будь-якими лапками.
OPEN_DOMAIN_RE = re.compile(r"""^\[\s*(?:\(\s*(\d+)\s*,\s*["']=["']\s*,\s*\1\s*\)\s*,?\s*)?\]$""")


def _attrs(s):
    return {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in ATTR_RE.finditer(s)}


def _open_domain(body):
    """True, якщо domain_force правила не обмежує записів (немає, порожній, [], [(1,'=',1)])."""
    m = DOMAIN_RE.search(body)
    if not m:
        return True  # правило без domain_force — доступ до всіх записів
    tag = m.group(0)[:m.group(0).find(">") + 1]
    ev = EVAL_RE.search(tag)
    value = (ev.group(1) if ev and ev.group(1) is not None else ev.group(2)) if ev else (m.group(1) or "")
    value = value.strip()
    return not value or bool(OPEN_DOMAIN_RE.match(value))


def check_rules():
    for p in files("*.xml"):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in RECORD_RE.finditer(text):
            attrs = _attrs(m.group(1))
            if attrs.get("model") != "ir.rule":
                continue
            rid = attrs.get("id", "?")
            body = m.group(2)
            if re.search(r"group_(portal|public)", body) and _open_domain(body):
                if rid not in EXC:
                    first = text.count("\n", 0, m.start()) + 1
                    last = text.count("\n", 0, m.end()) + 1
                    report(rel(p), first, last, f"правило {rid} відкриває всі записи portal/public")


def module_consts(tree):
    """{ім'я: рядок} для простих присвоєнь рівня модуля (AUTH = 'public')."""
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    consts[t.id] = node.value.value
    return consts


def route_auth(fn, consts):
    """auth маршруту: літерал або константа модуля; будь-що інше — 'dynamic' (вважаємо ризиковим).

    Без auth у декораторі — 'inherited' (теж ризиковий): у перевизначенні (@http.route() у
    нащадку контролера) Odoo бере auth батька, і це може бути 'public'. З AST батька не видно.
    """
    for d in fn.decorator_list:
        if isinstance(d, ast.Attribute) and d.attr == "route" or isinstance(d, ast.Name) and d.id == "route":
            return "inherited"  # @http.route без дужок
        if isinstance(d, ast.Call) and getattr(d.func, "attr", getattr(d.func, "id", "")) == "route":
            for kw in d.keywords:
                if kw.arg is None:
                    return "dynamic"  # **kwargs — auth може прийти звідти
                if kw.arg == "auth":
                    if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        return kw.value.value
                    if isinstance(kw.value, ast.Name) and kw.value.id in consts:
                        return consts[kw.value.id]
                    return "dynamic"
            return "inherited"
    return None


def _dotted(node):
    """'a.b.C' для Name/Attribute, інакше None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return head and f"{head}.{node.attr}"
    return None


def controller_heirs(tree, path=""):
    """Імена класів-нащадків чужого контролера (не прямо від http.Controller).

    Базовий клас — імпорт із модуля '...controllers...' (from odoo.addons.website_sale.controllers.main
    import WebsiteSale, або main.WebsiteSale) чи інший контролер цього ж файлу. У такому класі метод
    без @route може перевизначати маршрут батька: Odoo 19 (http.py:926-928) сам обгортає його в
    route() і бере auth батька, лише пише warning.

    Відносний імпорт (from .main import Base, from . import main) розгортаємо від теки файлу
    path (шлях відносно кореня репо): у controllers/ext.py `.main` — це <модуль>.controllers.main.
    """
    pkg = path.split("/")[:-1]  # теки файлу = пакет для відносного імпорту
    origin = {}  # локальне ім'я -> повний шлях імпорту
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or node.level):
            if node.level:
                up = pkg[:max(len(pkg) - (node.level - 1), 0)]
                module = ".".join(up + (node.module.split(".") if node.module else []))
            else:
                module = node.module
            for a in node.names:
                origin[a.asname or a.name] = f"{module}.{a.name}" if module else a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:  # import odoo.addons.x.controllers.main as m
                    origin[a.asname] = a.name
                # import odoo.addons.x... без as — повний шлях і так у тексті бази

    def resolve(name):
        head, _, rest = name.partition(".")
        full = origin.get(head, head)
        return f"{full}.{rest}" if rest else full

    controllers, heirs = set(), set()
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    for _ in range(len(classes) + 1):  # класи файлу, що наслідують один одного
        for cls in classes:
            for b in cls.bases:
                name = _dotted(b)
                if not name:
                    continue
                full = resolve(name)
                if full.split(".")[-1] == "Controller" and "controllers" not in full.split(".")[:-1]:
                    controllers.add(cls.name)  # прямо від http.Controller — не нащадок
                elif "controllers" in full.split(".")[:-1] or name in controllers:
                    controllers.add(cls.name)
                    heirs.add(cls.name)
    return heirs


MARK = re.compile(r"#\s*sudo-ok:\s*\S")
# semgrep приймає і повну форму маркера (nosemgrep), і коротку (nosem), регістр не важливий.
NOSEM = re.compile(r"#\s*nosem(?:grep)?\b(.*)", re.I)
# Причина — непорожній текст після " -- " (не самі пробіли чи розділові знаки).
NOSEM_REASON = re.compile(r"\s--\s+.*[^\W_]")
SUPERUSER_NAMES = {"SUPERUSER_ID"}


def _is_superuser(node):
    """SUPERUSER_ID, odoo.SUPERUSER_ID, api.SUPERUSER_ID або літерал 1."""
    if isinstance(node, ast.Name):
        return node.id in SUPERUSER_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr in SUPERUSER_NAMES
    return isinstance(node, ast.Constant) and node.value == 1 and not isinstance(node.value, bool)


def superuser_call(node):
    """Назва форми, якщо виклик піднімає права до суперкористувача, інакше None."""
    if not isinstance(node, ast.Call):
        return None
    name = getattr(node.func, "attr", getattr(node.func, "id", ""))
    if name == "sudo":
        # sudo(False) права не піднімає
        if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value is False:
            return None
        return "sudo()"
    for kw in node.keywords:
        if kw.arg == "su" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False):
            return f"{name or 'env'}(su=...)"
    if name == "with_user" and node.args and _is_superuser(node.args[0]):
        return "with_user(SUPERUSER_ID)"
    for kw in node.keywords:
        if kw.arg in ("user", "uid") and _is_superuser(kw.value):
            return f"{name}({kw.arg}=SUPERUSER_ID)"
    if name == "Environment" and len(node.args) > 1 and _is_superuser(node.args[1]):
        return "Environment(cr, SUPERUSER_ID)"
    if name == "Environment" and len(node.args) > 3 and not (
            isinstance(node.args[3], ast.Constant) and node.args[3].value is False):
        return "Environment(..., su)"
    return None


def check_sudo_and_nosemgrep():
    for p in files("*.py"):
        src = p.read_text(encoding="utf-8", errors="ignore")
        lines = src.splitlines()
        for n, line in enumerate(lines, 1):
            m = NOSEM.search(line)
            if m and not NOSEM_REASON.search(m.group(1)):
                report(rel(p), n, n, "nosemgrep/nosem без пояснення (' -- причина')")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            report(rel(p), e.lineno or 1, e.lineno or 1, f"не парситься ({e.msg})")
            continue
        consts = module_consts(tree)
        heirs = controller_heirs(tree, rel(p))
        # Публічні методи нащадків контролера без @route — можливе перевизначення маршруту батька.
        undecorated = {
            id(fn) for cls in tree.body if isinstance(cls, ast.ClassDef) and cls.name in heirs
            for fn in cls.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not fn.name.startswith("_")}
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            auth = route_auth(fn, consts)
            if auth is None and id(fn) in undecorated:
                auth = "inherited"
            if auth not in ("public", "none", "dynamic", "inherited"):
                continue
            # Зміна декоратора (напр. auth='user' -> 'public') теж робить старий sudo() новим ризиком.
            # Без декоратора — рядок def.
            deco_first = min([d.lineno for d in fn.decorator_list] or [fn.lineno])
            deco_last = max([d.end_lineno for d in fn.decorator_list] or [fn.lineno])
            for node in ast.walk(fn):
                form = superuser_call(node)
                if form:
                    ln = node.lineno
                    near = lines[ln - 1] + "\n" + (lines[ln - 2] if ln > 1 else "")
                    if MARK.search(near):
                        continue
                    msg = f"{form} у маршруті auth='{auth}' ({fn.name}) без '# sudo-ok: причина'"
                    report(rel(p), ln, ln, msg)
                    report(rel(p), deco_first, deco_last, msg + f" [декоратор, sudo на рядку {ln}]")


check_acl()
check_rules()
check_sudo_and_nosemgrep()

if CHANGED is not None:
    errors = [e for e in errors if CHANGED.get(e[0], set()).intersection(range(e[1], e[2] + 1))]
    # одне спрацювання на sudo(): якщо змінено і рядок, і декоратор — лишаємо рядок sudo()
    seen, uniq = set(), []
    for e in errors:
        m = re.search(r"\[декоратор, sudo на рядку (\d+)\]", e[3])
        key = (e[0], int(m.group(1)) if m else e[1], e[3].split(" [декоратор")[0])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(e)
    errors = uniq
else:
    errors = [e for e in errors if "[декоратор" not in e[3]]

if errors:
    print("Перевірка безпеки не пройдена:")
    for path, first, _last, msg in errors:
        print(f"  - {path}:{first}: {msg}")
    sys.exit(1)
print("check_odoo: ок" + (f" (зміни від {args.diff})" if args.diff else " (повний аудит)"))
