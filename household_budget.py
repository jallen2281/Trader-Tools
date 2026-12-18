"""The monthly budget: what comes in, what is already spoken for, and what that leaves for
the cards.

The payoff planner answers "if I pay $X a month, when am I done?". It cannot say whether $X
exists. A household can hold a tidy payoff plan while its cards grow every month, because
nothing compared the plan to the money. This module is that comparison:

    take-home - bills - everyday spending = what is left for the cards

and the answer is allowed to be negative. When it is, the plan reports how far short the
month is rather than simulating a payment nobody can make.

Pure functions over plain dicts and tuples, so it is testable without a database.
"""
from datetime import date

import debt_planner
import recurring_detector

# The lines a person can actually steer, each made of the ledger categories behind it.
# 'other' is the catch-all and stays last: a category nobody listed still has to be counted
# somewhere, or the plan would quietly leave money out.
EVERYDAY_GROUPS = (
    ('household', 'Groceries, household and shopping'),
    ('food', 'Eating out and food'),
    ('vehicles', 'Fuel and vehicles'),
    ('farm', 'Farm'),
    ('business', 'Business'),
    ('home', 'Entertainment and home upkeep'),
    ('other', 'Everything else'),
)
GROUP_KEYS = tuple(k for k, _ in EVERYDAY_GROUPS)

_GROUP_OF = {'personal': 'household', 'food': 'food', 'transportation': 'vehicles',
             'entertainment': 'home', 'housing': 'home'}

# Obligations rather than choices. These belong to the bills side of the plan, so ledger
# rows in them are checked against the bill list instead of against an everyday target.
FIXED_CATEGORIES = {'debt', 'taxes', 'insurance', 'utilities', 'education', 'savings'}

# What it costs to owe the money. The plan charges card interest from the balances, so
# these rows must not also be counted as a bill somebody forgot to declare.
_CARRYING_WORDS = ('interest charge', 'purchase interest', 'late fee', 'balance transfer')

# How far a charge may sit from a bill's amount and still be taken as that bill.
BILL_AMOUNT_LOW, BILL_AMOUNT_HIGH = 0.5, 1.5

# Payoff horizons worth quoting a required payment for.
HORIZONS = (24, 36, 60)


def group_for(category):
    """The everyday line a ledger category belongs to, or None for an obligation."""
    c = (category or 'other').lower()
    if c in FIXED_CATEGORIES:
        return None
    if c.startswith('farm_'):
        return 'farm'
    if c.startswith('biz_'):
        return 'business'
    return _GROUP_OF.get(c, 'other')


def is_carrying_cost(text):
    t = (text or '').lower()
    return any(w in t for w in _CARRYING_WORDS)


def _bill_keys(bill):
    return [k for k in (recurring_detector.merchant_key(bill.get('payee')),
                        recurring_detector.merchant_key(bill.get('name'))) if k]


def _same_merchant(merchant, bill):
    k = recurring_detector.merchant_key(merchant)
    if not k:
        return False
    return any(b == k or b.split()[0] == k.split()[0] for b in _bill_keys(bill))


def is_bill_charge(merchant, amount, bills):
    """Whether an everyday-category row is really one of the declared bills.

    Name AND size. The name alone is not enough: 'Microsoft' is a $2.11 subscription and
    also a shop that sells laptops, and swallowing the laptop as "already a bill" would hide
    it from the only place it could be noticed. A miss leaves a real bill showing as
    spending, which someone can see; a false match hides spending, which nobody can.

    Callers must leave card-payment bills out of `bills`. "Costco Visa" shares a first word
    with every trip to Costco.
    """
    amt = float(amount or 0)
    for b in bills:
        size = float(b.get('amount') or 0)
        if size <= 0 or not _same_merchant(merchant, b):
            continue
        if size * BILL_AMOUNT_LOW <= abs(amt) <= size * BILL_AMOUNT_HIGH:
            return True
    return False


def is_declared(merchant, amount, bills):
    """Whether an obligation in the ledger is covered by some declared bill.

    Looser than is_bill_charge on purpose. An electric bill swings with the season, so the
    name settles it; and "Arizona State University" $515.00 is the bill entered as "ASU
    STUDENT ACCOUNTS" $515.00, so the same amount to the dollar settles it too. Getting this
    wrong counts a bill twice.
    """
    amt = float(amount or 0)
    for b in bills:
        size = float(b.get('amount') or 0)
        if _same_merchant(merchant, b) or (size > 0 and abs(size - amt) <= size * 0.01):
            return True
    return False


def split_everyday(rows, bills):
    """{group: total} for rows of (merchant, category, amount, is_debt_payment)."""
    out = {}
    for merchant, category, amount, pays_debt in rows:
        g = group_for(category)
        if g is None or pays_debt or is_carrying_cost(merchant):
            continue
        if is_bill_charge(merchant, amount, bills):
            continue
        out[g] = out.get(g, 0.0) + float(amount or 0)
    return {g: round(v, 2) for g, v in out.items()}


def undeclared_costs(rows, bills):
    """Obligations the ledger keeps showing that no bill declares.

    `rows` are (month, merchant, category, amount, is_debt_payment). Seen in two different
    months is the bar: one is an event, two is a commitment. Each is averaged over the
    months it appeared in, so a loan that started last month is not diluted by the months
    before it existed.
    """
    seen = {}
    for month, merchant, category, amount, pays_debt in rows:
        amt = float(amount or 0)
        if group_for(category) is not None or pays_debt or amt <= 0:
            continue
        if is_carrying_cost(merchant) or is_declared(merchant, amt, bills):
            continue
        k = recurring_detector.merchant_key(merchant)
        if not k:
            continue
        e = seen.setdefault(k, {'label': merchant, 'months': set(), 'total': 0.0})
        e['months'].add(month)
        e['total'] += amt
    out = [{'label': e['label'], 'monthly': round(e['total'] / len(e['months']), 2),
            'months_seen': len(e['months'])}
           for e in seen.values() if len(e['months']) >= 2]
    out.sort(key=lambda r: -r['monthly'])
    return out


def measured_pay(deposits, periods_per_year, window_days):
    """Monthly take-home from the paychecks that landed, or None when they cannot say.

    What arrived beats an estimate of it, but only if the count is right. A missed deposit
    or a payday filed as something else would make the average of the rest look fine while
    the yearly total is wrong, so the count has to match the schedule first.
    """
    amounts = [float(a or 0) for a in deposits if float(a or 0) > 0]
    expected = periods_per_year * window_days / 365.0
    if len(amounts) < 3 or abs(len(amounts) - expected) > 1.5:
        return None
    return round(sum(amounts) / len(amounts) * periods_per_year / 12.0, 2)


def group_status(target, actual, elapsed):
    """'over' | 'ahead' | 'ok' | None (no target). `elapsed` is the share of month gone."""
    if target is None:
        return None
    if actual > target + 0.005:
        return 'over'
    if elapsed < 1 and actual > target * elapsed * 1.1:
        return 'ahead'
    return 'ok'


def _payment_for(cards, months, start):
    """The flat monthly total that clears `cards` within `months`, to the next $5."""
    mins = sum(float(c.get('min_payment') or 0) for c in cards)

    def clears(total):
        s = debt_planner.simulate(cards, total - mins, 'avalanche', start=start,
                                  max_months=months)
        return s['months'] is not None

    if clears(mins):
        return round(mins, 2)
    lo, hi = mins, mins + sum(float(c.get('balance') or 0) for c in cards) * 1.1
    while hi - lo > 5:
        mid = (lo + hi) / 2.0
        if clears(mid):
            hi = mid
        else:
            lo = mid
    return float(int(hi / 5.0) * 5 + 5)


def payoff(cards, budget, start=None):
    """What paying `budget` a month in total does to these cards."""
    start = start or date.today()
    cards = [c for c in cards if float(c.get('balance') or 0) > 0]
    if not cards:
        return None
    mins = round(sum(float(c.get('min_payment') or 0) for c in cards), 2)
    out = {'budget': round(budget, 2), 'minimums': mins, 'months': None,
           'debt_free_on': None, 'total_interest': None, 'promo_expiries': [],
           'short_of_minimums': round(max(mins - budget, 0.0), 2)}
    if budget <= 0 or budget < mins - 0.005:
        # No date. The planner never pays less than the minimums, so asking it would
        # describe a payment this budget cannot make.
        out['status'] = 'short'
    else:
        s = debt_planner.simulate(cards, budget - mins, 'avalanche', start=start)
        out['status'] = 'clears' if s['months'] is not None else 'never'
        out.update(months=s['months'], debt_free_on=s['debt_free_on'],
                   total_interest=s['total_interest'] if s['months'] is not None else None,
                   promo_expiries=s['promo_expiries'])
    out['required'] = []
    for m in HORIZONS:
        pay = _payment_for(cards, m, start)
        out['required'].append({'months': m, 'payment': pay,
                                'change_needed': round(max(pay - budget, 0.0), 2)})
    return out


def build(income, bills_monthly, undeclared_monthly, everyday, cards, card_interest,
          adjust=0.0, start=None):
    """The plan itself. `everyday` is the planned figure: targets, or averages without them."""
    left = round(income - bills_monthly - undeclared_monthly - everyday + adjust, 2)
    change = round(card_interest - left, 2)
    return {
        'left_for_cards': left,
        'card_interest': round(card_interest, 2),
        # Positive means the cards grow by this much a month even if the plan is followed.
        'projected_card_change': change,
        # Everyday spending at which the cards stop growing. Can be negative, and that is
        # worth knowing: it means no amount of grocery discipline closes the gap alone.
        'everyday_to_hold': round(everyday - change, 2),
        'payoff': payoff(cards, left, start),
    }
