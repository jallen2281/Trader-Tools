"""What the Monthly budget card actually renders, run under node.

The figures are tested elsewhere. This is about what a person reads: a plan that cannot be
paid must not show a payoff date, and a name with markup in it must stay text.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.getcwd())
import household_budget as H  # noqa: E402

if not shutil.which('node'):
    print('SKIP: node is not installed, cannot render the template JS')
    raise SystemExit(0)

fails = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


src = io.open(os.path.join(os.getcwd(), 'templates', 'finances.html'), encoding='utf-8').read()
fn = src[src.index('    function hbMonth(ym) {'):src.index('    const HB_LINES = ')]
helpers = '\n'.join(re.search(r'^    const %s = .*$' % n, src, re.M).group(0)
                    for n in ('fmt', 'fmt2', 'esc'))


def render(d):
    js = (helpers + "\nlet HB=null,_h='';"
          "const document={getElementById:()=>({set innerHTML(v){_h=v;}})};\n"
          + fn + '\nrenderHouseholdBudget(' + json.dumps(d)
          + ');\nconsole.log(JSON.stringify(_h));')
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
        f.write(js)
    try:
        r = subprocess.run([shutil.which('node'), f.name], capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
        if r.returncode:
            raise AssertionError('node failed: %s' % (r.stderr or '')[-500:])
        html = json.loads(r.stdout.strip().split('\n')[-1])
    finally:
        os.unlink(f.name)
    text = re.sub(r'&[a-z]+;', ' ', re.sub(r'<[^>]+>', ' ', html))
    return html, re.sub(r'\s+', ' ', text).strip()


def payoff(**kw):
    return {**{'budget': -690, 'minimums': 1176, 'months': None, 'debt_free_on': None,
               'total_interest': None, 'promo_expiries': [], 'short_of_minimums': 1866,
               'status': 'short', 'required': [
                   {'months': 24, 'payment': 2640, 'change_needed': 3330},
                   {'months': 60, 'payment': 1435, 'change_needed': 0}]}, **kw}


def plan(**kw):
    base = {
        'month': '2026-12', 'current': True, 'elapsed': 0.58, 'adjust': 0,
        'income': {'total': 9889, 'irregular_monthly': 445, 'sources': [
            {'name': 'Job', 'monthly': 9889, 'basis': 'average of the last 6 paychecks'}]},
        'bills': {'total': 7236, 'undeclared_total': 227.14,
                  'rows': [{'name': "Tricia's <b>Truck</b>", 'monthly': 650, 'on_card': False}],
                  'undeclared': [{'label': 'BREAD DISB DB', 'monthly': 227.14,
                                  'months_seen': 2}]},
        'everyday': {'has_targets': True, 'planned': 3100, 'actual': 2388, 'average': 4227,
                     'average_months': 3, 'excluded_oneoffs': 0, 'groups': [
                         {'key': 'food', 'label': 'Eating out and food', 'target': 150,
                          'average': 295, 'actual': 0, 'planned': 150, 'status': 'ok'},
                         {'key': 'other', 'label': 'Everything else', 'target': 250,
                          'average': 589, 'actual': 387, 'planned': 250, 'status': 'over'}]},
        'cards': {'balance': 49971, 'untracked': ['PayPal mastercard'], 'months': [
            {'month': '2026-11', 'so_far': False, 'change': 4245,
             'cards': [{'name': 'Amex', 'change': 1594}]},
            {'month': '2026-12', 'so_far': True, 'change': -310,
             'cards': [{'name': 'Amex', 'change': -310}]}]},
        'left_for_cards': -690, 'card_interest': 1000, 'projected_card_change': 1690,
        'everyday_to_hold': 1410, 'payoff': payoff()}
    base.update(kw)
    return base


print('\n--- short: say so, and show no date ---')
html, t = render(plan())
check('the shortfall leads', t.startswith('$690/mo short'), t[:120])
check('no payoff date is claimed', 'they are paid off' not in t, t[:300])
check('the growth is stated', 'grow about $1,690 a month' in t, t[:300])
check('the undeclared loan asks to be added',
      'BREAD DISB DB $227.14' in t and 'Add these as bills' in t, t)
check('a month that grew says grew', 'Nov 2026 grew $4,245' in t, t)
check('a month that shrank says shrank, so far', 'Dec 2026 so far shrank $310' in t, t)
check('over target is called out with the amount', 'over by $137' in t, t)
check('the untracked card is named', 'PayPal mastercard' in t, t)
check('what is missing is shown',
      '2 years $2,640 $3,330/mo' in t and '5 years $1,435 covered' in t, t)
check('markup in a bill name stays text',
      '<b>Truck' not in html and '&lt;b&gt;Truck' in html)
check('nothing leaks as undefined or NaN', not re.search(r'undefined|NaN|null', t), t)

print('\n--- enough: the date ---')
_, t = render(plan(left_for_cards=1810, projected_card_change=-810, adjust=2500, payoff=payoff(
    status='clears', budget=1810, months=41, debt_free_on='2030-05-18', total_interest=23060)))
check('money and date lead', t.startswith('$1,810/mo for the cards.')
      and 'paid off 2030-05-18 (41 months)' in t, t[:200])
check('the change being tried is labelled unsaved', 'not saved +$2,500' in t, t)
check('and nothing says the cards are growing',
      'cards would grow' not in t and 'stop the cards growing' not in t, t)

print('\n--- money left, but not enough of it ---')
LEFT = r'Left for the cards</strong></td><td [^>]*class="(\w+)"'
html, t = render(plan(left_for_cards=527, projected_card_change=183, payoff=payoff(budget=527)))
check('it is not called a shortfall', t.startswith('$527/mo for the cards, which is not enough'), t[:200])
check('and the line is not green', re.search(LEFT, html).group(1) == 'neg', re.search(LEFT, html))
html, _ = render(plan(left_for_cards=1810, payoff=payoff(status='clears', budget=1810, months=41,
                                                        debt_free_on='2030-05-18',
                                                        total_interest=23060)))
check('green once it clears the cards', re.search(LEFT, html).group(1) == 'pos')

print('\n--- edges ---')
_, t = render(plan(everyday_to_hold=-200))
check('a gap too big for everyday cuts says that', 'even at zero' in t, t)
_, t = render(plan(payoff=None, left_for_cards=400))
check('no card balances', '$400/mo left over' in t and 'What it takes' not in t, t)
_, t = render(plan(income={'total': 0, 'sources': [], 'irregular_monthly': 0},
                   bills={'total': 0, 'rows': [], 'undeclared': [], 'undeclared_total': 0},
                   everyday=dict(plan()['everyday'], groups=[])))
check('an empty account is told what to add', 'Add your income and bills' in t, t)

print('\n--- the target form offers the same lines the plan uses ---')
lines = re.findall(r"\['(\w+)','([^']+)'\]",
                   re.search(r'const HB_LINES = (.*);', src).group(1))
check('same keys, same labels, same order', tuple(lines) == H.EVERYDAY_GROUPS, lines)

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL MONTHLY BUDGET RENDER CHECKS PASSED')
