"""A purchase paid through PayPal with a card is one purchase, though both report it.

Netflix through PayPal on the Amex arrives twice: $26.99 from PayPal, $26.99 from Amex a
day later. Counting both overstated every month. The card's row counts and PayPal's is set
aside -- narrowly, because a wrong match hides real spending, and reversibly, because the
row it was matched to can disappear when a pending charge posts under a new id.

PayPal also spends its own balance first and puts only the rest on the card, then reports
the whole price. There the PayPal row keeps counting, for the share the balance paid.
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
    # A smaller charge at the same shop, but nothing had reached PayPal to pay the rest.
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
            ('split', 'a smaller card charge the balance could not explain', 'entertainment'),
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

    print('\n--- part from the PayPal balance, part on the card ---')

    def arrive(when, amt, **kw):
        db.session.add(D(**{**dict(user_id=1, external_id='plaid:in%d' % D.query.count(),
                                   plaid_account_id='wallet', kind='transfer_in', posted_at=when,
                                   amount=amt, description='Egg sale', source='plaid'), **kw}))
        db.session.flush()

    def share(key, paid, full, twin):
        t = get(key)
        return (round(float(t.amount), 2) == paid and t.full_amount is not None
                and round(float(t.full_amount), 2) == full and t.repeat_of_id == IDS[twin]
                and t.category == 'entertainment')

    def whole(key, amt):
        t = get(key)
        return round(float(t.amount), 2) == amt and t.full_amount is None and counts(key)

    fresh()
    for m, d, amt in ((9, 25, .01), (9, 28, 5.00), (10, 9, 6.00), (10, 16, 4.37), (10, 22, 12.00),
                      (11, 6, 4.50), (11, 6, 7.50), (11, 12, 4.50), (11, 13, 4.00), (11, 20, 7.50),
                      (12, 5, 7.50), (12, 15, 4.50), (12, 17, 6.00)):
        arrive(date(2026, m, d), amt)
    real = (('sp10', 10, 2, 18.99, 'Spotify', 10, 3, 13.98), ('bp10', 10, 10, 15.99, 'Beatport', 10, 11, 9.99),
            ('sp11', 11, 2, 18.99, 'Spotify', 11, 3, 2.62), ('bp11', 11, 10, 15.99, 'Beatport', 11, 11, 6.10),
            ('sp12', 12, 2, 18.99, 'Spotify', 12, 3, 11.49), ('bp12', 12, 10, 15.99, 'Beatport', 12, 10, 10.60))
    for k, m, d, full, shop, cm, cd, part in real:
        add(k, 'wallet', date(2026, m, d), full, shop, 'Payment to ' + shop)
        add(k + '_card', 'amex', date(2026, cm, cd), part, shop, shop.upper())
    add('nf', 'wallet', date(2026, 12, 11), 26.99, 'Netflix')
    add('nf_card', 'amex', date(2026, 12, 12), 26.99, 'Netflix')
    add('ms', 'wallet', date(2026, 12, 9), 2.11, 'Microsoft')             # all from the balance
    add('ug', 'wallet', date(2026, 11, 20), 19.99, 'Ultimate Guitar')
    add('ug_card', 'amex', date(2026, 11, 22), 11.49, 'Ultimate', 'ULTIMATEGTR')
    db.session.commit()
    check('six splits and one repeat found', run() == 7)
    for k, _m, _d, full, shop, _cm, _cd, part in real:
        check('%s counts only what the balance paid' % k, share(k, round(full - part, 2), full, k + '_card'),
              (get(k).amount, get(k).full_amount))
        check('%s: the card row is untouched' % k, whole(k + '_card', part))
    check('the repeat beside them is still a repeat', aside('nf', 'nf_card') and get('nf').full_amount is None
          and float(get('nf').amount) == 26.99)
    check('a purchase paid wholly from the balance counts whole', whole('ms', 2.11))
    check('a shop the card spells differently is not guessed at', whole('ug', 19.99))
    get('ug').repeat_of_id = IDS['ug_card']
    db.session.commit()
    check('but linked by hand it is split', run() == 0 and share('ug', 8.50, 19.99, 'ug_card'), get('ug').amount)
    snap = {t.id: (float(t.amount), t.full_amount, t.category, t.repeat_of_id) for t in S.query.all()}
    check('running again changes nothing, hand-made link included', run() == 0 and run(since=date(2026, 12, 1)) == 0
          and snap == {t.id: (float(t.amount), t.full_amount, t.category, t.repeat_of_id) for t in S.query.all()})

    print('\n--- what must not be taken for a split ---')
    fresh()
    arrive(date(2026, 9, 1), 24.00)
    add('big', 'wallet', date(2026, 9, 2), 317.99, 'eBay')
    add('big_card', 'amex', date(2026, 9, 3), 25.00, 'eBay')
    db.session.commit()
    check('a separate small order: the balance never held the rest', run() == 0 and whole('big', 317.99))
    fresh()
    arrive(date(2026, 9, 1), 24.00)
    add('a', 'wallet', date(2026, 9, 2), 30.00, 'Steam')
    add('a_card', 'amex', date(2026, 9, 2), 10.00, 'Steam')               # uses 20 of the 24
    add('b', 'wallet', date(2026, 9, 20), 30.00, 'Steam')
    add('b_card', 'amex', date(2026, 9, 20), 27.00, 'Steam')              # would need 3 more
    add('two', 'wallet', date(2026, 10, 1), 30.00, 'Hulu')
    add('two_a', 'amex', date(2026, 10, 1), 28.00, 'Hulu')
    add('two_b', 'amex', date(2026, 10, 2), 29.00, 'Hulu')
    add('late', 'wallet', date(2026, 10, 5), 30.00, 'Etsy')
    add('late_card', 'amex', date(2026, 10, 8), 28.00, 'Etsy')
    add('early', 'wallet', date(2026, 10, 12), 30.00, 'Etsy')
    add('early_card', 'amex', date(2026, 10, 11), 29.00, 'Etsy')
    add('more', 'wallet', date(2026, 10, 15), 30.00, 'Starlink')
    add('more_card', 'amex', date(2026, 10, 16), 140.00, 'Starlink')
    add('other', 'wallet', date(2026, 10, 25), 317.99, 'eBay')
    add('other_card', 'amex', date(2026, 10, 25), 25.00, 'eBay')
    add('chosen', 'wallet', date(2026, 10, 20), 30.00, 'Hulu', category_locked=True)
    add('chosen_card', 'amex', date(2026, 10, 20), 29.50, 'Hulu')
    arrive(date(2026, 9, 25), 5.00)
    arrive(date(2026, 9, 25), 500.00, plaid_account_id='chk')
    arrive(date(2026, 9, 25), 500.00, user_id=2)
    db.session.commit()
    run()
    check('the first split is real', share('a', 20.00, 30.00, 'a_card'))
    check('money the last split already spent cannot pay for another', whole('b', 30.00), get('b').amount)
    check('nor can money that reached another account, or another person', whole('other', 317.99), get('other').amount)
    for k, why in (('two', 'two charges it could be'), ('late', 'three days later'), ('early', 'a charge from before it'),
                   ('more', 'a bigger charge'), ('chosen', 'a row somebody filed')):
        check('counted whole: ' + why, round(float(get(k).amount), 2) == 30.00 and get(k).repeat_of_id is None)

    print('\n--- what else reads a split ---')
    fresh()
    for m in range(6, 12):
        arrive(date(2026, m, 1), 4.00 + m / 4)
        add('w%d' % m, 'wallet', date(2026, m, 2), 18.99, 'Spotify')
        add('c%d' % m, 'amex', date(2026, m, 3), round(14.99 - m / 4, 2), 'Spotify')
    db.session.commit()
    run()
    ch = A._detected_recurring(1, today=date(2026, 11, 20))['charges']
    check('one monthly charge at the whole price', len(ch) == 1 and ch[0]['cadence'] == 'monthly'
          and abs(ch[0]['monthly_equivalent'] - 18.99) < 1, ch)
    total = round(sum(a for _t, a, _m in A._spend_rows(1, date(2026, 6, 1), date(2026, 11, 30))), 2)
    check('spending comes to the price paid, six times', total == round(18.99 * 6, 2), total)
    doc = A.TaxDocument(user_id=1, filename='r.pdf', amount=18.99, purchase_date=date(2026, 11, 2))
    hit, why = A._match_receipt_to_bank(doc, 1)
    check('a receipt for the whole price still finds it', hit is not None and hit.id == IDS['w11'], why)

    print('\n--- splits through the syncs ---')

    def eggs(amt):
        arrive(day - timedelta(days=1), amt)
        db.session.commit()

    def state():
        t = row('p1')
        return round(float(t.amount), 2), t.full_amount, t.repeat_of_id

    rest = txn('k1', 'amex', 20.99, 'Netflix', day + timedelta(days=1))
    for label, order in (('PayPal first', ('paypal', 'amex')), ('card first', ('amex', 'paypal'))):
        fresh()
        eggs(6.00)
        for which in order:
            sync(which, added=[pp if which == 'paypal' else rest])
        check(label + ': the two add up to the price', spent() == 26.99
              and state() == (6.00, 26.99, row('k1').id), (spent(), state()))
    sync('paypal', modified=[pp])
    check('PayPal re-sending the whole price does not count it twice', spent() == 26.99
          and state() == (6.00, 26.99, row('k1').id), (spent(), state()))
    sync('paypal', modified=[{**pp, 'amount': 28.99}])
    check('PayPal correcting the price moves the share with it', spent() == 28.99
          and state() == (8.00, 28.99, row('k1').id), (spent(), state()))
    sync('paypal', modified=[pp])
    sync('amex', removed=[{'transaction_id': 'k1'}])
    check('if the card drops its part, the whole price counts again', spent() == 26.99
          and state() == (26.99, None, None), (spent(), state()))
    fresh()
    eggs(6.00)
    sync('paypal', added=[pp])
    before = row('p1').category
    sync('amex', added=[wait])
    check('held at the whole price while pending: a repeat', row('p1').category == 'transfer')
    sync('amex', added=[rest], removed=[{'transaction_id': 'k0'}])
    check('then posted for less: a split, back in its own category', spent() == 26.99
          and state() == (6.00, 26.99, row('k1').id) and row('p1').category == before, (spent(), state()))
    sync('amex', modified=[post])
    check('and the other way round', spent() == 26.99 and row('p1').category == 'transfer'
          and state() == (26.99, None, row('k1').id), (spent(), state()))

    with app.test_client() as c:
        def signed_in():
            fresh()
            g.pop('_login_user', None)
            with c.session_transaction() as s:
                s['_user_id'] = '1'
                s['_fresh'] = True
            eggs(6.00)
            sync('amex', added=[rest])
            sync('paypal', added=[pp])

        def put(**body):
            r = c.put('/api/finance/transactions/%d' % row('p1').id, json=body)
            db.session.expire_all()
            return r.status_code

        signed_in()
        # The edit form always sends the amount and the category back, changed or not.
        ok = put(amount=6.00, category='personal') == 200
        sync('paypal', modified=[pp])
        check('refiling a split keeps it split, now and after a sync', ok and spent() == 26.99
              and state() == (6.00, 26.99, row('k1').id) and row('p1').category == 'personal', (spent(), state()))
        r = c.post('/api/finance/transactions/bulk', json={'spend_ids': [row('p1').id], 'category': 'food'})
        db.session.expire_all()
        check('so does filing it in bulk', r.status_code == 200 and state() == (6.00, 26.99, row('k1').id))
        signed_in()
        ok = put(amount=26.99, category='entertainment') == 200
        sync('paypal', modified=[pp])
        sync('amex', modified=[rest])
        check('typing the whole price back in undoes it for good', ok and state() == (26.99, None, None)
              and spent() == 47.98, (spent(), state()))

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
