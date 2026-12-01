"""A new account the bank reports gets a record of its own, unless one may already exist.

Drawn from the real case. A Citi Diamond Preferred card was added to an existing Citi login
by re-authorising it in update mode. The sync stored the account and went no further: no
debt, no credit limit in utilization, no payoff, until the same card was typed in a second
time by hand. Connecting an account is the user saying "track this"; asking them to say it
twice is the bug.

The reason it was never automatic still holds, so it is tested just as hard: people type
cards in BEFORE connecting the bank, and a second record for the same card counts its
balance twice. A new account is only started when nothing could already be it.
"""
import os
import sys
import tempfile
from datetime import date, timedelta

TMP = tempfile.mkdtemp(prefix='plaidnew_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'p.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
os.environ['PLAID_ENCRYPTION_KEY'] = 'x' * 32
sys.path.insert(0, os.getcwd())

import app as A  # noqa: E402
import plaid_client as pc  # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []
TODAY = date.today()
UID = 1


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


def acct(aid, name, mask, typ, subtype, current, limit=None, official=None):
    return {'account_id': aid, 'name': name, 'official_name': official, 'mask': mask,
            'type': typ, 'subtype': subtype,
            'balances': {'current': current, 'available': None, 'limit': limit,
                         'iso_currency_code': 'USD'}}


class FakePlaid:
    available = True
    accounts = []
    pages = []

    def accounts_get(self, token):
        return {'accounts': self.accounts}

    def transactions_sync(self, token, cursor=None, count=500):
        return self.pages.pop(0) if self.pages else {
            'added': [], 'modified': [], 'removed': [], 'next_cursor': 'cur', 'has_more': False}

    def liabilities_get(self, token, account_ids=None):
        return {'liabilities': {}}

    def investments_holdings_get(self, token, account_ids=None):
        return {'holdings': [], 'securities': []}


FAKE = FakePlaid()
A._plaid = lambda: FAKE
pc.decrypt_token = lambda blob: 'access-token'

COSTCO = acct('acc-costco', 'Costco Anywhere Visa', '0306', 'credit', 'credit card', 5887.70,
              17500.0, official='Costco Anywhere Visa® Card by Citi')
DIAMOND = acct('acc-diamond', 'Citi Diamond Preferred', '6228', 'credit', 'credit card', 0.0,
               14600.0, official='Citi® Diamond Preferred® Card')

with app.app_context():
    db.drop_all()
    db.create_all()
    db.session.add(A.User(id=UID, google_id='g1', email='me@x.com', name='Me', role='admin',
                          privacy_consent_at=A.datetime.utcnow(),
                          privacy_consent_version=A.CONSENT_VERSION))
    db.session.flush()
    db.session.add(A.Entity(id=2, user_id=UID, name='Household', kind='household'))
    db.session.add_all([
        # The Citi card already connected and linked, in the household book.
        A.Debt(id=4, user_id=UID, entity_id=2, name='Citi Card', type='credit_card',
               lender='Citi', balance=5813.69, apr=22.0, credit_limit=17500.0),
        # Hand-entered cards nothing has linked. Neither is the new Diamond card: the
        # Home Depot card is also Citi, but its limit is different.
        A.Debt(id=15, user_id=UID, name='Home Depot Card', type='credit_card',
               lender='Citibank', balance=0, apr=0, credit_limit=5000.0),
        A.Debt(id=8, user_id=UID, name='PayPal mastercard', type='credit_card',
               lender='Paypal', balance=2333.50, apr=18.49, credit_limit=20000.0),
        A.PlaidItem(id=1, user_id=UID, item_id='it-citi', access_token_enc=b'x',
                    institution_name='Citibank Online', cursor='c0'),
    ])
    db.session.flush()
    db.session.add(A.PlaidAccount(user_id=UID, item_id=1, account_id='acc-costco',
                                  name='Costco Anywhere Visa', mask='0306', type='credit',
                                  subtype='credit card', linked_debt_id=4))
    db.session.commit()


def sync(item_id, accounts, added=()):
    FAKE.accounts = accounts
    FAKE.pages = [{'added': list(added), 'modified': [], 'removed': [],
                   'next_cursor': 'c-%s' % item_id, 'has_more': False}]
    with app.app_context():
        out = A._plaid_sync_item(db.session.get(A.PlaidItem, item_id))
        db.session.commit()
        return out


def debts():
    with app.app_context():
        return {d.id: d.name for d in A.Debt.query.filter_by(user_id=UID).all()}


c = app.test_client()
with c.session_transaction() as sess:
    sess['_user_id'] = str(UID)
    sess['_fresh'] = True

print('\n--- a new card on an existing login becomes a debt, once ---')
before = debts()
out = sync(1, [COSTCO, DIAMOND], added=[
    {'transaction_id': 'bt-fee', 'account_id': 'acc-diamond', 'amount': 25.00,
     'name': 'CITI CARD FEE', 'date': TODAY.isoformat()}])
after = debts()
new_ids = set(after) - set(before)
check('exactly one debt was started', len(new_ids) == 1, (before, after))
check('and the sync says so', len(out.get('records_started') or []) == 1, out)
with app.app_context():
    pa = A.PlaidAccount.query.filter_by(account_id='acc-diamond').first()
    d = db.session.get(A.Debt, pa.linked_debt_id) if pa.linked_debt_id else None
    check('the new account is linked to it', d is not None and d.id in new_ids,
          pa.linked_debt_id)
    check('named from the bank, without the trademark signs, with the last four',
          d.name == 'Citi Diamond Preferred Card ...6228', d.name)
    check('it is a credit card', d.type == 'credit_card', d.type)
    check('the lender is the institution', d.lender == 'Citibank Online', d.lender)
    check('the limit came from the bank, so utilization counts it',
          float(d.credit_limit) == 14600.0, d.credit_limit)
    check('and the balance', float(d.balance) == 0.0, d.balance)
    check('the APR is unstated, not claimed as known', d.apr_as_of is None, d.apr_as_of)
    check('it is filed in the book its sibling Citi card is in', d.entity_id == 2, d.entity_id)
    check('a note says where it came from', 'Added automatically' in (d.notes or ''), d.notes)
    row = A.SpendTransaction.query.filter_by(external_id='plaid:bt-fee').first()
    check('a charge on the new card in the SAME sync is attributed to it',
          row is not None and row.debt_id == d.id, row and row.debt_id)
    check('and filed in that book', row is not None and row.entity_id == 2,
          row and row.entity_id)
    check('the Home Depot card, also Citi but a different limit, was not used',
          A.PlaidAccount.query.filter_by(linked_debt_id=15).count() == 0)
    check('the linked Costco card is unchanged',
          A.PlaidAccount.query.filter_by(account_id='acc-costco').first().linked_debt_id == 4)
    diamond_debt = d.id

print('\n--- a later sync does not start it again ---')
out2 = sync(1, [COSTCO, DIAMOND])
check('no second record', debts() == after, debts())
check('and nothing reported as started', not out2.get('records_started'), out2)

print('\n--- a card that MIGHT already be typed in is left for the person ---')
# Same limit as the hand-entered PayPal card, under a name that does not match it. It may
# well be that card, connected through Synchrony, and a duplicate would double its balance.
with app.app_context():
    db.session.add(A.PlaidItem(id=2, user_id=UID, item_id='it-sync', access_token_enc=b'x',
                               institution_name='Synchrony Bank', cursor='c0'))
    db.session.commit()
before = debts()
sync(2, [acct('acc-pp', 'PayPal Credit Mastercard', '7777', 'credit', 'credit card',
              2333.50, 20000.0)])
check('no debt was started for it', debts() == before, debts())
r = c.get('/api/plaid/accounts').get_json()
row = [a for a in r['accounts'] if a['account_id'] == 'acc-pp'][0]
check('it stays unlinked', row['linked_debt_id'] is None, row)
check('and the page may offer to add it', row['can_start_record'] is True, row)

print('\n--- ...and one click adds it once the person says nothing is ---')
rr = c.put('/api/plaid/accounts/%d/link' % row['id'], json={'kind': 'new'})
body = rr.get_json()
check('accepted', rr.status_code == 200, body)
check('a debt was created and linked',
      body['account']['linked_debt_id'] == body['created']['id'], body)
with app.app_context():
    d = db.session.get(A.Debt, body['created']['id'])
    check('with the bank balance', float(d.balance) == 2333.50, d.balance)
    check('and the hand-entered PayPal card is untouched',
          float(db.session.get(A.Debt, 8).balance) == 2333.50 and
          A.PlaidAccount.query.filter_by(linked_debt_id=8).count() == 0)
rr2 = c.put('/api/plaid/accounts/%d/link' % row['id'], json={'kind': 'new'})
check('asking twice is refused rather than making a second one', rr2.status_code == 409,
      rr2.get_json())

print('\n--- a hand-entered card with nothing to rule it out also blocks ---')
with app.app_context():
    db.session.add(A.Debt(id=30, user_id=UID, name='Old card', type='credit_card',
                          balance=100.0, apr=20.0))
    db.session.add(A.PlaidItem(id=3, user_id=UID, item_id='it-bar', access_token_enc=b'x',
                               institution_name='Barclays', cursor='c0'))
    db.session.commit()
before = debts()
sync(3, [acct('acc-bar', 'View Mastercard', '1111', 'credit', 'credit card', 100.0, None)])
check('no lender and no limit on either side: left alone', debts() == before, debts())

print('\n--- a name match is a suggestion, never a new record ---')
with app.app_context():
    db.session.add(A.Debt(id=31, user_id=UID, name='Prime visa', type='credit_card',
                          lender='Chase', balance=900.0, apr=24.99, credit_limit=27000.0))
    db.session.add(A.PlaidItem(id=4, user_id=UID, item_id='it-chase', access_token_enc=b'x',
                               institution_name='Chase', cursor='c0'))
    db.session.commit()
before = debts()
sync(4, [acct('acc-prime', 'Prime Visa', '4831', 'credit', 'credit card', 1233.60, 27000.0)])
check('nothing started', debts() == before, debts())
r = c.get('/api/plaid/accounts').get_json()
row = [a for a in r['accounts'] if a['account_id'] == 'acc-prime'][0]
check('the existing card is suggested instead', row['suggested_link_id'] == 31, row)
with app.app_context():
    check('and its hand-entered balance is untouched',
          float(db.session.get(A.Debt, 31).balance) == 900.0)

print('\n--- a loan is a debt too ---')
with app.app_context():
    db.session.add(A.PlaidItem(id=5, user_id=UID, item_id='it-mtg', access_token_enc=b'x',
                               institution_name='Rocket Mortgage', cursor='c0'))
    db.session.commit()
before = debts()
sync(5, [acct('acc-mtg', 'Home Loan', '9090', 'loan', 'mortgage', 339337.60)])
with app.app_context():
    pa = A.PlaidAccount.query.filter_by(account_id='acc-mtg').first()
    d = db.session.get(A.Debt, pa.linked_debt_id) if pa.linked_debt_id else None
    check('a mortgage account started a mortgage', d is not None and d.type == 'mortgage',
          d and d.type)
    check('marked secured', d is not None and d.secured is True)
    check('with the bank balance', d is not None and float(d.balance) == 339337.60)
# A loan that matches a hand-entered one by name is suggested -- from the DEBTS, which a
# loan was never offered before (is_credit is False for a loan).
with app.app_context():
    db.session.add(A.Debt(id=40, user_id=UID, name="Tricia's Truck", type='auto',
                          lender='Community Choice', balance=25291.26, apr=8.1))
    db.session.add(A.PlaidItem(id=6, user_id=UID, item_id='it-ccu', access_token_enc=b'x',
                               institution_name='Community Choice', cursor='c0'))
    db.session.commit()
before = debts()
sync(6, [acct('acc-truck', "Tricia's Truck", '2018', 'loan', 'auto', 25100.0)])
check('not started', debts() == before, debts())
r = c.get('/api/plaid/accounts').get_json()
row = [a for a in r['accounts'] if a['account_id'] == 'acc-truck'][0]
check('suggested against the debt it is', row['suggested_link_id'] == 40 and
      row['suggested_link_kind'] == 'debt', row)
check('and flagged as a debt for the dropdown', row['is_debt'] is True, row)

print('\n--- bank accounts: started when new, rolled up when a sibling pot exists ---')
with app.app_context():
    db.session.add(A.PlaidItem(id=7, user_id=UID, item_id='it-sofi', access_token_enc=b'x',
                               institution_name='SoFi', cursor='c0'))
    db.session.commit()
CHK = acct('acc-chk', 'SoFi Checking', '0852', 'depository', 'checking', 2621.30)
SAV = acct('acc-sav', 'SoFi Savings', '3808', 'depository', 'savings', 5851.94)
sync(7, [CHK, SAV])
with app.app_context():
    fa = {a.name: a for a in A.FinanceAccount.query.filter_by(user_id=UID).all()}
    check('checking became an account', fa.get('SoFi Checking ...0852') is not None and
          fa['SoFi Checking ...0852'].type == 'checking', list(fa))
    check('savings became its own', fa.get('SoFi Savings ...3808') is not None and
          float(fa['SoFi Savings ...3808'].balance) == 5851.94, list(fa))
    n_fa = A.FinanceAccount.query.count()
VAULT = acct('acc-vault', 'Emergency Fund', '4501', 'depository', 'savings', 0.43)
sync(7, [CHK, SAV, VAULT])
with app.app_context():
    check('a new vault beside a linked savings pot is NOT given its own record',
          A.FinanceAccount.query.count() == n_fa, A.FinanceAccount.query.count())
    check('it is left for the person to roll up',
          A.PlaidAccount.query.filter_by(account_id='acc-vault').first().linked_account_id is None)
with app.app_context():
    db.session.add(A.FinanceAccount(id=90, user_id=UID, name='Cash jar', type='cash', balance=40))
    db.session.add(A.PlaidItem(id=8, user_id=UID, item_id='it-cu', access_token_enc=b'x',
                               institution_name='Credit Union', cursor='c0'))
    db.session.commit()
    n_fa = A.FinanceAccount.query.count()
sync(8, [acct('acc-cu', 'Share Checking', '5555', 'depository', 'checking', 300.0)])
with app.app_context():
    check('an unlinked hand-entered cash account blocks a new one (no bank recorded on it)',
          A.FinanceAccount.query.count() == n_fa, A.FinanceAccount.query.count())

print('\n--- investments are never started from a balance ---')
with app.app_context():
    n_fa, n_debt = A.FinanceAccount.query.count(), A.Debt.query.count()
sync(7, [CHK, SAV, VAULT, acct('acc-inv', 'SoFi Robo', '8517', 'investment', 'brokerage', 6419.11)])
with app.app_context():
    check('no record of any kind', A.FinanceAccount.query.count() == n_fa and
          A.Debt.query.count() == n_debt)
    inv_id = A.PlaidAccount.query.filter_by(account_id='acc-inv').first().id
r = c.get('/api/plaid/accounts').get_json()
row = [a for a in r['accounts'] if a['account_id'] == 'acc-inv'][0]
check('and no "add it" is offered', row['can_start_record'] is False, row)
check('asking anyway is refused', c.put('/api/plaid/accounts/%d/link' % inv_id,
                                        json={'kind': 'new'}).status_code == 400)

print('\n--- adoption does not start records: it carries the old links instead ---')
with app.app_context():
    n_debt = A.Debt.query.count()
    FAKE.accounts = [acct('acc-adopt', 'Brand New Card', '4242', 'credit', 'credit card', 10.0,
                          999.0)]
    A._sync_plaid_accounts(db.session.get(A.PlaidItem, 3), track_new=False)
    db.session.commit()
    check('track_new=False starts nothing', A.Debt.query.count() == n_debt)
    check('the account is still stored',
          A.PlaidAccount.query.filter_by(account_id='acc-adopt').count() == 1)
import inspect  # noqa: E402
src = inspect.getsource(A._adopt_plaid_item)
check('and _adopt_plaid_item is the caller that passes it',
      'track_new=False' in src, 'track_new=False not found in _adopt_plaid_item')

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL NEW-ACCOUNT CHECKS PASSED')
