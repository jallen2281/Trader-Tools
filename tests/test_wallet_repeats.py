"""A purchase paid through PayPal with a card is one purchase, though both report it.

Netflix through PayPal on the Amex arrives twice: $26.99 from PayPal, $26.99 from Amex a
day later. Counting both overstated every month. The card's row counts and PayPal's is set
aside -- narrowly, because a wrong match hides real spending, and reversibly, because the
row it was matched to can disappear when a pending charge posts under a new id.
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='wallet_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'w.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
os.environ['TT_BACKGROUND_JOBS'] = '0'
sys.path.insert(0, os.getcwd())

from cryptography.fernet import Fernet            # noqa: E402
os.environ['PLAID_ENCRYPTION_KEY'] = Fernet.generate_key().decode()

from datetime import date, timedelta               # noqa: E402

from flask import g                                # noqa: E402

import app as A                                    # noqa: E402
import plaid_client as pc                          # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []
S, D = A.SpendTransaction, A.PlaidDeposit


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


ACCOUNTS = {
    'tok-paypal': [('wallet', 'PayPal', 'depository', 'paypal'),
                   ('ppmc', 'PayPal Cashback Mastercard', 'credit', 'paypal')],
    'tok-amex': [('amex', 'Amex EveryDay Card', 'credit', 'credit card')],
}


class Fake:
    env = 'sandbox'

    def __init__(self):
        self.pages = []

    def accounts_get(self, t):
        return {'accounts': [{'account_id': a, 'name': n, 'mask': None, 'type': ty, 'subtype': st,
                              'balances': {'current': 0.0, 'iso_currency_code': 'USD'}}
                             for a, n, ty, st in ACCOUNTS[t]]}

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


def fresh(wallet=True):
    db.session.remove()
    db.drop_all()
    db.create_all()
    for uid in (1, 2):
        db.session.add(A.User(id=uid, google_id='g%d' % uid, email='u%d@x.com' % uid, name='U',
                              role='admin', privacy_consent_at=A.datetime.utcnow(),
                              privacy_consent_version=A.CONSENT_VERSION))
    db.session.flush()
    db.session.add_all([
        A.Entity(id=1, user_id=1, name='Personal', kind='personal'),
        A.FinanceAccount(id=1, user_id=1, name='PayPal', type='checking'),
        A.FinanceAccount(id=2, user_id=1, name='Checking', type='checking'),
        A.Debt(id=1, user_id=1, name='Amex', type='credit_card', balance=100, apr=24, min_payment=25),
        A.Debt(id=8, user_id=1, name='PayPal mastercard', type='credit_card', balance=100, apr=18,
               min_payment=25)])
    for key, tok in (('paypal', 'tok-paypal'), ('amex', 'tok-amex')):
        item = A.PlaidItem(user_id=1, item_id=key, institution_name=key, status='active',
                           access_token_enc=pc.encrypt_token(tok))
        db.session.add(item)
        db.session.flush()
        IDS[key] = item.id
    if wallet:
        db.session.add(A.PlaidAccount(user_id=1, item_id=IDS['paypal'], account_id='wallet',
                                      name='PayPal', type='depository', subtype='paypal',
                                      linked_account_id=1))
    db.session.add_all([
        A.PlaidAccount(user_id=1, item_id=IDS['paypal'], account_id='ppmc', type='credit',
                       name='PayPal Cashback Mastercard', subtype='paypal', linked_debt_id=8),
        A.PlaidAccount(user_id=1, item_id=IDS['amex'], account_id='amex', name='Amex EveryDay Card',
                       type='credit', subtype='credit card', linked_debt_id=1),
        A.PlaidAccount(user_id=1, item_id=IDS['amex'], account_id='chk', name='Checking',
                       type='depository', subtype='checking', linked_account_id=2)])
    db.session.commit()


def add(key, acct, when, amt, merchant, desc=None, cat='entertainment', **kw):
    t = S(**{**dict(user_id=1, posted_at=when, amount=amt, merchant=merchant, source='plaid',
                    description=desc or merchant, category=cat, plaid_account_id=acct), **kw})
    db.session.add(t)
    db.session.flush()
    IDS[key] = t.id
    return t


def get(key):
    return db.session.get(S, IDS[key])


def aside(key, twin):
    t = get(key)
    return t.category == 'transfer' and t.repeat_of_id == IDS[twin]


def counts(key, cat='entertainment'):
    t = get(key)
    return t.category == cat and t.repeat_of_id is None


def run(since=None):
    n = A._file_wallet_repeats(1, since=since)
    db.session.commit()
    return n


with app.app_context():
    print('\n--- the real repeats, and the rows beside them ---')
    fresh()
    # As they arrived: PayPal's wording, the card's wording, a day apart or the same day.
    add('nf', 'wallet', date(2026, 10, 11), 26.99, 'Netflix')
    add('nf_card', 'amex', date(2026, 10, 12), 26.99, 'Netflix')
    add('ms', 'wallet', date(2026, 10, 9), 2.11, 'Microsoft', 'Payment to Microsoft Corporation')
    add('ms_card', 'amex', date(2026, 10, 9), 2.11, 'Microsoft', 'MICROSOFT', cat='subscriptions')
    add('raw', 'wallet', date(2026, 10, 20), 9.50, None, 'Payment to Spotify')
    add('raw_card', 'amex', date(2026, 10, 24), 9.50, None, 'PAYPAL *SPOTIFY')
    add('mc', 'wallet', date(2026, 8, 3), 40.00, 'Etsy')
    add('mc_card', 'ppmc', date(2026, 8, 4), 40.00, 'Etsy')
    # Paid from the PayPal balance, or on a card that reports nothing: no second row.
    add('ms_nov', 'wallet', date(2026, 11, 9), 2.11, 'Microsoft')
    add('ebay', 'wallet', date(2026, 11, 13), 317.99, 'eBay', cat='personal')
    # Part from the balance, part on the card. Different amounts, so not this rule's to judge.
    add('split', 'wallet', date(2026, 10, 10), 15.99, 'Beatport')
    add('split_card', 'amex', date(2026, 10, 11), 9.99, 'Beatport')
    add('cents', 'wallet', date(2026, 11, 25), 2.57, 'Disney+')
    add('cents_card', 'amex', date(2026, 11, 25), 2.58, 'Disney+')
    # Same cents, same day, another shop.
    add('shop', 'wallet', date(2026, 11, 20), 19.99, 'Ultimate Guitar')
    add('shop_card', 'amex', date(2026, 11, 20), 19.99, 'Google One')
    add('late', 'wallet', date(2026, 9, 1), 11.00, 'Hulu')
    add('late_card', 'amex', date(2026, 9, 6), 11.00, 'Hulu')
    add('before', 'wallet', date(2026, 9, 20), 12.00, 'Hulu')
    add('before_card', 'amex', date(2026, 9, 18), 12.00, 'Hulu')
    add('vague', 'wallet', date(2026, 7, 1), 30.00, None, 'PAYPAL PURCHASE')
    add('vague_card', 'chk', date(2026, 7, 1), 30.00, None, 'PAYPAL PURCHASE FENDER')
    add('refund', 'wallet', date(2026, 11, 12), -10.00, 'Temu', cat='personal')
    add('refund_card', 'amex', date(2026, 11, 12), -10.00, 'Temu', cat='personal')
    add('moved', 'wallet', date(2026, 6, 1), 55.00, 'Venmo')
    add('moved_card', 'amex', date(2026, 6, 1), 55.00, 'Venmo', cat='transfer')
    add('typed', 'wallet', date(2026, 5, 1), 14.00, 'Hulu')
    add('typed_card', None, date(2026, 5, 1), 14.00, 'Hulu', source='manual', debt_id=1)
    add('theirs', 'wallet', date(2026, 4, 1), 13.00, 'Hulu')
    add('theirs_card', 'amex', date(2026, 4, 1), 13.00, 'Hulu', user_id=2)
    # Things a person has already decided or worked on.
    add('chosen', 'wallet', date(2026, 3, 1), 21.00, 'Hulu', category_locked=True)
    add('chosen_card', 'amex', date(2026, 3, 1), 21.00, 'Hulu')
    add('receipt', 'wallet', date(2026, 3, 8), 22.00, 'Hulu', tax_document_id=5)
    add('receipt_card', 'amex', date(2026, 3, 8), 22.00, 'Hulu')
    add('spread', 'wallet', date(2026, 3, 15), 24.00, 'Hulu', spread_months=3)
    add('spread_card', 'amex', date(2026, 3, 15), 24.00, 'Hulu')
    db.session.commit()
    n = run()
    check('Netflix: PayPal row set aside for the Amex row', aside('nf', 'nf_card'), get('nf').category)
    check('Microsoft, worded differently by each', aside('ms', 'ms_card'), get('ms').category)
    check('no merchant names, four days apart, PAYPAL * prefix', aside('raw', 'raw_card'))
    check('the PayPal Mastercard counts as a card too, if it starts reporting', aside('mc', 'mc_card'))
    check('four set aside, no more', n == 4, n)
    check("the card's row is never touched",
          counts('nf_card') and counts('ms_card', 'subscriptions') and counts('raw_card') and counts('mc_card'))
    for k, why, cat in (
            ('ms_nov', 'the same shop in a month the card did not charge', 'entertainment'),
            ('ebay', 'a purchase only PayPal reported', 'personal'),
            ('split', 'a different amount on the card', 'entertainment'),
            ('cents', 'one cent apart', 'entertainment'),
            ('shop', 'the same amount at another shop', 'entertainment'),
            ('late', 'five days later', 'entertainment'),
            ('before', 'two days earlier', 'entertainment'),
            ('vague', 'rows that name only PayPal', 'entertainment'),
            ('refund', 'a refund', 'personal'),
            ('moved', 'a card row that is not counted itself', 'entertainment'),
            ('typed', 'a hand-entered row', 'entertainment'),
            ('theirs', "another user's card", 'entertainment'),
            ('chosen', 'a category somebody chose', 'entertainment'),
            ('receipt', 'a row with a receipt attached', 'entertainment'),
            ('spread', 'a row spread over months', 'entertainment')):
        check('still counted: ' + why, counts(k, cat), (get(k).category, get(k).repeat_of_id))
    check('running again changes nothing', run() == 0 and aside('nf', 'nf_card')
          and get('nf').repeat_category == 'entertainment')
    oct_total = round(sum(a for _t, a, _m in A._spend_rows(1, date(2026, 10, 9), date(2026, 10, 12))), 2)
    check('October counts each purchase once', oct_total == round(26.99 + 2.11 + 15.99 + 9.99, 2), oct_total)

    print('\n--- one card row answers for one PayPal row ---')
    fresh()
    add('a', 'wallet', date(2026, 10, 1), 5.00, 'Steam')
    add('b', 'wallet', date(2026, 10, 3), 5.00, 'Steam')
    add('card', 'amex', date(2026, 10, 4), 5.00, 'Steam')
    db.session.commit()
    check('two purchases, one charge: the nearer one is set aside', run() == 1
          and aside('b', 'card') and counts('a'), (get('a').category, get('b').category))
    add('card2', 'amex', date(2026, 10, 5), 5.00, 'Steam')
    db.session.commit()
    check('a second charge settles the other', run() == 1 and aside('a', 'card2') and aside('b', 'card'))

    print('\n--- what else reads these rows ---')
    fresh()
    for m in range(6, 12):
        add('w%d' % m, 'wallet', date(2026, m, 11), 26.99, 'Netflix', entity_id=1)
        add('c%d' % m, 'amex', date(2026, m, 12), 26.99, 'Netflix', entity_id=1)
    db.session.add(D(user_id=1, external_id='plaid:d1', plaid_account_id='amex', kind='card_payment',
                     posted_at=date(2026, 11, 12), amount=26.99, description='Deposit', source='plaid'))
    db.session.commit()
    check('a set-aside row is still found with no date limit of its own', run() == 6)
    A._pair_transfers(1)
    db.session.commit()
    check('a set-aside purchase is not mistaken for money sent to another account',
          all(get('w%d' % m).paired_deposit_id is None for m in range(6, 12)))
    ch = A._detected_recurring(1, today=date(2026, 11, 20))['charges']
    check('one monthly Netflix, not two', len(ch) == 1 and ch[0]['cadence'] == 'monthly'
          and ch[0]['monthly_equivalent'] < 30, ch)
    rep = A._entity_report(1, 1, 2026)
    check('the books count it once', rep['expenses'] == round(26.99 * 6, 2), rep['expenses'])
    check('and do not call the repeat money moved between accounts', rep['transfer_count'] == 0,
          rep['transfer_count'])

    print('\n--- through the syncs that use it ---')
    today = date.today()
    day = today - timedelta(days=6)

    def txn(tid, acct, amount, name, when, pending=False, pfc='ENTERTAINMENT'):
        return {'transaction_id': tid, 'account_id': acct, 'amount': amount, 'name': name,
                'merchant_name': 'Netflix', 'date': when.isoformat(), 'pending': pending,
                'personal_finance_category': {'primary': pfc}}

    def sync(which, **page):
        FAKE.pages = [page]
        A._plaid_sync_item(db.session.get(A.PlaidItem, IDS[which]))
        db.session.commit()

    def row(tid):
        return S.query.filter_by(external_id='plaid:' + tid).first()

    def spent():
        return round(sum(a for _t, a, _m in A._spend_rows(1, day - timedelta(days=5), today)), 2)

    pp = txn('p1', 'wallet', 26.99, 'Netflix', day)
    wait = txn('k0', 'amex', 26.99, 'Netflix', day, pending=True)
    post = txn('k1', 'amex', 26.99, 'Netflix', day + timedelta(days=1))
    fresh()
    sync('paypal', added=[pp])
    check('PayPal first: it counts until the card reports it', spent() == 26.99 and row('p1').repeat_of_id is None)
    sync('amex', added=[post])
    check("then the card's own sync sets it aside", spent() == 26.99
          and row('p1').repeat_of_id == row('k1').id and row('p1').category == 'transfer', spent())
    was = row('p1').repeat_category
    sync('paypal', modified=[pp])
    check('PayPal re-sending it does not count it again', spent() == 26.99
          and row('p1').category == 'transfer' and row('p1').repeat_category == was, spent())
    fresh()
    sync('amex', added=[post])
    sync('paypal', added=[pp])
    check('card first works the same', spent() == 26.99 and row('p1').repeat_of_id == row('k1').id, spent())

    fresh()
    sync('paypal', added=[pp])
    before = row('p1').category
    sync('amex', added=[wait])
    check('matched while the card charge is still pending', row('p1').repeat_of_id == row('k0').id)
    sync('amex', added=[post], removed=[{'transaction_id': 'k0'}])
    check('the posted charge takes the pending one over', spent() == 26.99
          and row('p1').repeat_of_id == row('k1').id and row('p1').category == 'transfer', spent())
    sync('amex', removed=[{'transaction_id': 'k1'}])
    check('if the card drops the charge, the PayPal row counts again', spent() == 26.99
          and row('p1').category == before and row('p1').repeat_of_id is None
          and row('p1').repeat_category is None, (row('p1').category, before))
    sync('amex', added=[{**post, 'amount': 20.00}])
    check('a card charge that posts at another amount is not the same purchase', spent() == 46.99, spent())

    print('\n--- saying it was a separate purchase ---')
    with app.test_client() as c:
        for label, how in (
                ('edited', lambda i: c.put('/api/finance/transactions/%d' % i,
                                           json={'category': 'entertainment'})),
                ('filed in bulk', lambda i: c.post('/api/finance/transactions/bulk',
                                                   json={'spend_ids': [i], 'category': 'entertainment'}))):
            fresh()
            g.pop('_login_user', None)      # the user object from before the rebuild
            with c.session_transaction() as s:
                s['_user_id'] = '1'
                s['_fresh'] = True
            sync('amex', added=[post])
            sync('paypal', added=[pp])
            pid = row('p1').id
            r = how(pid)
            db.session.expire_all()
            check(label + ': it counts, and nothing still calls it a repeat', r.status_code == 200
                  and row('p1').category == 'entertainment' and row('p1').repeat_of_id is None,
                  (r.status_code, row('p1').category, row('p1').repeat_of_id))
            sync('amex', modified=[post])
            sync('paypal', modified=[pp])
            check(label + ': and later syncs leave it that way', spent() == 53.98, spent())

    fresh(wallet=False)
    add('x', 'ppmc', date(2026, 10, 1), 5.00, 'Steam')
    add('y', 'amex', date(2026, 10, 1), 5.00, 'Steam')
    db.session.commit()
    check('no PayPal balance account: two cards are never matched to each other', run() == 0
          and counts('x') and counts('y'))

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL PAYPAL REPEAT CHECKS PASSED')
