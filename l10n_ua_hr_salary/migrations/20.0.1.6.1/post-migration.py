"""Параметри на 2027 рік (#824).

Запис 2027 року (`psp_params_2027_01`) створює оновлення модуля: новий xmlid
під noupdate теж завантажується. Тут лише закриваємо спільний запис 2026 року
(date_to = 31.12.2026): noupdate не дає даним модуля змінити наявний запис.
Підбір і так бере найсвіжіший період, але відкритий 2026 рік у списку
параметрів вводить в оману. Закритий користувачем іншою датою запис не чіпаємо.
"""
import logging
from datetime import date

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    record = env.ref('l10n_ua_hr_salary.psp_params_2026_01', raise_if_not_found=False)
    if record and not record.date_to:
        record.date_to = date(2026, 12, 31)
        _logger.info('l10n_ua_hr_salary 20.0.1.6.1: закрито 2026 рік у спільних параметрах')
