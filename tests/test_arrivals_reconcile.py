"""Money that arrived unnamed can be matched to income already entered, or said to be what it is.

Written from a real list: fourteen deposits under "counts as neither income nor spending",
eleven of them PayPal payments for eggs already entered by hand. Nothing on the page could be
clicked. The only filing the deposit form offered, naming the income source, took a deposit
off the list and left it filed as a transfer -- still counted nowhere, only now unseen.
"""
import os
import sys
import tempfile
from datetime import date

TMP = tempfile.mkdtemp(prefix='arrive_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'a.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
os.environ['TT_BACKGROUND_JOBS'] = '0'
sys.path.insert(0, os.getcwd())

from flask import g                                # noqa: E402

import app as A                                    # noqa: E402

db, D = A.db, A.PlaidDeposit
fails = []
EGGS, REALTY, JOB = 15, 14, 9


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


class Browser:
    """One person's browser. The test holds an app context open, and the login is cached on
    it, so without dropping that every request would be made as whoever asked first."""

    def __init__(self, uid=None):
        self.c = A.app.test_client()
        if uid:
            with self.c.session_transaction() as s:
                s['_user_id'], s['_fresh'] = str(uid), True

    def __getattr__(self, verb):
        def call(*a, **kw):
            if g:
                g.pop('_login_user', None)
            return getattr(self.c, verb)(*a, **kw)
        return call


ME, THEM, NOBODY = Browser(1), Browser(2), Browser()


def day(md):
    return date(2026, int(md[:2]), int(md[3:]))


def bank(i, md, amt, desc, uid=1, acct='wallet', pfc='TRANSFER_IN', kind='transfer_in', **kw):
    db.session.add(D(id=i, user_id=uid, external_id='plaid:%d' % i, plaid_account_id=acct,
                     posted_at=day(md), amount=amt, description=desc, kind=kind, source='plaid',
                     pfc_primary=pfc, **kw))


def hand(i, md, amt, who, uid=1, src=EGGS, desc='Egg sales', **kw):
    db.session.add(D(id=i, user_id=uid, external_id='manual:%d' % i, posted_at=day(md), amount=amt,
                     description=desc, merchant=who, kind='income', source='manual',
                     income_source_id=src, entity_id=1, **kw))


def fresh():
    with A.app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        for uid in (1, 2):
            db.session.add(A.User(id=uid, google_id='g%d' % uid, email='u%d@x.com' % uid, name='U',
                                  role='admin', privacy_consent_at=A.datetime.utcnow(),
                                  privacy_consent_version=A.CONSENT_VERSION))
        db.session.flush()
        db.session.add_all([A.Entity(id=1, user_id=1, name='Farm', kind='farm', tax_form='Schedule F'),
                            A.Entity(id=2, user_id=1, name='Personal', kind='personal')])
        db.session.flush()
        for sid, name, ent in ((EGGS, 'Chicken Tales', 1), (REALTY, 'Realty', 2)):
            db.session.add(A.IncomeSource(id=sid, user_id=1, name=name, owner='me', tax_form='none',
                                          type='self_employed', irregular=True, annual_salary=0,
                                          estimated_annual=0, active=True, entity_id=ent))
        db.session.add_all([
            A.PlaidAccount(user_id=1, item_id=1, account_id='wallet', name='PayPal', type='depository',
                           subtype='paypal'),
            A.PlaidAccount(user_id=1, item_id=1, account_id='chk', name='Checking', type='depository',
                           subtype='checking')])
        db.session.commit()


def get(i):
    x = db.session.get(D, i)
    return (x.kind, x.income_source_id, x.settles_deposit_id, x.income_event_id, bool(x.kind_locked))


def waiting():
    r = ME.get('/api/finance/entities/report?year=2026').get_json()['unpaired_arrivals']
    return {a['id']: (a['match'] or {}).get('tie') for a in r['arrivals']}


def income(sid=EGGS):
    return db.session.get(A.IncomeSource, sid).received_between(date(2026, 1, 1), date(2026, 12, 31))


def post(*items, who=ME):
    r = who.post('/api/finance/deposits/reconcile', json={'items': list(items)})
    db.session.expire_all()
    return r.status_code, r.get_json()


def match(i, tie):
    return {'id': i, 'as': 'match', 'tie': tie}


print('\n--- the real list ---')
fresh()
REAL = ((200, '12-17', 6.00, 'Chris Smith', 196), (201, '12-15', 4.50, 'aaron chandler', 197),
        (202, '12-05', 7.50, 'Chris Smith', 198), (203, '11-20', 7.50, 'Chris Smith', 199),
        (204, '11-13', 4.00, 'Scott Arlen', 121), (205, '11-12', 4.50, 'aaron chandler', 87),
        (206, '11-06', 7.50, 'Chris Smith', 86), (207, '11-06', 4.50, 'aaron chandler', 85),
        (208, '10-22', 12.00, 'mark groisman', 70), (210, '10-09', 6.00, 'Chris Smith', 66))
with A.app.app_context():
    for i, md, amt, who, _ in REAL:
        bank(i, md, amt, 'Payment from ' + who)
    bank(209, '10-16', 4.37, 'Payment from aaron chandler')       # PayPal kept 13 cents
    bank(211, '09-28', 5.00, 'Payment from aisle')
    bank(212, '09-25', 0.01, 'Payment from aisle')
    bank(30, '06-22', 371.05, 'Mobile Check Deposit', acct='chk')
    for i, md, amt, who in ((66, '10-09', 6.00, 'Chris'), (65, '10-12', 12.00, 'Meimei'),
                            (69, '10-16', 4.50, 'Aaron Chandler'), (71, '10-17', 15.00, 'Meimei'),
                            (88, '10-18', 15.00, 'Meimei'), (70, '10-22', 12.00, 'Mark G'),
                            (85, '11-06', 4.50, 'Aaron Chandler'), (86, '11-06', 7.50, 'Chris'),
                            (87, '11-12', 4.50, 'Aaron Chandler'), (121, '11-13', 4.00, 'Scott Arlen'),
                            (199, '11-20', 7.50, 'Chris'), (169, '11-25', 10.00, 'Meimei'),
                            (198, '12-04', 7.50, 'Chris'), (197, '12-15', 4.50, 'Aaron Chandler'),
                            (196, '12-17', 6.00, 'Chris'), (195, '12-18', 6.00, 'LW Cleaning contractor')):
        hand(i, md, amt, who)
    db.session.commit()
    w, before = waiting(), income()
    check('fourteen are waiting', len(w) == 14, len(w))
    for i, _md, _amt, who, tie in REAL:
        check('#%d %s is offered its own entry' % (i, who), w[i] == 'deposit:%d' % tie, w[i])
    check('a different amount is not suggested', w[209] is None, w[209])
    check('nor is anything for money nobody entered', w[211] is None and w[212] is None and w[30] is None, w)
    d = ME.get('/api/finance/deposits/209/matches').get_json()
    check('but opening it lists the nearest entry first', d['candidates'][0]['tie'] == 'deposit:69'
          and d['likely'] is None and d['deposit']['waiting'], d['candidates'][:2])
    check('with the account it landed in', d['deposit']['account_name'] and 'PayPal' in d['deposit']['account_name'])
    code, body = post(*[match(i, w[i]) for i in w if w[i]])
    check('all ten match in one go', code == 200 and body['changed'] == 10, body)
    check('each as the arrival of income already entered', all(get(i) == ('income', EGGS, t, None, True)
          for i, _m, _a, _w, t in REAL), [get(r[0]) for r in REAL])
    post(match(209, 'deposit:69'))
    post({'id': 211, 'as': 'refund'}, {'id': 212, 'as': 'refund'})
    check('the $4.37 one by hand, the two reimbursements, and one cheque is left', waiting() == {30: None}, waiting())
    check('and not a cent of income was counted twice', income() == before == 126.50, (income(), before))
    left = {r['tie'] for r in A._recorded_income(1)}
    check('matched entries are no longer offered', left == {'deposit:%d' % i for i in (65, 71, 88, 169, 195)}, left)

print('\n--- what is and is not suggested ---')
fresh()
with A.app.app_context():
    db.session.add_all([
        A.IncomeEvent(id=3, user_id=1, income_source_id=REALTY, date=day('11-04'), gross_amount=1690.40,
                      description='Hume blvd'),
        A.IncomeEvent(id=4, user_id=2, income_source_id=REALTY, date=day('09-01'), gross_amount=77.00)])
    bank(1, '11-09', 1690.40, 'Mobile Check Deposit', acct='chk')
    bank(2, '05-01', 6.00, 'Payment from Chris Smith')
    hand(20, '05-01', 6.00, 'Somebody Else')
    bank(3, '05-20', 8.00, 'Mobile Check Deposit')
    hand(21, '05-28', 8.00, 'Pat')
    bank(4, '06-01', 9.00, 'Mobile Check Deposit')
    hand(22, '06-01', 9.00, 'Pat')
    hand(23, '06-01', 9.00, 'Lee', src=REALTY, desc='Referral')
    bank(5, '07-01', 5.00, 'Payment from Chris Smith')
    bank(6, '07-03', 5.00, 'Payment from Chris Smith')
    hand(24, '07-04', 5.00, 'Chris')
    bank(7, '08-01', 5.00, 'Payment from Chris Smith')
    hand(25, '08-01', 5.00, 'Pat Chris Lane')
    hand(26, '08-02', 5.00, None)
    bank(8, '09-01', 77.00, 'Mobile Check Deposit')
    bank(9, '09-10', 33.00, 'Mobile Check Deposit')
    hand(27, '09-10', 33.00, 'Pat', uid=2, src=None)
    db.session.commit()
    w = waiting()
    for i, tie, why in ((1, 'event:3', 'a logged commission, five days before its cheque cleared'),
                        (2, None, 'not an entry that names somebody else'),
                        (3, None, 'not one eight days away'),
                        (4, None, 'not when two kinds of income fit equally well'),
                        (5, None, 'not when a nearer deposit has the only entry'),
                        (6, 'deposit:24', 'the nearer of two deposits gets the entry'),
                        (7, 'deposit:25', 'a name in common before anything'),
                        (8, None, "not somebody else's logged payment"),
                        (9, None, "not somebody else's entry")):
        check(why, w[i] == tie, w[i])

    print('\n--- every way out, and back ---')
    was = income(REALTY)
    code, _ = post(match(1, 'event:3'))
    check('a logged payment is matched and counts once', code == 200 and income(REALTY) == was
          and get(1) == ('income', REALTY, None, 3, True), (get(1), income(REALTY)))
    d = ME.get('/api/finance/deposits/1/matches').get_json()
    check('opened again, it shows what it is matched to', d['deposit']['tie'] == 'event:3'
          and d['candidates'][0]['tie'] == 'event:3' and not d['deposit']['waiting'], d['deposit'])
    check('no second deposit can claim that payment', post(match(8, 'event:3'))[0] == 400 and get(8)[3] is None)
    eggs = income()
    post({'id': 3, 'as': 'income', 'income_source_id': EGGS})
    check('income never entered is counted', income() == round(eggs + 8.00, 2) and 3 not in waiting(), income())
    post({'id': 3, 'as': 'refund'})
    check('changing it to a refund takes it back out', income() == eggs and get(3) == ('refund', None, None, None, True), get(3))
    post({'id': 3, 'as': 'own_account'})
    check('or to your own money', get(3)[0] == 'own_account' and 3 not in waiting())
    post({'id': 1, 'as': 'clear'}, {'id': 3, 'as': 'clear'})
    check('undo puts them back on the list as the bank sent them', {1, 3} <= set(waiting())
          and get(1) == get(3) == ('transfer_in', None, None, None, False), (get(1), get(3)))
    check('and the commission is suggested again', waiting()[1] == 'event:3')

    print('\n--- refusals ---')
    snap = {x.id: get(x.id) for x in D.query.all()}
    for why, items, who, want in (
            ('a deposit that is not yours', [{'id': 2, 'as': 'refund'}], THEM, 404),
            ("somebody else's entry", [match(9, 'deposit:27')], ME, 400),
            ("somebody else's logged payment", [match(8, 'event:4')], ME, 400),
            ('a hand entry as the deposit', [match(20, 'deposit:21')], ME, 400),
            ('a bank deposit as the entry', [match(2, 'deposit:3')], ME, 400),
            ('income from nowhere', [{'id': 2, 'as': 'income'}], ME, 400),
            ('a match with nothing chosen', [{'id': 2, 'as': 'match'}], ME, 400),
            ('an unknown word', [{'id': 2, 'as': 'gift'}], ME, 400),
            ('an unknown deposit', [{'id': 999, 'as': 'refund'}], ME, 404),
            ('an empty list', [], ME, 400),
            ('a list of the wrong things', [7], ME, 400),
            ('two deposits for one entry', [match(5, 'deposit:24'), match(6, 'deposit:24')], ME, 400),
            ('a good one beside a bad one', [{'id': 2, 'as': 'refund'}, {'id': 3, 'as': 'gift'}], ME, 400)):
        code, body = post(*items, who=who)
        check(why + ' is refused, and nothing changes', code == want and body.get('error')
              and snap == {x.id: get(x.id) for x in D.query.all()}, (code, body))
    check('signed out, neither route answers', NOBODY.get('/api/finance/deposits/2/matches').status_code == 401
          and NOBODY.post('/api/finance/deposits/reconcile', json={'items': []}).status_code == 401)
    check('nobody else can open your deposit', THEM.get('/api/finance/deposits/2/matches').status_code == 404)

    print('\n--- naming the source in the older form counts it too ---')
    eggs = income()
    r = ME.put('/api/finance/deposits/2', json={'income_source_id': EGGS})
    db.session.expire_all()
    check('from the deposit form', r.status_code == 200 and get(2)[0] == 'income'
          and income() == round(eggs + 6.00, 2), (get(2), income()))
    ME.put('/api/finance/deposits/3/attribute', json={'income_source_id': EGGS})
    db.session.expire_all()
    check('and from the attribute route', get(3)[0] == 'income' and income() == round(eggs + 14.00, 2), income())
    ME.put('/api/finance/deposits/4', json={'income_source_id': None, 'description': 'x'})
    db.session.expire_all()
    post({'id': 5, 'as': 'refund'})
    ME.put('/api/finance/deposits/5', json={'income_source_id': None, 'description': 'x'})
    db.session.expire_all()
    check('a refund saved with no source stays a refund', get(5)[0] == 'refund')
    ME.put('/api/finance/deposits/5', json={'income_source_id': EGGS})
    db.session.expire_all()
    check('a refund given a source becomes income', get(5)[:2] == ('income', EGGS), get(5))
    check('saving that form without naming one changes nothing', get(4) == snap[4] and 4 in waiting(), get(4))

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL ARRIVAL RECONCILING CHECKS PASSED')
