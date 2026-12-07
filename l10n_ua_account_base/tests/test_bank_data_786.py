"""#786: А-Банк і Креді Агріколь у довіднику банків + прив'язка xml-id
до банку, якого користувач уже додав вручну (UNIQUE(mfo))."""

import importlib.util
import os

from odoo.tests import TransactionCase, tagged
from odoo.tools.convert import convert_file

MODULE = 'l10n_ua_account_base'
NEW_BANKS = {'bank_abank': '307770', 'bank_credit_agricole': '300614'}


def _load_migration():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                        'migrations', '20.0.1.5.1', 'pre-migration.py')
    spec = importlib.util.spec_from_file_location('l10n_ua_ab_mig_20_0_1_5_1', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@tagged('post_install', '-at_install')
class TestBankData786(TransactionCase):

    def _imd(self, name):
        return self.env['ir.model.data'].search(
            [('module', '=', MODULE), ('name', '=', name)])

    def _banks(self, mfo):
        return self.env['l10n_ua.bank'].with_context(active_test=False).search(
            [('mfo', '=', mfo)])

    def _reload_data(self):
        convert_file(self.env, MODULE, 'data/l10n_ua_bank_data.xml', {},
                     mode='update', noupdate=True)
        self.env.invalidate_all()

    def test_clean_install(self):
        for name, mfo in NEW_BANKS.items():
            bank = self.env.ref(f'{MODULE}.{name}')
            self.assertEqual(bank.mfo, mfo)
            self.assertTrue(bank.name)
            self.assertEqual(len(self._banks(mfo)), 1)

    def test_migration_banks_match_data(self):
        self.assertEqual(_load_migration().BANKS, NEW_BANKS)

    def _make_manual(self):
        """Перетворити банки з даних на «додані вручну»: без xml-id,
        з назвою користувача, Креді Агріколь — архівний."""
        abank = self.env.ref(f'{MODULE}.bank_abank')
        ca = self.env.ref(f'{MODULE}.bank_credit_agricole')
        (self._imd('bank_abank') | self._imd('bank_credit_agricole')).unlink()
        abank.name = 'Мій А-Банк (вручну)'
        ca.write({'name': 'КА вручну', 'active': False})
        self.env.flush_all()
        self.env.invalidate_all()
        return abank, ca

    def test_manual_bank_bound_not_changed(self):
        abank, ca = self._make_manual()
        _load_migration().migrate(self.env.cr, '20.0.1.5.0')
        self.env.invalidate_all()

        for rec, name in ((abank, 'bank_abank'), (ca, 'bank_credit_agricole')):
            imd = self._imd(name)
            self.assertEqual(len(imd), 1)
            self.assertEqual(imd.res_id, rec.id)
            self.assertEqual(imd.model, 'l10n_ua.bank')
            self.assertTrue(imd.noupdate)
            self.assertEqual(self.env.ref(f'{MODULE}.{name}'), rec)

        # Завантаження даних після міграції — без дублів і без перетирання.
        self._reload_data()
        self.assertEqual(self._banks('307770'), abank)
        self.assertEqual(self._banks('300614'), ca)
        self.assertEqual(abank.name, 'Мій А-Банк (вручну)')
        self.assertEqual(ca.name, 'КА вручну')
        self.assertFalse(ca.active)

        # Повторна міграція й повторне завантаження — без змін.
        _load_migration().migrate(self.env.cr, '20.0.1.5.1')
        self._reload_data()
        self.assertEqual(len(self._imd('bank_abank')), 1)
        self.assertEqual(len(self._imd('bank_credit_agricole')), 1)
        self.assertEqual(self._banks('307770'), abank)
        self.assertEqual(abank.name, 'Мій А-Банк (вручну)')

    def test_migration_noop_when_xmlid_exists_or_no_bank(self):
        mig = _load_migration()
        abank = self.env.ref(f'{MODULE}.bank_abank')
        before = self._imd('bank_abank').read(['res_id', 'noupdate'])
        mig.migrate(self.env.cr, '20.0.1.5.0')
        self.assertEqual(self._imd('bank_abank').read(['res_id', 'noupdate']), before)
        self.assertEqual(self._banks('307770'), abank)

        # Банку з таким МФО немає взагалі — xml-id не створюється.
        ca = self.env.ref(f'{MODULE}.bank_credit_agricole')
        self._imd('bank_credit_agricole').unlink()
        ca.unlink()
        self.env.flush_all()
        mig.migrate(self.env.cr, '20.0.1.5.0')
        self.assertFalse(self._imd('bank_credit_agricole'))

    def test_migration_skipped_on_install(self):
        self._make_manual()
        _load_migration().migrate(self.env.cr, None)
        self.assertFalse(self._imd('bank_abank'))
