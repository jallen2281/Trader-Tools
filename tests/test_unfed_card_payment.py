"""A payment to a card with no bank feed is a payment, not spending.

Transfers are recognised by finding both halves. A card nobody connected never shows the
second half, so its payment sat in the ledger as "PAYPAL" $150.00 of everyday spending
every month. The bill that declares the payment stands in for the missing half -- narrowly,
because the same name is also on real purchases, and a wrong match hides spending.
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='unfed_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'u.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
os.environ['TT_BACKGROUND_JOBS'] = '0'
sys.path.insert(0, os.getcwd())

from cryptography.fernet import Fernet            # noqa: E402
os.environ['PLAID_ENCRYPTION_KEY'] = Fernet.generate_key().decode()

from datetime import date, timedelta               # noqa: E402

import app as A                                    # noqa: E402
import plaid_client as pc                          # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []
S = A.SpendTransaction


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


class Fake:
    env = 'sandbox'

    def __init__(self):
        self.pages = []

    def accounts_get(self, t):
        return {'accounts': [{'account_id': 'chk', 'name': 'Checking', 'mask': '0852',
                              'type': 'depository', 'subtype': 'checking',
                              'balances': {'current': 0.0, 'iso_currency_code': 'USD'}}]}

    def transactions_sync(self, t, cursor=None, count=500):
        page = self.pages.pop(0) if self.pages else {}
        return {'added': page.get('added', []), 'modified': page.get('modified', []),
                'removed': page.get('removed', []), 'next_cursor': 'c', 'has_more': False}

    def liabilities_get(self, t, account_ids=None):
        return {'liabilities': {}}

    def investments_holdings_get(self, t, account_ids=None):
        return {'holdings': [], 'securities': []}


FAKE = Fake()
A._plaid = lambda: FAKE
IDS = {}


def fresh(due_day=12):
    """One user with a connected checking account, a fed card and a card with no feed."""
    db.session.remove()
    db.drop_all()
    db.create_all()
    for uid in (1, 2):
        db.session.add(A.User(id=uid, google_id='g%d' % uid, email='u%d@x.com' % uid, name='U',
                              role='admin', privacy_consent_at=A.datetime.utcnow(),
                              privacy_consent_version=A.CONSENT_VERSION))
    db.session.flush()
    db.session.add_all([
        A.FinanceAccount(id=1, user_id=1, name='Checking', type='checking'),
        A.FinanceAccount(id=2, user_id=1, name='Other bank', type='checking'),
        A.Debt(id=8, user_id=1, name='PayPal mastercard', lender='Paypal', type='credit_card',
               balance=2333.50, apr=18.49, min_payment=27),
        A.Debt(id=1, user_id=1, name='Amex', lender='American Express', type='credit_card',
               balance=40000, apr=24.49, min_payment=900)])
    item = A.PlaidItem(user_id=1, item_id='i1', institution_name='Bank', status='active',
                       access_token_enc=pc.encrypt_token('tok'))
    db.session.add(item)
    db.session.flush()
    IDS['item'] = item.id
    db.session.add_all([
        A.PlaidAccount(user_id=1, item_id=item.id, account_id='chk', name='Checking', mask='0852',
                       type='depository', subtype='checking', linked_account_id=1),
        A.PlaidAccount(user_id=1, item_id=item.id, account_id='amex', name='Amex', mask='2001',
                       type='credit', subtype='credit card', linked_debt_id=1),
        A.RecurringBill(user_id=1, name='Paypal Mastercard', payee='Syncrony Paypal',
                        category='debt', amount=29, frequency='monthly', due_day=due_day,
                        linked_debt_id=8, from_account_id=1, active=True),
        A.RecurringBill(user_id=1, name='Amex', payee='American Express', category='debt',
                        amount=1062, frequency='monthly', due_day=due_day, linked_debt_id=1,
                        from_account_id=1, active=True)])
    db.session.commit()


def add(key, when, amt, desc='PAYPAL', **kw):
    kw = {**dict(user_id=1, category='other', source='plaid', plaid_account_id='chk', account_id=1), **kw}
    t = S(posted_at=when, amount=amt, description=desc, **kw)
    db.session.add(t)
    db.session.flush()
    IDS[key] = t.id


def filed(key):
    t = db.session.get(S, IDS[key])
    return t.category, t.to_debt_id


PAID = ('transfer', 8)

with app.app_context():
    print('\n--- the payments that are real, and the rows that only look like them ---')
    fresh()
    add('sep', date(2026, 9, 15), 29.00)
    add('oct', date(2026, 10, 14), 92.00)
    add('nov', date(2026, 11, 16), 130.00)
    add('dec', date(2026, 12, 15), 150.00)
    add('june', date(2026, 6, 22), 307.01)                    # ten days late: not this bill
    add('july', date(2026, 7, 30), 243.15)
    add('shop', date(2026, 8, 13), 44.99, 'PAYPAL PURCHASE FENDER DIG WEB ID: PAYPALSI77')
    add('star', date(2026, 8, 12), 60.00, 'PAYPAL *STEAM GAMES')
    add('small', date(2026, 8, 14), 4.99)
    add('second', date(2026, 9, 18), 60.00)                   # the same cycle is already paid
    add('typed', date(2026, 5, 13), 50.00, source='manual', plaid_account_id=None)
    add('oncard', date(2026, 4, 13), 50.00, plaid_account_id='amex', account_id=None, debt_id=1)
    add('wrongacct', date(2026, 3, 13), 50.00, account_id=2)
    add('said_no', date(2026, 2, 13), 50.00, category_locked=True)
    add('amex', date(2026, 10, 12), 1000.00, 'AMERICAN EXPRESS', category='debt')
    add('theirs', date(2026, 1, 13), 50.00, user_id=2)
    add('refund', date(2026, 1, 12), -50.00)
    db.session.commit()
    n = A._link_unfed_card_payments(1)
    db.session.commit()
    for k in ('sep', 'oct', 'nov', 'dec'):
        check('%s payment is a transfer to the card' % k, filed(k) == PAID, filed(k))
    check('four linked, no more', n == 4, n)
    for k, why in (('june', 'ten days past due'), ('july', 'nowhere near the due day'),
                   ('shop', 'a purchase through PayPal'), ('star', 'a shop behind a PayPal prefix'),
                   ('small', 'far below the usual payment'), ('second', 'a second row in a paid cycle'),
                   ('typed', 'a hand-entered row'), ('wrongacct', 'not the account the bill is paid from'),
                   ('said_no', 'a category somebody chose'), ('theirs', 'another user'),
                   ('refund', 'money coming in')):
        check('left alone: ' + why, filed(k) == ('other', None), filed(k))
    check('left alone: charged to another card', filed('oncard') == ('other', None))
    check('a card WITH a feed is left to the pairing', filed('amex') == ('debt', None), filed('amex'))
    check('the card balance is not touched', float(db.session.get(A.Debt, 8).balance) == 2333.50)
    check('running again changes nothing', A._link_unfed_card_payments(1) == 0)

    print('\n--- edges ---')
    fresh(due_day=31)
    add('feb', date(2026, 3, 2), 40.00)                       # due Feb 28, posted after it
    add('apr', date(2026, 4, 28), 40.00)                      # due Apr 30, two days early
    db.session.commit()
    check('a due day past the end of the month', A._link_unfed_card_payments(1) == 2
          and filed('feb') == PAID and filed('apr') == PAID, (filed('feb'), filed('apr')))
    fresh()
    db.session.add(A.Debt(id=9, user_id=1, name='PayPal Credit', lender='PayPal', type='credit_card',
                          balance=100, min_payment=25))
    db.session.add(A.RecurringBill(user_id=1, name='PayPal Credit', payee='PayPal', category='debt',
                                   amount=25, frequency='monthly', due_day=12, linked_debt_id=9,
                                   from_account_id=1, active=True))
    add('which', date(2026, 9, 13), 50.00)
    db.session.commit()
    check('two cards it could be: no guess', A._link_unfed_card_payments(1) == 0
          and filed('which') == ('other', None), filed('which'))
    fresh()
    db.session.add(A.PlaidAccount(user_id=1, item_id=IDS['item'], account_id='pp', name='PayPal',
                                  type='credit', subtype='credit card', linked_debt_id=8))
    add('fed', date(2026, 9, 13), 50.00)
    db.session.commit()
    check('once the card is connected, the pairing takes over', A._link_unfed_card_payments(1) == 0)
    fresh()
    add('old', date(2026, 1, 13), 50.00)
    db.session.commit()
    check('a sync only looks back so far', A._link_unfed_card_payments(1, since=date(2026, 9, 1)) == 0)

    print('\n--- through the sync that uses it ---')
    today = date.today()
    due = today - timedelta(days=10)
    fresh(due_day=due.day)

    def txn(tid, amount, name, when):
        return {'transaction_id': tid, 'account_id': 'chk', 'amount': amount, 'name': name,
                'merchant_name': None, 'date': when.isoformat(), 'pending': False,
                'personal_finance_category': {'primary': 'GENERAL_SERVICES'}}

    def sync(**page):
        FAKE.pages = [page]
        A._plaid_sync_item(db.session.get(A.PlaidItem, IDS['item']))
        db.session.commit()

    def synced(tid):
        t = S.query.filter_by(external_id='plaid:' + tid).first()
        return t.category, t.to_debt_id

    pay = txn('p1', 150.0, 'PAYPAL', due + timedelta(days=3))
    sync(added=[pay, txn('p2', 44.99, 'PAYPAL PURCHASE FENDER DIG', due + timedelta(days=2))])
    check('the payment arrives as a transfer', synced('p1') == PAID, synced('p1'))
    check('the purchase arrives as spending', synced('p2')[1] is None and synced('p2')[0] != 'transfer',
          synced('p2'))
    spent = sum(a for _t, a, _m in A._spend_rows(1, due - timedelta(days=5), today))
    check('only the purchase counts as spending', round(spent, 2) == 44.99, spent)
    sync(modified=[pay])
    check('the bank re-sending it does not undo it', synced('p1') == PAID, synced('p1'))
    t = S.query.filter_by(external_id='plaid:p1').first()
    t.category, t.to_debt_id, t.category_locked = 'other', None, True
    db.session.commit()
    sync(modified=[pay])
    check('but a person saying it was spending does', synced('p1') == ('other', None), synced('p1'))
    move = txn('b1', 14599.99, 'BALCON AUTHORIZATION', today)
    sync(added=[{**move, 'merchant_name': 'Balcon', 'pending': True}])
    check("Citi's wording for a balance transfer arrives as moved debt", synced('b1')[0] == 'transfer', synced('b1'))

    print('\n--- once that card is connected, and reports its payments as purchases ---')
    # PayPal sends the card's half as +150.00 "PayPal Cashback Mastercard": a purchase, by
    # its sign, on top of the checking half already in the ledger.
    CARD = 'PayPal Cashback Mastercard'

    def connect_card():
        fresh(due_day=due.day)
        db.session.add(A.PlaidAccount(user_id=1, item_id=IDS['item'], account_id='ppmc', name=CARD,
                                      official_name=CARD, mask='8352', type='credit',
                                      subtype='paypal', linked_debt_id=8))
        db.session.commit()

    def on_card(tid, amount, name, when):
        return {**txn(tid, amount, name, when), 'account_id': 'ppmc'}

    def dep(tid):
        return A.PlaidDeposit.query.filter_by(external_id='plaid:' + tid).first()

    def row(tid):
        return S.query.filter_by(external_id='plaid:' + tid).first()

    half_card = on_card('c1', 150.0, CARD, due + timedelta(days=2))
    half_bank = txn('k1', 150.0, 'PAYPAL', due + timedelta(days=3))
    for order in (('card first', [half_card], [half_bank]), ('bank first', [half_bank], [half_card])):
        connect_card()
        sync(added=order[1])
        sync(added=order[2])
        check(order[0] + ": the card's half is a payment received, not a purchase",
              row('c1') is None and dep('c1') is not None and dep('c1').kind == 'card_payment'
              and float(dep('c1').amount) == 150.0, (row('c1'), dep('c1') and dep('c1').kind))
        check(order[0] + ': and it claims the checking half as a transfer to the card',
              synced('k1') == PAID and row('k1').paired_deposit_id == dep('c1').id, synced('k1'))
        check(order[0] + ': none of it is spending',
              list(A._spend_rows(1, due - timedelta(days=5), today)) == [],
              list(A._spend_rows(1, due - timedelta(days=5), today)))
    sync(added=[on_card('c2', 1245.55, 'CHEVY DEALER TIRES', due + timedelta(days=4)),
                txn('k2', 60.0, CARD, due + timedelta(days=5))])
    check('a purchase on that card is still spending',
          row('c2') is not None and row('c2').category != 'transfer' and dep('c2') is None)
    check('the card named on the CHECKING side is money going out, so it stays in the ledger',
          row('k2') is not None and dep('k2') is None)
    months, _ = A._card_months(1, today)
    moved = round(sum(c['change'] for m in months for c in m['cards'] if c['name'] == 'PayPal mastercard'), 2)
    check('the payment brings the card down instead of up', moved == round(1245.55 - 150.0, 2), moved)
    connect_card()
    db.session.add(S(user_id=1, posted_at=due + timedelta(days=2), amount=150.0, description=CARD,
                     category='other', source='plaid', plaid_account_id='ppmc', debt_id=8,
                     external_id='plaid:c1'))
    db.session.commit()
    sync(modified=[half_card])
    check('one already saved as a purchase is put right when the bank re-sends it',
          row('c1') is None and dep('c1').kind == 'card_payment')

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL UNFED CARD PAYMENT CHECKS PASSED')
