from dateutil.relativedelta import relativedelta

# Colours of the harvest years / cost components, oldest first
PALETTE = ['#B7791F', '#2F855A', '#2B6CB0', '#805AD5', '#C05621']


def fmt(value, digits=0):
    """1234567.8 → «1 234 568» (non-breaking thin spaces, decimal comma)."""
    text = f'{value or 0.0:,.{digits}f}'
    return text.replace(',', '\u202f').replace('.', ',')


def month_of(date, today):
    """(first day, last day) of the month of the date, not later than today."""
    first = date.replace(day=1)
    last = first + relativedelta(months=1, days=-1)
    return first, max(first, min(last, today))
