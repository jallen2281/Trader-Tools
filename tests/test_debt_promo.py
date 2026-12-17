"""A promotional rate has an end date, and the app has to know it.

`apr` is the rate charged now: Plaid writes the rate the largest slice of a card's balance
is accruing at, so a card carrying a 0% balance transfer is stored at 0. True today, false
in month 22. Without an end date the payoff plan treats the balance as free for good and
pays it last, and once the promo has run out every interest figure in the app stays at
zero until someone notices. These checks cover the stored fields, what "the rate today"
means before and after the end date, and the plan built on it.
"""
import os
import sys
import tempfile
from datetime import date, timedelta

TMP = tempfile.mkdtemp(prefix='debtpromo_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'd.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
sys.path.insert(0, os.getcwd())

import app as A  # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


with app.app_context():
    db.drop_all()
    db.create_all()
    db.session.add(A.User(id=1, google_id='g1', email='me@x.com', name='Me', role='admin',
                          privacy_consent_at=A.datetime.utcnow(),
                          privacy_consent_version=A.CONSENT_VERSION))
    db.session.commit()

c = app.test_client()
with c.session_transaction() as sess:
    sess['_user_id'] = '1'
    sess['_fresh'] = True

TODAY = date.today()
ENDS = (TODAY + timedelta(days=600)).isoformat()

print('\n--- the promo is stored and read back ---')
r = c.post('/api/finance/debts', json={'name': 'Balance transfer card', 'type': 'credit_card',
                                       'balance': 14574.50, 'apr': 0, 'min_payment': 146,
                                       'promo_ends_on': ENDS, 'apr_after_promo': 28.24})
check('the debt saves', r.status_code == 201, r.get_json())
bt = r.get_json()
check('the end date round-trips', bt['promo_ends_on'] == ENDS, bt)
check('the after-promo rate round-trips', bt['apr_after_promo'] == 28.24, bt)
check('the promo reads as active', bt['promo_active'] is True, bt)
check('the rate today is still 0', bt['apr'] == 0.0, bt['apr'])
check('and so is the interest today', bt['monthly_interest'] == 0.0, bt['monthly_interest'])

r = c.post('/api/finance/debts', json={'name': 'Bad', 'balance': 1, 'promo_ends_on': 'soon'})
check('an unreadable end date is refused, not silently dropped', r.status_code == 400,
      r.get_json())
r = c.put('/api/finance/debts/%d' % bt['id'], json={'apr_after_promo': 2824})
check('an after-rate that is not a percentage is refused', r.status_code == 400,
      r.get_json())
with app.app_context():
    check('and the refused edit changed nothing',
          float(db.session.get(A.Debt, bt['id']).apr_after_promo) == 28.24)

r = c.put('/api/finance/debts/%d' % bt['id'], json={'balance': 14000})
check('an edit that does not mention the promo leaves it alone',
      r.get_json()['promo_ends_on'] == ENDS and r.get_json()['apr_after_promo'] == 28.24,
      r.get_json())

print('\n--- once the promo has ended, the rate today is the after rate ---')
with app.app_context():
    d = db.session.get(A.Debt, bt['id'])
    d.promo_ends_on = TODAY - timedelta(days=10)
    d.apr_as_of = TODAY - timedelta(days=400)
    db.session.commit()
    check('the stored 0 is no longer believed', d.current_apr() == 28.24, d.current_apr())
    check('the promo no longer reads as active', d.promo_active() is False)
    check('interest is charged at the after rate',
          d.monthly_interest() == round(14000 * 28.24 / 1200, 2), d.monthly_interest())
    # A reading taken after the end date is newer information than the promo terms --
    # the issuer may have extended it or set a different rate.
    d.apr = 19.99
    d.apr_as_of = TODAY - timedelta(days=2)
    db.session.commit()
    check('a rate re-read after the end date wins', d.current_apr() == 19.99, d.current_apr())
    # back to the shape the rest of the suite expects: promo running
    d.apr, d.apr_as_of, d.promo_ends_on = 0, TODAY, date.fromisoformat(ENDS)
    db.session.commit()

print('\n--- the plan charges the after rate from the end date ---')
c.post('/api/finance/debts', json={'name': 'Amex', 'type': 'credit_card', 'balance': 26120.78,
                                   'apr': 24.49, 'min_payment': 700})
p = c.get('/api/finance/debt-plan?extra=500').get_json()
av = p['avalanche']
rows = av.get('promo_expiries') or []
check('the plan reports the promo', len(rows) == 1 and rows[0]['apr_after_promo'] == 28.24,
      rows)
check('the 24% card is cleared before the 0% one', av['order'][0]['name'] == 'Amex',
      av['order'])
bt_row = [x for x in av['order'] if x['name'] == 'Balance transfer card']
# 1,200 a month against 26k of Amex takes longer than the 600-day promo, so the transfer
# balance is still there when the rate jumps -- and must be charged for it.
check('the transfer card is charged interest after its promo ends',
      bt_row and bt_row[0]['interest_paid'] > 0, bt_row)

print('\n--- the outlook ranks by the rate charged today ---')
with app.app_context():
    o = A._finance_outlook(1)
    check('the worst debt is the 24% card while the promo runs',
          o['worst_debt']['name'] == 'Amex', o['worst_debt'])
    d = db.session.get(A.Debt, bt['id'])
    d.promo_ends_on = TODAY - timedelta(days=1)
    d.apr_as_of = TODAY - timedelta(days=30)
    db.session.commit()
    o = A._finance_outlook(1)
    check('and the expired promo card once it is the most expensive',
          o['worst_debt']['name'] == 'Balance transfer card', o['worst_debt'])
    check('the debts list is ordered by that rate too',
          o['debts'][0]['name'] == 'Balance transfer card', [x['name'] for x in o['debts']])

r = c.put('/api/finance/debts/%d' % bt['id'], json={'promo_ends_on': '', 'apr_after_promo': ''})
check('blank clears both fields',
      r.get_json()['promo_ends_on'] is None and r.get_json()['apr_after_promo'] is None,
      r.get_json())

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for x in fails:
        print('  - ' + x)
    sys.exit(1)
print('ALL DEBT PROMO CHECKS PASSED')
