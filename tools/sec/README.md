# Шлюз безпеки для PR

Автор пакета — Олег Мельник (IT-безпека), 21.11.2026; впровадження — Данило Петрів.
Принцип: «можна/не можна» вирішує CI, а не агент. Людину кличемо лише тоді, коли шлюз щось зупинив.

## Що перевіряється (`.github/workflows/security.yml`, на кожен PR і push у 19.0/20.0)
- gitleaks — секрети в комітах PR. Бінарник фіксованої версії, перевіряється sha256.
- semgrep (`.semgrep/odoo.yml`) — SQL зі складанням рядків, eval/exec, safe_eval з даних запиту,
  shell=True/os.system, verify=False, csrf=False, pickle. Запуск з `--baseline-commit`: лише нові спрацювання.
- check_odoo (`tools/sec/check_odoo.py --diff BASE`) — ACL із записом для portal/public або без групи,
  record rules `[(1,'=',1)]` для portal/public, `sudo()` у маршрутах `auth='public'/'none'`, з auth
  не-літералом або **без auth** (`@http.route()` у перевизначенні бере auth батька, напр. `public`
  у website_sale) або **без декоратора** — публічний метод (без `_` на початку) у нащадку чужого
  контролера (`from odoo.addons.<x>.controllers… import …`, відносний імпорт із тієї ж теки
  `controllers/` — `from .main import Base`, `from . import main` — або інший контролер того ж файлу): Odoo 19
  (`odoo/http.py:926–928`) сам обгортає такий метод у `route()` і бере auth батька
  без `# sudo-ok: причина` (так само `with_user(SUPERUSER_ID)`, `env(su=True)`, `env(user=SUPERUSER_ID)`,
  `api.Environment(cr, SUPERUSER_ID, …)`), маркер semgrep (повна або коротка форма) без причини.
  Лише рядки, змінені в PR; зміна `auth` у декораторі над старим `sudo()` теж рахується.
  Видалення теж рахується: хунк лише з видаленням (`@@ -12,1 +11,0 @@`) позначає сусідні рядки HEAD
  (перед і після місця видалення). Тож прибраний `domain_force` з portal/public `ir.rule`, прибраний
  `auth='user'` чи весь `@http.route` у нащадку контролера валять PR. Побічно: старе спрацювання на
  записі, що прилягає до місця видалення, теж покажеться — розбирати як зазвичай.
- needs-human — PR змінює права доступу (будь-який файл у теці `security/` чи `ir.model.access*.csv`,
  зокрема видалення; будь-який `.xml`, що містить `ir.rule` у базі або в HEAD — видалене правило
  відкриває записи, а check_odoo видалений файл не бачить), `.github/`, `.semgrep/`, `.semgrepignore`, `tools/sec/`, залежності,
  `external_dependencies`, додає винятки (маркер semgrep у будь-якій формі, `sudo-ok:` — у файлі
  будь-якого типу, `.security-exceptions.txt`) або нові зовнішні хости у `.py/.js/.xml/.csv/.json/.html`
  (`tools/sec/new_hosts.py`: hostname з повного authority через urllib.parse, без userinfo і порту,
  точний збіг з білим списком — `https://www.odoo.com@evil.example` дає `evil.example`).
  Тоді CI ставить мітку `needs-human`: PR не мержимо і не запускаємо на боксі, доки Святослав
  не перегляне і сам не зніме мітку. CI мітку лише ставить, не знімає.
- Порядок у job needs-human (код із PR не виконується):
  1) **першим кроком, інлайн у workflow** — база diff (перший батько merge-коміту або `base.sha`) і зміни
     самого шлюзу (`GATE_PATHS`: `.github/`, `.semgrep/`, `.semgrepignore`, `tools/sec/`, `.gitleaks*`,
     `.security-exceptions*`, `.pre-commit*`) → мітка одразу. `base_sha.sh` з PR тут не викликається:
     PR, що підміняє його (порожній diff), чи `new_hosts.py`, мітку отримує;
  2) решта перевірок — інлайн, `new_hosts.py` береться з **базової гілки** (`git show $DIFF_BASE:…`,
     `python3 -I`), не з дерева PR.
- Сторож `.github/workflows/needs-human-guard.yml` (`pull_request_target`): GitHub бере його з базової
  гілки, тож PR, що переписує `security.yml` (прибирає needs-human), мітку все одно отримує. Без checkout:
  список файлів — з API (нове і старе ім'я), код PR не завантажується. `GATE_PATHS` в обох файлах
  однакові — це звіряє `test_gate.py`. Діє лише після злиття в базову гілку.
  Сторож спрацьовує й на `unlabeled`: якщо з PR, що змінює шлюз, зняли `needs-human`, мітка повертається.
  Межа: зняття мітки через `GITHUB_TOKEN` іншого workflow GitHub подією не оголошує, сторож його не
  побачить — від цього захищає лише обов'язкова перевірка, а не мітка.
- Списки файлів у needs-human рахуються з `--no-renames`: перенесення з `.github/`/`tools/sec/` в іншу
  теку дає і старе ім'я, тож мітка ставиться.
- Вимога до репо (вмикає Святослав): branch protection на `19.0`/`20.0` з обов'язковими перевірками
  `gitleaks`, `semgrep`, `acl`, `needs-human`, `gate-paths`. Без цього PR, що видаляє job, дає зелений
  статус (видалений job просто не звітує).
- Python ≥ 3.12 (`rglob(case_sensitive=…)` у check_odoo); CI закріплений на 3.12.
- Шляхи з кирилицею й спецсимволами: diff читається з `core.quotePath=false`, лапки git розбираються.
- Тести самого шлюзу — `tools/sec/test_gate.py` (синтетичні git-репо), ганяються в job `acl`.
- База diff (`tools/sec/base_sha.sh`):
  - на PR checkout бере merge-коміт `refs/pull/N/merge` (PR поверх свіжої базової гілки); якщо другий
    батько HEAD = голова PR, база — **перший батько** merge-коміту (свіжа голова базової гілки), а не
    `pull_request.base.sha` (той застаріває, і diff від нього тягнув би в PR чужі злиті зміни);
  - інакше — переданий SHA (`base.sha` на PR, `before` на push), якщо такий коміт є в історії;
  - якщо його немає (нова гілка, force-push) — merge-base з базовою гілкою, а коли він збігається з
    HEAD або його немає — `HEAD^`.

Actions зафіксовані за SHA коміту. Оновлення версій — окремим PR (він сам отримає needs-human).

## Винятки
- semgrep: `# nosemgrep: <id> -- причина` на тому ж рядку; причина — непорожній текст (не пробіли й не крапка).
- sudo у публічному маршруті: `# sudo-ok: причина` на тому ж або попередньому рядку.
- ACL / record rule: рядок `<xml id> -- причина` у `.security-exceptions.txt` у корені репо.
Виняток без причини валить check_odoo. Будь-який новий виняток дає needs-human.

## Повний аудит (щотижнево)
`python3 tools/sec/check_odoo.py .` без `--diff` — показує все, зокрема старий код.
Стан 19.0 на 23.11.2026: 7 спрацювань, усі — `sudo()` у публічних вебхуках/фідах
(mono_acquiring, marketplace_base, telegram_bot_m2o, payment_liqpay).
Стан 19.0 на 01.12.2026 (1139ba2): 6 спрацювань — 4 у mono_acquiring, marketplace_base, payment_liqpay
і 2 нові після перевірки маршрутів без auth: `l10n_ua_website_sale_documents/controllers/main.py`
(`print_saleorder`, рядки 18 і 23) — перевизначення `@http.route()` з website_sale, де auth='public',
у тілі `sale.order.sudo()` і `ir.actions.report.sudo()`. Їх розбираємо окремими PR:
виправлення або виняток із причиною. PR сюди їх не валять, бо CI дивиться лише на зміни.

## Чесні обмеження
- **Адмін-обхід.** Окремого bot-акаунта немає (рішення Святослава, 23.11.2026): агенти працюють через
  `gh` з акаунтом власника, який є адміном репо. Тому branch protection, обов'язкові перевірки та
  CODEOWNERS технічно можна обійти (`gh pr merge --admin`, зняття мітки). Правило «червоний шлюз або
  needs-human = не мержимо» тримається на `merge_policy.md` і щотижневому аудиті Олега
  (журнал merge vs. статус перевірок), а не на налаштуваннях GitHub.
- **Шлюз і зміни в ньому.** На `pull_request` GitHub бере `security.yml` з версії PR. Мітку на такий PR
  ставить сторож `needs-human-guard.yml` (версія з бази), а скрипти needs-human беруться з бази. Але
  gitleaks/semgrep/acl ганяють `tools/sec/` і `.semgrep/` з PR — PR, що послаблює правила, отримає там
  зелений статус; його зупиняє лише мітка needs-human і людський огляд (зміна `.github/`/`tools/sec/` за
  merge_policy — RED, мержить Святослав). Без обов'язкових перевірок у branch protection видалений job
  дає зелений статус.
- `sudo()` поза публічними маршрутами CI не ловить (забагато хибних спрацювань) — лишається на огляді.
  Зокрема, `sudo()` у допоміжному методі (моделі чи контролера), який викликають із публічного маршруту,
  не ловиться: AST дивиться лише тіло самого маршруту.
- Перевизначення маршруту без декоратора ловиться за ознаками з одного файлу: базовий клас імпортовано
  з модуля, у шляху якого є `controllers` (абсолютний імпорт, `from odoo.addons.x import controllers`
  + `controllers.main.Y`, відносний імпорт — розгортається від теки файлу), або це контролер того ж
  файлу. Не ловиться: реекспорт бази через `__init__` модуля без `controllers` у шляху,
  `from … import *`, `getattr`/динамічний клас, клас не на верхньому рівні файлу (напр. в `if`),
  контролер поза текою `controllers/`, імпортований відносно (`from .web import Base` у `models/`),
  і метод батька-маршруту, що починається з `_` (такі пропускаємо, щоб не валити `_prepare_…`).
- Видалене `ir.rule` цілком (запис або файл) check_odoo не ловить — у HEAD нічого перевіряти; це ловить
  лише needs-human (XML з `ir.rule`). `ir.rule`, створене з CSV чи Python, needs-human за вмістом не бачить —
  лише якщо файл у `security/`.
- needs-human лише ставить мітку, мерж технічно не блокує (див. «Адмін-обхід»); рішення про branch
  protection / перевірку мітки перед auto-merge — за Святославом.
- Prompt-injection у тексті issues/PR CI не зупиняє. Захист — шлюз запуску на боксі (trust_gate у
  `m2o_testdb.sh`), вузькі права агентів, окремі користувачі ОС.
- PR із форку має токен лише на читання: мітку needs-human поставити не вийде, тоді ця перевірка червона.
