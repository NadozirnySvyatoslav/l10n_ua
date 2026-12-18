"""19.0.3.0.1: шаблон тексту для договорів, створених до 19.0.3.0.0.

Поле template_id з'явилося у 19.0.3.0.0, але під час того оновлення його не
заповнило: обчислення стояло в черзі раніше, ніж міграція прив'язала шаблони до
типів. Перераховуємо лише договори без шаблону й без згенерованого тексту.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    agreements = env['l10n_ua.agreement'].with_context(active_test=False).search([
        ('template_id', '=', False),
    ]).filtered(lambda a: not a.content)
    agreements._compute_template_id()
