"""Файли платіжок для клієнт-банків: iBank2UA, iFOBS XML, CORPEX TXT."""
import base64
import datetime

from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from ..models import payment_formats
from .test_payment_registry import _iban

ROW = {
    'number': '0007-1', 'date': datetime.date(2026, 12, 16), 'amount': 1200.5,
    'purpose': 'Оплата за товари згідно рахунку № 15 від 02.12.2026, у т.ч. ПДВ 20% 200,08 грн',
    'vat_amount': 200.08, 'payer_name': 'ТОВ «Платник»', 'payer_code': '33344455',
    'payer_iban': _iban(380805, 26001), 'name': 'ТОВ «Постачальник»', 'code': '12345678',
    'iban': _iban(300346, 26002),
}


@tagged('post_install', '-at_install')
class TestPaymentFormats(TransactionCase):

    def test_ibank2(self):
        text = payment_formats.render_ibank2([ROW, dict(ROW, number='0007-2')]).decode('cp1251')
        lines = text.split('\r\n')
        self.assertEqual(lines[:2], ['Content-Type=doc/ua_payment', ''])
        self.assertIn('DATE_DOC=16.12.2026', lines)
        self.assertIn('AMOUNT=1200.50', lines)
        self.assertIn('CLN_OKPO=33344455', lines)
        self.assertIn('RCPT_OKPO=12345678', lines)
        self.assertIn('RCPT_ACCOUNT=%s' % ROW['iban'], lines)
        self.assertIn('PAYMENT_DETAILS=%s' % ROW['purpose'], lines)
        # Документи розділено порожнім рядком.
        self.assertEqual(text.count('DATE_DOC='), 2)
        self.assertIn('\r\n\r\nDATE_DOC=', text)

    def test_ibank2_cuts_name_to_40(self):
        text = payment_formats.render_ibank2([dict(ROW, name='Я' * 60)]).decode('cp1251')
        self.assertIn('RCPT_NAME=%s\r\n' % ('Я' * 40), text)

    def test_ifobs_xml(self):
        data = payment_formats.render_ifobs_xml([ROW, dict(ROW, code='123456789')])
        self.assertTrue(data.startswith(b"<?xml version='1.0' encoding='windows-1251'?>"))
        rows = etree.fromstring(data).findall('ROW')
        self.assertEqual(len(rows), 2)
        first = rows[0].attrib
        self.assertEqual(first['AMOUNT'], '120050')  # копійки
        self.assertEqual(first['DOCUMENTDATE'], '20261216')
        self.assertEqual(first['IBAN'], ROW['payer_iban'])
        self.assertEqual(first['CORRIBAN'], ROW['iban'])
        self.assertEqual(first['CORRSNAME'], 'ТОВ «Постачальник»')
        self.assertNotIn('CORRCLIENTTYPE', first)
        self.assertEqual(rows[1].get('CORRCLIENTTYPE'), '0')

    def test_corpex_txt(self):
        text = payment_formats.render_corpex_txt([ROW]).decode('cp1251')
        fields = text.rstrip('\r\n').split('|')
        self.assertEqual(len(fields), 59)
        self.assertEqual(fields[:5], ['1', ROW['payer_iban'], '0007-1', '16.12.2026', '1200.50'])
        self.assertEqual(fields[6], 'В т. ч. ПДВ 200.08 грн.')
        self.assertEqual(fields[7], ROW['iban'])
        self.assertEqual(fields[10:14], ['ТОВ «Постачальник»', '804', 'USRC', '12345678'])
        self.assertEqual((fields[27], fields[43]), ('0', '0'))
        no_vat = payment_formats.render_corpex_txt(
            [dict(ROW, vat_amount=0, code='1234567890', purpose='a|b')]).decode('cp1251')
        fields = no_vat.split('|')
        self.assertEqual(fields[5], 'a/b')
        self.assertEqual(fields[6], 'Без ПДВ')
        self.assertEqual(fields[12], 'RNRCT')

    def test_format_by_payer_bank(self):
        self.assertEqual(payment_formats.format_for_iban(_iban(380805, 1)), 'ibank2')
        self.assertEqual(payment_formats.format_for_iban(_iban(351005, 1)), 'ibank2')
        self.assertEqual(payment_formats.format_for_iban(_iban(322313, 1)), 'ifobs_xml')
        self.assertEqual(payment_formats.format_for_iban(_iban(300614, 1)), 'corpex_txt')
        self.assertIsNone(payment_formats.format_for_iban(_iban(300465, 1)))

    def test_payment_order_file(self):
        company = self.env.company
        company.company_registry = '33344455'
        account = self.env['res.partner.bank'].create({
            'acc_number': _iban(300614, 26003), 'partner_id': company.partner_id.id})
        order = self.env['l10n_ua.bank.payment'].create({
            'payer_account_id': account.id,
            'line_ids': [Command.create({
                'recipient_name': ROW['name'], 'recipient_edrpou': ROW['code'],
                'recipient_iban': ROW['iban'], 'amount': 10, 'purpose': 'Оплата послуг'})],
        })
        self.assertEqual(order.file_format, 'corpex_txt')
        order.action_generate_file()
        self.assertTrue(order.file_name.endswith('.txt'))
        content = base64.b64decode(order.file_data).decode('cp1251')
        self.assertTrue(content.startswith('1|%s|' % clean(account.acc_number)))
        order.file_format = 'ibank2'
        order.action_generate_file()
        self.assertTrue(base64.b64decode(order.file_data).startswith(b'Content-Type=doc/ua_payment'))
        company.company_registry = False
        company.vat = False
        with self.assertRaisesRegex(UserError, 'ЄДРПОУ компанії'):
            order.action_generate_file()


def clean(value):
    return value.replace(' ', '')
