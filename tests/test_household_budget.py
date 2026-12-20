"""The monthly budget: is there any money behind the payoff plan?

The traps here are all about counting one dollar twice or not at all. Costco is a shop and a
credit card. A card's payment bill is not a cost, because the purchases behind it already
are. A loan nobody entered as a bill is missing from any budget built on bills alone. And a
plan that cannot cover the minimums must say so instead of simulating a payment that the
household does not have.
"""
import os
import sys
import tempfile
from datetime import date, timedelta

TMP = tempfile.mkdtemp(prefix='hbud_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'h.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
sys.path.insert(0, os.getcwd())

import household_budget as H  # noqa: E402
import app as A  # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


print('\n--- every category lands on one side of the plan ---')
placed = {cat: H.group_for(cat) for cat in A.BUDGET_CATEGORIES - A.NON_SPEND_CATEGORIES}
lost = [cat for cat, g in placed.items()
        if not (g in H.GROUP_KEYS or (g is None and cat in H.FIXED_CATEGORIES))]
check('no category is left out', not lost, lost)
check('farm lines are farm', H.group_for('farm_feed') == 'farm')
check('a category nobody listed is still counted', H.group_for('healthcare') == 'other')
check('and so is a row with none', H.group_for(None) == 'other')

print('\n--- a bill is matched by name and size ---')
BILLS = [{'name': 'Netflix', 'payee': 'Netflix', 'amount': 26.99},
         {'name': 'Microsoft', 'payee': 'Microsoft', 'amount': 2.11},
         {'name': 'ASU STUDENT ACCOUNTSTEMPE', 'payee': None, 'amount': 515.0},
         {'name': 'Electric', 'payee': 'DTE Energy', 'amount': 422.0}]
check('the subscription is a bill', H.is_bill_charge('Netflix', 27.5, BILLS))
check('a laptop from the same company is not', not H.is_bill_charge('Microsoft', 1299.0, BILLS))
GOOGLE = [{'name': 'Google Fi', 'payee': 'Google Fi', 'amount': 168.0, 'monthly': 168.0},
          {'name': 'Google One', 'payee': 'Google One', 'amount': 19.99, 'monthly': 19.99}]
check('two bills from one company each claim their own',
      H.is_bill_charge('Google Fi', 168.66, GOOGLE) and H.is_bill_charge('Google One', 19.99, GOOGLE))
check('and not a charge the size of the other',
      not H.is_bill_charge('Google One', 99.09, GOOGLE)
      and not H.is_bill_charge('Google Fi', 19.99, GOOGLE))
YEARLY = [{'name': 'Google One', 'payee': None, 'amount': 99.09, 'monthly': 8.26}]
check('a yearly bill claims its monthly share', H.is_bill_charge('Google One', 8.26, YEARLY))
check('and the whole charge, but nothing in between',
      H.is_bill_charge('Google One', 99.09, YEARLY)
      and not H.is_bill_charge('Google One', 30.0, YEARLY))
ev = H.split_everyday([('Netflix', 'entertainment', 26.99, False),
                       ('Microsoft', 'personal', 1299.0, False),
                       ('Meijer', 'personal', 100.0, False),
                       ('Meijer', 'personal', -20.0, False),
                       ('UWM', 'housing', 3103.88, True),
                       ('Interest Charge on Purchases', 'other', 800.0, False),
                       ('DTE Energy', 'utilities', 300.0, False)], BILLS)
check('everyday is what is left, refunds netted', ev == {'household': 1379.0}, ev)

print('\n--- an obligation with no bill is found, and a billed one is not found twice ---')
M1, M2, M3 = date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)
und = H.undeclared_costs([
    (M2, 'BREAD DISB DB', 'debt', 227.14, False), (M3, 'BREAD DISB DB', 'debt', 227.14, False),
    (M1, 'Arizona State University', 'education', 515.0, False),
    (M2, 'Arizona State University', 'education', 515.0, False),
    (M1, 'DTE Energy', 'utilities', 521.0, False), (M2, 'DTE Energy', 'utilities', 209.0, False),
    (M1, 'Interest Charge on Purchases', 'debt', 655.0, False),
    (M2, 'Interest Charge on Purchases', 'debt', 789.0, False),
    (M1, 'LATE FEE', 'debt', 29.0, False), (M2, 'LATE FEE', 'debt', 40.0, False),
    (M1, 'Community Choice', 'debt', 650.0, True), (M2, 'Community Choice', 'debt', 650.0, True),
    (M1, 'State Treasury', 'taxes', 90.0, False)], BILLS)
check('only the undeclared loan is reported',
      [(u['label'], u['monthly']) for u in und] == [('BREAD DISB DB', 227.14)], und)

print('\n--- pay is measured only when the count of paychecks is right ---')
check('seven biweekly checks in 92 days',
      H.measured_pay([2800.0] * 7, 26, 92) == round(2800 * 26 / 12.0, 2))
check('missing checks fall back instead of averaging past them',
      H.measured_pay([2800.0] * 4, 26, 92) is None)
check('no deposits, no measurement', H.measured_pay([], 26, 92) is None)

print('\n--- pace ---')
check('over is over', H.group_status(100, 101, 0.5) == 'over')
check('most of it gone early is ahead', H.group_status(100, 80, 0.5) == 'ahead')
check('on pace is ok', H.group_status(100, 50, 0.5) == 'ok')
check('a finished month is never ahead', H.group_status(100, 99, 1.0) == 'ok')
check('no target, no verdict', H.group_status(None, 500, 0.5) is None)

print('\n--- the payoff is only dated when the money exists ---')
START = date(2027, 1, 1)
CARDS = [{'id': 1, 'name': 'A', 'balance': 10000.0, 'apr': 24.0, 'min_payment': 300.0}]
p = H.payoff(CARDS, -50.0, START)
check('a negative budget is short', p['status'] == 'short' and p['months'] is None, p)
check('by the minimums plus the hole', p['short_of_minimums'] == 350.0, p)
p = H.payoff(CARDS, 299.0, START)
check('a dollar under the minimums is short too', p['status'] == 'short', p)
p = H.payoff(CARDS, 600.0, START)
check('enough money gives a date', p['status'] == 'clears' and p['months'] == 21, p)
need = {r['months']: r for r in p['required']}
level = A.debt_planner._level_payment(10000.0, 24.0, 24)
check('the 24-month payment is the level payment, to within $10',
      level <= need[24]['payment'] <= level + 10, (level, need[24]))
check('a budget above it has nothing to find', need[24]['change_needed'] == 0.0, need[24])
check('no balances, no payoff section', H.payoff([], 500.0) is None)
p = H.payoff([dict(CARDS[0], min_payment=100.0)], 150.0, START)
check('a payment under the interest never clears, and carries no interest total',
      p['status'] == 'never' and p['total_interest'] is None, p)

b = H.build(9889.0, 7236.0, 243.0, 3100.0, CARDS, 200.0, start=START)
check('the plan is the subtraction', b['left_for_cards'] == -690.0, b)
check('the cards grow by the shortfall and the interest', b['projected_card_change'] == 890.0, b)
held = H.build(9889.0, 7236.0, 243.0, b['everyday_to_hold'], CARDS, 200.0, start=START)
check('the hold-steady figure really holds them steady',
      held['projected_card_change'] == 0.0, held)

# ------------------------------------------------------------------ through the API
TODAY = date.today()
THIS = date(TODAY.year, TODAY.month, 1)
PREV = [A._add_month(THIS, -i) for i in (1, 2, 3)]


def buy(when, merchant, cat, amt, **kw):
    db.session.add(A.SpendTransaction(
        user_id=1, posted_at=when, description=merchant, merchant=merchant, category=cat,
        amount=amt, source='plaid', plaid_account_id='card', debt_id=1, **kw))


with app.app_context():
    db.drop_all()
    db.create_all()
    now = A.datetime.utcnow()
    for i in (1, 2):
        db.session.add(A.User(id=i, google_id='g%d' % i, email='u%d@x.com' % i, name='U%d' % i,
                              role='admin', privacy_consent_at=now,
                              privacy_consent_version=A.CONSENT_VERSION))
    db.session.flush()
    db.session.add_all([
        A.PlaidItem(id=1, user_id=1, item_id='it', access_token_enc=b'x', institution_name='B'),
        A.Debt(id=1, user_id=1, name='Costco Visa', type='credit_card', balance=5000,
               apr=24, min_payment=150),
        A.Debt(id=2, user_id=1, name='Store card', type='credit_card', balance=100,
               apr=20, min_payment=25),
        A.Debt(id=3, user_id=1, name='Truck', type='auto_loan', balance=20000, apr=8,
               min_payment=650),
        A.IncomeSource(id=1, user_id=1, name='Job', type='salary', annual_salary=60000,
                       pay_frequency='biweekly', active=True),
        A.IncomeSource(id=2, user_id=1, name='Commission', type='self_employed',
                       tax_form='1099', irregular=True, estimated_annual=12000,
                       est_tax_rate=25, active=True)])
    db.session.flush()
    db.session.add_all([
        A.PlaidAccount(user_id=1, item_id=1, account_id='card', name='Costco', type='credit',
                       linked_debt_id=1),
        A.RecurringBill(user_id=1, name='Costco Visa', payee='Citi', amount=100,
                        frequency='monthly', category='debt', linked_debt_id=1),
        A.RecurringBill(user_id=1, name='Truck', payee='Community Choice', amount=650,
                        frequency='monthly', category='transportation', linked_debt_id=3),
        A.RecurringBill(user_id=1, name='Property tax', amount=1200, frequency='annual',
                        category='taxes'),
        A.RecurringBill(user_id=1, name='Tires', payee='Tire shop', amount=900,
                        frequency='one_time', category='transportation')])
    for k in range(7):
        db.session.add(A.PlaidDeposit(
            user_id=1, external_id='p%d' % k, kind='income', income_source_id=1,
            posted_at=TODAY - timedelta(days=3 + 13 * k), amount=2000))
    # Paid for a year, marked as covering it, and on the bill list: one cost, not two.
    db.session.add(A.RecurringBill(user_id=1, name='Cloud plan', amount=600, frequency='annual',
                                   category='subscriptions'))
    buy(PREV[2], 'Cloud plan', 'subscriptions', 600, spread_months=12, spread_start=PREV[2])
    for m in PREV:
        buy(m, 'Costco', 'personal', 100)         # the same size as the Costco Visa bill
        buy(m, 'Costco', 'personal', 500)
        buy(m, 'Community Choice', 'debt', 650, to_debt_id=3)
        buy(m, 'BREAD DISB DB', 'debt', 227.14)
        buy(m, 'Interest Charge on Purchases', 'debt', 90)
    buy(PREV[0], 'Tire shop', 'transportation', 900)
    buy(PREV[1], 'Trailer World', 'personal', 18750)
    buy(THIS, 'Costco', 'personal', 250)
    db.session.add(A.PlaidDeposit(user_id=1, external_id='pay', kind='card_payment',
                                  plaid_account_id='card', posted_at=PREV[0], amount=3000))
    db.session.commit()


def client(uid):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess['_user_id'] = str(uid)
        sess['_fresh'] = True
    return c


def groups(d):
    return {x['key']: x for x in d['everyday']['groups']}


c = client(1)
URL = '/api/finance/household-budget'
d = c.get(URL).get_json()
g = groups(d)

print('\n--- income ---')
check('measured from the deposits', d['income']['total'] == round(2000 * 26 / 12.0, 2),
      d['income'])
check('the commission is shown but not spent', d['income']['irregular_monthly'] == 750.0,
      d['income'])

print('\n--- bills ---')
names = [r['name'] for r in d['bills']['rows']]
check("the card's own payment is not a cost", 'Costco Visa' not in names, names)
check('a yearly bill counts a twelfth', d['bills']['total'] == 800.0, d['bills'])
check('a one-time bill has no monthly share', 'Tires' not in names, names)
check('the undeclared loan is counted', d['bills']['undeclared_total'] == 227.14, d['bills'])

print('\n--- everyday ---')
check('Costco groceries are groceries, even at the size of the card bill',
      g['household']['average'] == 600.0, g['household'])
check('the trailer is left out of the average and said so',
      d['everyday']['excluded_oneoffs'] == 18750.0, d['everyday'])
check('a one-time bill is still spending when it happens',
      g['vehicles']['average'] == 300.0, g.get('vehicles'))
check('this month is this month', g['household']['actual'] == 250.0, g['household'])
check('with no targets the plan uses the averages',
      not d['everyday']['has_targets'] and d['everyday']['planned'] == 900.0, d['everyday'])
past = c.get(URL + '?month=' + PREV[1].strftime('%Y-%m')).get_json()
check('an earlier month shows that month, one-offs and all',
      past['everyday']['actual'] == 19350.0 and not past['current'] and past['elapsed'] == 1.0,
      past['everyday'])

print('\n--- what the cards did ---')
moved = {m['month']: m for m in d['cards']['months']}
check('everything charged less everything paid, interest included',
      moved[PREV[0].strftime('%Y-%m')]['change']
      == round(600 + 650 + 227.14 + 90 + 900 - 3000, 2), moved)
check('this month is marked unfinished', d['cards']['months'][-1]['so_far'] is True, moved)
check('a card with no feed is named, not silently missing',
      d['cards']['untracked'] == ['Store card'], d['cards'])

print('\n--- the plan ---')
want = round(4333.33 - 800 - 227.14 - 900, 2)
check('left for the cards', d['left_for_cards'] == want, (d['left_for_cards'], want))
check('interest is the cards only, not the truck',
      abs(d['card_interest'] - (5000 * .02 + 100 * .20 / 12)) < 0.011, d['card_interest'])
check('the payoff covers the cards only', d['payoff']['minimums'] == 175.0, d['payoff'])
tried = c.get(URL + '?adjust=-3000').get_json()
check('a change can be tried', tried['left_for_cards'] == round(want - 3000, 2),
      tried['left_for_cards'])
check('and can turn the answer', tried['payoff']['status'] == 'short', tried['payoff'])
check('trying it saves nothing', c.get(URL).get_json()['left_for_cards'] == want)
for bad in ('abc', 'nan', 'inf'):
    check('adjust=%s is refused' % bad, c.get(URL + '?adjust=' + bad).status_code == 400)

print('\n--- targets ---')
PUT = URL + '/targets'
r = c.put(PUT, json={'targets': {'household': 400, 'food': 150}})
check('targets save', r.status_code == 200
      and r.get_json()['targets'] == {'household': 400.0, 'food': 150.0}, r.get_json())
d = c.get(URL).get_json()
g = groups(d)
check('a target replaces the average, a line without one keeps it',
      d['everyday']['planned'] == 400 + 150 + 300, d['everyday'])
check('a target shows even with nothing spent', g['food']['target'] == 150.0, g.get('food'))
check('and frees that money for the cards',
      d['left_for_cards'] == round(want + 900 - 850, 2), d['left_for_cards'])
c.put(PUT, json={'targets': {'household': 200}})
g = groups(c.get(URL).get_json())
check('saving one line leaves the others',
      g['food']['target'] == 150.0 and g['household']['target'] == 200.0, g)
check('250 spent of 200 is over', g['household']['status'] == 'over', g['household'])
c.put(PUT, json={'targets': {'food': None}})
g = groups(c.get(URL).get_json())
check('null clears a target', 'food' not in g, g.get('food'))
for bad in ({'targets': {'household': 50, 'yachts': 1}}, {'targets': {'household': -5}},
            {'targets': {'household': 'lots'}}, {'targets': []}, {}):
    check('refused: %s' % bad, c.put(PUT, json=bad).status_code == 400)
g = groups(c.get(URL).get_json())
check('and a refused save wrote nothing', g['household']['target'] == 200.0, g['household'])

print('\n--- boundaries ---')
o = client(2).get(URL).get_json()
check('another user sees none of it',
      o['income']['total'] == 0 and not o['everyday']['groups'] and o['payoff'] is None
      and not o['cards']['months'], o)
check('signed out is refused', app.test_client().get(URL).status_code in (302, 401, 403))
check('and cannot write', app.test_client().put(
    PUT, json={'targets': {'food': 1}}).status_code in (302, 400, 401, 403))

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL MONTHLY BUDGET CHECKS PASSED')
