"""Recurring-charge detection.

Pure logic, no database. The negative cases carry most of the weight: a detector that
reports the supermarket as a subscription because someone shops most weeks is worse than no
detector, because everything it says gets ignored.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.getcwd())

import recurring_detector as R  # noqa: E402

fails = []
TODAY = date(2026, 9, 7)


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


def series(label, amount, start, count, every_days, category='subscriptions', drift=0):
    """`drift` shifts each charge slightly, the way real billing slides across weekends."""
    out = []
    for i in range(count):
        d = start + timedelta(days=every_days * i + (i % 2) * drift)
        amt = amount(i) if callable(amount) else amount
        out.append({'posted_at': d, 'amount': amt, 'merchant': label, 'category': category})
    return out


print('\n--- merchant identity survives the noise banks add ---')
same = ['NETFLIX.COM', 'NETFLIX.COM 866-579-7172', 'SQ *NETFLIX.COM', 'NETFLIX.COM  CA']
keys = {R.merchant_key(x) for x in same}
check('one identity across processor prefixes, phone numbers and state tails',
      len(keys) == 1, keys)
check('store numbers do not split a merchant',
      R.merchant_key('WEGMANS #442') == R.merchant_key('WEGMANS #1180'),
      (R.merchant_key('WEGMANS #442'), R.merchant_key('WEGMANS #1180')))
check('terminal ids are stripped',
      R.merchant_key('SPOTIFY P0A1B2C3') == R.merchant_key('SPOTIFY XY99Z1'),
      (R.merchant_key('SPOTIFY P0A1B2C3'), R.merchant_key('SPOTIFY XY99Z1')))
check('genuinely different merchants stay different',
      R.merchant_key('NETFLIX.COM') != R.merchant_key('HULU'),
      (R.merchant_key('NETFLIX.COM'), R.merchant_key('HULU')))
check('empty input is handled', R.merchant_key(None) == '' and R.merchant_key('') == '')

print('\n--- a monthly subscription is found ---')
txns = series('NETFLIX.COM', 15.99, date(2026, 3, 3), 7, 30, drift=1)
[found] = R.detect(txns, today=TODAY)
check('cadence identified as monthly', found['cadence'] == 'monthly', found['cadence'])
check('typical amount is the median', found['typical_amount'] == 15.99, found['typical_amount'])
check('annualised correctly', 190 < found['annual_equivalent'] < 200, found['annual_equivalent'])
check('counted every occurrence', found['occurrences'] == 7, found['occurrences'])
check('still active', found['status'] == 'active', found['status'])
check('predicts the next charge', found['next_expected'] > found['last_seen'])

print('\n--- things that are NOT subscriptions are left alone ---')
groceries = []
for i in range(12):
    groceries.append({'posted_at': date(2026, 6, 1) + timedelta(days=i * 6 + (i % 3)),
                      'amount': 40 + i * 11, 'merchant': 'WEGMANS #442', 'category': 'food'})
check('a shop visited often at varying amounts is not recurring',
      R.detect(groceries, today=TODAY) == [], R.detect(groceries, today=TODAY))
check('two charges are not enough to establish a pattern',
      R.detect(series('ADOBE', 20.0, date(2026, 7, 1), 2, 30), today=TODAY) == [])
irregular = [{'posted_at': date(2026, 1, 5), 'amount': 30, 'merchant': 'X'},
             {'posted_at': date(2026, 2, 20), 'amount': 30, 'merchant': 'X'},
             {'posted_at': date(2026, 5, 9), 'amount': 30, 'merchant': 'X'}]
check('a steady amount at random intervals is not recurring',
      R.detect(irregular, today=TODAY) == [], R.detect(irregular, today=TODAY))
refunds = series('REFUNDER', -9.99, date(2026, 4, 1), 5, 30)
check('refunds and credits are ignored', R.detect(refunds, today=TODAY) == [])

print('\n--- other cadences ---')
for label, days, expect in (('weekly', 7, 'weekly'), ('biweekly', 14, 'biweekly'),
                            ('quarterly', 91, 'quarterly'), ('annual', 365, 'annual')):
    t = series(label.upper() + 'SVC', 25.0, date(2022, 1, 10), 4, days)
    got = R.detect(t, today=TODAY)
    check('%s cadence identified' % label,
          len(got) == 1 and got[0]['cadence'] == expect,
          got[0]['cadence'] if got else 'none found')

print('\n--- a price increase is spotted ---')
rising = series('SPOTIFY', lambda i: 10.99 if i < 5 else 12.99, date(2026, 2, 1), 7, 30)
[sp] = R.detect(rising, today=TODAY)
check('flagged as increased', sp['price_increased'] is True, sp)
check('reports the size of the rise', sp['price_change'] == 2.0, sp['price_change'])
steady = series('HULU', 17.99, date(2026, 2, 1), 7, 30)
check('a stable price is not flagged', R.detect(steady, today=TODAY)[0]['price_increased'] is False)

print('\n--- a charge that stopped is spotted ---')
gone = series('OLDGYM', 45.0, date(2025, 9, 1), 6, 30)     # last charge ~Feb 2026
[g] = R.detect(gone, today=TODAY)
check('marked stopped', g['status'] == 'stopped', g['status'])

print('\n--- findings, and what they exclude ---')
bills = [{'id': 7, 'name': 'Netflix', 'payee': 'NETFLIX.COM'}]
charges = R.detect(series('NETFLIX.COM', 15.99, date(2026, 3, 3), 7, 30), today=TODAY)
check('a charge already declared as a bill raises nothing',
      R.findings(charges, bills) == [], R.findings(charges, bills))
check('the same charge with no bill is reported as undeclared',
      [f['kind'] for f in R.findings(charges, [])] == ['undeclared'],
      R.findings(charges, []))
R.annotate_matches(charges, bills)
check('annotate_matches links a charge to its declared bill',
      charges[0].get('matched_bill_id') == 7, charges[0].get('matched_bill_id'))
R.annotate_matches(charges, [])
check('and clears it when no bill covers it',
      charges[0].get('matched_bill_id') is None, charges[0].get('matched_bill_id'))
check('a dismissed charge stays quiet',
      R.findings(charges, [], decisions={charges[0]['merchant_key']: 'dismissed'}) == [])
check('one linked by hand also stays quiet',
      R.findings(charges, [], decisions={charges[0]['merchant_key']: 'linked'}) == [])

print('\n--- an annual renewal is flagged before it lands ---')
soon = series('AMZNPRIME', 139.0, date(2022, 9, 20), 4, 365)
f = R.findings(R.detect(soon, today=TODAY), [])
kinds = {x['kind'] for x in f}
check('renewal_due raised for an annual charge coming up', 'renewal_due' in kinds, kinds)
far = series('DOMAINCO', 22.0, date(2022, 2, 1), 4, 365)
check('an annual charge months away is not nagged about',
      'renewal_due' not in {x['kind'] for x in R.findings(R.detect(far, today=TODAY), [])})

print('\n--- one company, two services ---')
FI = {'id': 30, 'name': 'Google Fi', 'payee': 'Google Fi'}
ONE = {'id': 23, 'name': 'Google One', 'payee': 'Google One'}
google = R.detect(series('Google Fi', 168.24, date(2026, 4, 1), 5, 30)
                  + series('Google One', 19.99, date(2026, 4, 10), 5, 30)
                  + series('Google Play', 4.99, date(2026, 4, 20), 5, 30), today=TODAY)
for order in ([FI, ONE], [ONE, FI]):
    R.annotate_matches(google, order)
    got = {c['merchant_key']: c['matched_bill_id'] for c in google}
    check('each goes to its own bill, whichever is listed first',
          got['GOOGLE FI'] == 30 and got['GOOGLE ONE'] == 23, got)
    check('a third one is not given to either', got['GOOGLE PLAY'] is None, got)


def named(merchant, *bills, category='debt'):
    return (R.bill_matches({'merchant_key': R.merchant_key(merchant), 'category': category},
                           list(bills)) or {}).get('id')


check('a first word still finds the only bill it could be',
      named('WATERCRESS FIN', {'id': 8, 'name': 'Roof Loan', 'payee': 'Watercress'}, FI, ONE) == 8)
check('the whole name beats a first word listed earlier',
      named('Progressive Auto', {'id': 1, 'name': 'Home', 'payee': 'Progressive Homesite'},
            {'id': 2, 'name': 'Progressive Auto'}) == 2)

print('\n--- a card is not the store it is named after ---')
VISA = {'id': 6, 'name': 'Costco Visa', 'payee': 'Citi', 'pays_card': True}
check('shopping at Costco is not the Costco Visa payment',
      named('Costco', VISA, category='personal') is None)
check('a payment to it still is', named('CITI AUTOPAY', VISA, category='transfer') == 6)

print('\n--- fuel and shopping at one store are two things ---')
check('the description says which', R.at_the_pump('Costco', 'COSTCO GAS #442'))
check('shopping there is not fuel', not R.at_the_pump('Costco', 'COSTCO WHSE #442'))
check('a fuel company is not a store with a pump',
      not R.at_the_pump('Lansing Ice and Fuel', 'LANSING ICE AND FUEL GAS DELIVERY'))
check('nor is a word that only starts the same', not R.at_the_pump('Costco', 'COSTCO GASKETS'))
check('a missing merchant or description is handled',
      not R.at_the_pump(None, 'SHELL GAS') and not R.at_the_pump('Costco', None))
fuel = [{'posted_at': date(2026, 4, 1) + timedelta(days=7 * i), 'amount': 50.0,
         'merchant': 'Sams Club', 'description': 'SAMS CLUB GAS', 'category': 'transportation'}
        for i in range(20)]
food = [{'posted_at': date(2026, 4, 3) + timedelta(days=7 * i), 'amount': 20.0,
         'merchant': 'Sams Club', 'description': 'SAMS CLUB #81', 'category': 'food'}
        for i in range(20)]
both = {c['merchant_key']: c for c in R.detect(fuel + food, today=TODAY)}
check('each is measured on its own', set(both) == {'SAMS CLUB', 'SAMS CLUB GAS'}
      and both['SAMS CLUB']['typical_amount'] == 20.0
      and both['SAMS CLUB GAS']['typical_amount'] == 50.0, both)
check('and the fuel says so', both.get('SAMS CLUB GAS', {}).get('label') == 'Sams Club gas', both)

print('\n--- weekly trips are not a subscription, however regular ---')
tanks = [83.10, 95.59, 96.80, 92.71, 110.02, 104.37, 85.89, 93.01, 94.64, 101.17, 79.70, 79.07]
trips = series('Costco Gas', lambda i: tanks[i], date(2026, 6, 10), 12, 8, 'transportation')
check('fill-ups a few dollars apart are trips', R.detect(trips, today=TODAY) == [],
      R.detect(trips, today=TODAY))
lessons = series('Piano Lessons', lambda i: 40.0 if i % 4 else 45.0, date(2026, 6, 10), 12, 7)
check('a weekly charge that is usually the same figure still counts',
      [c['cadence'] for c in R.detect(lessons, today=TODAY)] == ['weekly'])
power = series('City Power', lambda i: 100.0 + i * 3.17, date(2026, 2, 1), 7, 30, 'utilities')
check('a monthly bill may change every time',
      [c['cadence'] for c in R.detect(power, today=TODAY)] == ['monthly'])

print('\n--- switching to a yearly plan is not a price rise ---')
plan = series('Google One', 19.99, date(2026, 4, 10), 5, 30) + [
    {'posted_at': date(2026, 8, 24), 'amount': 99.09, 'merchant': 'Google One',
     'category': 'other', 'months': 12}]
[y] = R.detect(plan, today=TODAY)
check('it is read as yearly', (y['cadence'], y['typical_amount']) == ('annual', 99.09), y)
check('costing less a year than before', not y['price_increased'] and y['price_change'] < 0, y)
check('next expected a year on', y['next_expected'] == '2027-08-24', y['next_expected'])
[late] = R.detect(plan, today=date(2027, 6, 1))
check('and not called stopped in the meantime', late['status'] == 'active', late['status'])
dear = plan[:-1] + [dict(plan[-1], amount=400.0)]
check('a yearly plan that costs more than the months did is',
      R.detect(dear, today=TODAY)[0]['price_increased'] is True)
unmarked = plan[:-1] + [dict(plan[-1], months=None)]
check('an unexplained jump is still reported',
      R.detect(unmarked, today=TODAY)[0]['price_increased'] is True)

print('\n--- ordering puts the expensive problems first ---')
mixed = (series('BIGSVC', 99.0, date(2026, 3, 1), 6, 30)
         + series('TINYSVC', 2.0, date(2026, 3, 2), 6, 30))
f = R.findings(R.detect(mixed, today=TODAY), [])
check('the costlier undeclared subscription is listed first',
      f[0]['amount'] > f[1]['amount'], [(x['title'], x['amount']) for x in f])

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for x in fails:
        print('  - ' + x)
    sys.exit(1)
print('ALL RECURRING DETECTION CHECKS PASSED')
