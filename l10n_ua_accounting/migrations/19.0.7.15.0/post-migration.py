"""Closings made before `lock_date_set` existed (#643).

Reversing a closing now puts the lock date back only when the closing set it,
and refuses when a lock date set by hand covers the period. Until now the
closing was taken to have set it whenever it locked the period, so the closed
ones that did are marked: without the mark none of them could be reversed.

A closing made while a lock date already covered the period did not set it.
Odoo moved its entries to the day after that lock, so an entry dated later
than the period end tells such a closing, and it is left unmarked.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE l10n_ua_period_closing c
           SET lock_date_set = TRUE
         WHERE state = 'closed'
           AND lock_period
           AND lock_date_set IS NOT TRUE
           AND NOT EXISTS (
               SELECT 1
                 FROM account_move m
                 JOIN l10n_ua_tax_period p ON p.id = c.period_id
                WHERE m.id IN (c.closing_move_id, c.retained_move_id)
                  AND m.date > p.date_end)
    """)
    _logger.info('Period closings marked as having set the lock date: %s', cr.rowcount)
