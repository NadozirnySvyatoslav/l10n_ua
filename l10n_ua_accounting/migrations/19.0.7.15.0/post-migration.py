"""Closings made before `lock_date_set` existed (#643).

Reversing a closing now puts the lock date back only when the closing set it,
and refuses when a lock date set by hand covers the period. Until now the
closing was taken to have set it whenever it locked the period, so the closed
ones that did are marked: without the mark none of them could be reversed.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE l10n_ua_period_closing
           SET lock_date_set = TRUE
         WHERE state = 'closed'
           AND lock_period
           AND lock_date_set IS NOT TRUE
    """)
    _logger.info('Period closings marked as having set the lock date: %s', cr.rowcount)
