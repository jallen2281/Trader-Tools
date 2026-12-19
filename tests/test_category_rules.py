"""A payee the matcher does not know becomes 'other', and 'other' is where money hides.

On the real household book 'other' was $15,503.72 -- the second-largest category of all,
behind housing -- and most of it was not miscellaneous at all:

    $6,207.76  UWM / UNITEDWHOLESALE    the mortgage, under the servicer's name
    $3,826.86  interest, three wordings  a $10,048.95/yr rate, invisible
    $2,132.11  ASU tuition + fees        a recurring $515/mo with nowhere to go
    $1,270.00  SoFi Securities, Kraken   money invested, counted as spent
       $29.00  LATE FEE                  the cost of carrying the debt

None of it was a mystery; the keyword list had simply never been told. The mortgage rule
looked for the word 'mortgage' and the lender is called UWM, so four identical $3,103.88
payments landed in 'other' and only the two that were hand-corrected ever read as housing.

So this file pins the payees that actually occur, and -- more importantly -- the ORDER
traps, because the rules are first-match-wins and a new category placed carelessly steals
rows from an older one. 'student loan' is debt service, not education.
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='catrules_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 't.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
sys.path.insert(0, os.getcwd())

import app as A  # noqa: E402

fails = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


def guess(desc, want):
    got = A._guess_spend_category(desc)
    check('%-40s -> %-14s' % (repr(desc)[:40], want), got == want, got)


print('\n--- the mortgage, under every name the bank writes it ---')
# Both spellings appear in one 139-day feed: the servicer renamed itself mid-stream.
for d in ('UWM', 'UNITEDWHOLESALE', 'UWM MORTGAGE PYMT', 'Unitedwholesale Mtg'):
    guess(d, 'housing')
guess('RENT PAYMENT', 'housing')          # the old generic rule still works

print('\n--- interest and fees are debt, not miscellany ---')
for d in ('Interest Charge on Purchases', 'INTEREST CHARGED TO STANDARD PURCH',
          'INTEREST CHARGE:PURCHASES', 'LATE FEE'):
    guess(d, 'debt')

print('\n--- investing is moving money, not spending it ---')
for d in ('SOFI SECURITIES', 'Sofi Securities LLC', 'Kraken', 'KRAKEN.COM'):
    guess(d, 'transfer')
check('and the category it lands in is excluded from spending',
      'transfer' in A.NON_SPEND_CATEGORIES)

print('\n--- tuition has a category of its own ---')
check("'education' is a real household category", 'education' in A.HOUSEHOLD_CATEGORIES)
check('and is accepted on save', 'education' in A.BUDGET_CATEGORIES)
check('it is NOT excluded from spending -- tuition is a real cost',
      'education' not in A.NON_SPEND_CATEGORIES)
for d in ('ASU STUDENT ACCOUNTSTEMPE', 'NBS-ASU SERVICE FEE', 'FALL TUITION',
          'UNIV BURSAR OFFICE'):
    guess(d, 'education')

print('\n--- the order traps ---')
# Every one of these would be wrong if a rule were moved. They are the reason the
# education rule sits after debt and carries no bare 'student' or 'college'.
guess('STUDENT LOAN PAYMENT', 'debt')         # education must not claim debt service
guess('NELNET STUDENT LOAN', 'debt')
guess('COLLEGE STATION SHELL', 'transportation')   # a place name, not a school
guess('CASUAL DINING GRILL', 'other')         # 'asu' hides inside 'casual'
guess('ASURION TECH REPAIR', 'other')         # and inside 'Asurion'
# A card payment still beats everything, including the new interest words: the payment
# settles purchases already counted, while the interest is a new cost.
guess('AMEX EPAYMENT', 'transfer')
guess('PAYMENT TO CHASE CARD ENDING IN 4831', 'transfer')
check('and the dedicated card-payment check agrees',
      A._looks_like_card_payment('PAYMENT TO CHASE CARD ENDING IN 4831'))
check('while an interest charge is not a card payment',
      not A._looks_like_card_payment('Interest Charge on Purchases'))

print('\n--- the bank abbreviates PAYMENT, and the matcher reads it ---')
# 'PYMT' and 'PMT' are the same word. Two Capital One card payments spelled this way
# matched nothing, so Plaid's LOAN_PAYMENTS won and they filed as negative 'debt' rows.
for d in ('CAPITAL ONE ONLINE PYMT', 'CAPITAL ONE MOBILE PYMT', 'CAPITAL ONE AUTOPAY PYMT'):
    check('%-28s is a card payment' % d, A._looks_like_card_payment(d))
    guess(d, 'transfer')
# And the half of this that matters more: the abbreviation must NOT make everything a card
# payment. The mortgage is written 'UWM MORTGAGE PYMT' on this very feed, and normalising
# it to 'uwm mortgage payment' must still leave it as housing -- the wordings above are
# specific for exactly this reason.
for d in ('UWM MORTGAGE PYMT', 'Unitedwholesale Mtg PYMT'):
    check('%-28s is NOT a card payment' % d, not A._looks_like_card_payment(d))
    guess(d, 'housing')
check('nor is a loan payment', not A._looks_like_card_payment('NELNET LOAN PMT'))
guess('NELNET LOAN PMT', 'debt')
check('nor an insurance premium', not A._looks_like_card_payment('STATE FARM INS PYMT'))

print('\n--- a balance transfer is moved debt, and its fee is not ---')
for d in ('BALANCE TRANSFER', 'Balance Transfer AMERICAN EXPRESS', 'BALCON AUTHORIZATION',
          'BALCON', 'BAL CON POSTED', 'BALANCE CONSOLIDATION'):
    check('%-34s moves debt' % d, A._looks_like_balance_transfer(d))
    guess(d, 'transfer')
check('the fee is a real cost', not A._looks_like_balance_transfer('BALANCE TRANSFER FEE'))
for d in ('EL BALCON RESTAURANT', 'BALCONY RAILING CO', 'BALCON FEE', 'BALANCE BIKES', 'BAL CONTRACTING', ''):
    check('%-34s does not' % (d or '(blank)'), not A._looks_like_balance_transfer(d))
guess('BALANCE TRANSFER FEE', 'debt')

print('\n--- a description that names an account outranks Plaid ---')
# Plaid's category is consulted BEFORE the keyword rules and is usually better, but it
# cannot know which way money moved between two of his own accounts. It called "Online
# Transfer to CHK ...0849" a LOAN_PAYMENT -- truthy, so the rules never ran -- and $550 of
# internal movement counted as debt service.
for d in ('Online Transfer to CHK ...0849 transaction', 'PAYPAL INST XFER PPCR CC REPAYME',
          'ONLINE TRANSFER TO SAV 3808', 'Internal Transfer', 'BANK TRANSFER'):
    check('%-42s moves between accounts' % d[:42], A._looks_like_account_transfer(d))
# And the half that keeps this from eating the ledger: a payee is not an account. Every one
# of these would become a transfer if the words were any looser, and three of them are
# real rows from this feed.
for d in ('DTE ENERGY AUTOPAY', 'WATERCRESS FIN G', 'COMMUNITY CHOICE', 'UWM MORTGAGE PYMT',
          'Interest Charge on Purchases', 'ASU STUDENT ACCOUNTSTEMPE'):
    check('%-42s is NOT an internal transfer' % d, not A._looks_like_account_transfer(d))
# Not asserted here, and worth knowing: _guess_spend_category alone answers 'transfer' for
# "DTE ENERGY AUTOPAY", because 'autopay' sits in the transfer rule and that rule runs
# first. On the Plaid path it never matters -- RENT_AND_UTILITIES wins before the keywords
# are consulted -- but a CSV import of that row would misfile it. Pinning either answer
# would be wrong: 'transfer' enshrines the wart, 'utilities' claims a fix that is not here.

print('\n--- an unknown payee still falls through to other, honestly ---')
for d in ('SP FLUENTPET 9483', 'BRIGHTON REC AREA', 'MUDFLAP'):
    guess(d, 'other')

print("\n--- Plaid's 'other' is not an answer, and must not silence the rules ---")
# The whole point of the 2026-11-05 mortgage rule, and the reason it did nothing. Plaid's
# category wins when it says something; 'other' says nothing -- it is where BANK_FEES,
# TRANSFER_OUT, GENERAL_SERVICES and every unmapped primary land -- but it is truthy, so
# `category_for(txn) or guess(...)` took it as a verdict. _guess_spend_category('UWM')
# returned 'housing', verified in the running pod, and the very next sync still filed
# $3,103.88 of mortgage into 'other'.
check("Plaid 'other' yields to a keyword that knows the payee",
      A._resolve_category('other', 'UWM') == 'housing', A._resolve_category('other', 'UWM'))
check('same for the servicer\'s other spelling',
      A._resolve_category('other', 'Unitedwholesale Mtg') == 'housing')
check('and for the interest wordings',
      A._resolve_category('other', 'Interest Charge on Purchases') == 'debt')
check('and for tuition',
      A._resolve_category('other', 'NBS-ASU SERVICE FEE') == 'education')
# But Plaid still wins wherever it is specific: it reads the merchant, we read a string.
check('a specific Plaid category still beats the keywords',
      A._resolve_category('food', 'UWM') == 'food', A._resolve_category('food', 'UWM'))
check('even when the keywords would have said something else',
      A._resolve_category('healthcare', 'SPEEDWAY 44411') == 'healthcare')
check('no Plaid category at all falls back to the keywords',
      A._resolve_category(None, 'DTE ENERGY') == 'utilities')
check('and an unknown payee with no Plaid category is still honestly other',
      A._resolve_category(None, 'ZZQ MYSTERY VENDOR') == 'other')
check("'other' on both sides stays other",
      A._resolve_category('other', 'ZZQ MYSTERY VENDOR') == 'other')

print('\n--- every rule names a category that exists ---')
for cat, keys in A.SPEND_CATEGORY_RULES:
    check('rule %-16s targets a real category' % cat, cat in A.BUDGET_CATEGORIES, cat)
    check('rule %-16s has no empty keyword' % cat,
          all(k and k.strip() for k in keys), keys)

print('\n--- the UI offers what the server accepts ---')
# A category the server files rows into but the dropdown never lists is a row the user
# cannot re-file by hand, which is how 'other' grew in the first place.
import re  # noqa: E402
with open(os.path.join('templates', 'finances.html'), encoding='utf-8') as fh:
    html = fh.read()
m = re.search(r'const BUDGET_CATS = \[(.*?)\]', html)
check('the template declares BUDGET_CATS', bool(m))
if m:
    offered = set(re.findall(r"'([a-z_]+)'", m.group(1)))
    # 'transfer' is deliberately absent: it is set by choosing a destination, not picked.
    missing = (set(A.HOUSEHOLD_CATEGORIES) - {'transfer'}) - offered
    check('every household category is offered in the dropdown', not missing, missing)
    check('and the dropdown invents none', not (offered - set(A.BUDGET_CATEGORIES)),
          offered - set(A.BUDGET_CATEGORIES))

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL CATEGORY RULE CHECKS PASSED')
