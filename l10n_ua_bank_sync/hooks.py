"""Install-time fixups that a data file cannot express."""

MODULE = 'l10n_ua_bank_sync'


def reload_module_terms(env):
    """Перезавантажити переклади модуля, перетираючи наявні значення.

    Підпис кореня застосунку змінився між релізами: «Банк UA» → «Банк».
    Ключ мови для `menu_ua_bank_root` у базі вже є, а імпортер зливає
    значення як `t.value || m.name` — наявне перемагає, якщо сервер
    запущено без прапорця i18n-overwrite. Тому після встановлення та після
    оновлення версії ми свідомо перечитуємо файли перекладу цього модуля з
    overwrite: єдиним джерелом правди лишається `i18n/uk_UA.po`.

    Той самий підхід, що в `l10n_ua_accounting.hooks` (див. #276); спільного
    хелпера немає навмисно — `l10n_ua_accounting` залежить від цього модуля,
    тож імпорт у зворотний бік неможливий.
    """
    langs = [
        code
        for code, _name in env['res.lang'].get_installed()
        if code != 'en_US'
    ]
    if not langs:
        return
    env['ir.module.module']._load_module_terms([MODULE], langs, overwrite=True)


def create_default_counterpart_rules(env):
    """Правило «Комісія банку» → рахунок 92 для кожної української компанії.

    Створюється один раз: якщо в компанії вже є модель звірки з такою назвою,
    нічого не робимо (людина могла змінити рахунок чи умови).
    """
    Rule = env['account.reconcile.model'].with_context(active_test=False)
    Account = env['account.account']
    for company in env['res.company'].search([]):
        if company.account_fiscal_country_id.code != 'UA':
            continue
        if Rule.search_count([('company_id', '=', company.id),
                              ('name', '=', 'Комісія банку')]):
            continue
        account = Account.with_company(company).search([
            ('company_ids', 'in', company.root_id.id),
            ('code', '=like', '92%'),
            ('account_type', 'in', ('expense', 'expense_other')),
        ], order='code', limit=1)
        if not account:
            continue
        Rule.with_company(company).create({
            'name': 'Комісія банку',
            'company_id': company.id,
            'rule_type': 'reco_model',
            'l10n_ua_match_direction': 'out',
            'match_label': 'contains',
            'match_label_param': 'коміс',
            'line_ids': [(0, 0, {'account_id': account.id, 'label': 'Комісія банку'})],
        })


def post_init_hook(env):
    reload_module_terms(env)
    create_default_counterpart_rules(env)
