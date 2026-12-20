"""What the Books table actually renders, run under node.

The Python suites prove the API returns actual, projected and a pace verdict. None of them
can see which of those numbers reaches the screen or what it gets captioned, and that is
the whole risk here: the figures are only an improvement if a measured total is never
labelled as a forecast, and if a book with a young bank feed is never captioned as behind.
Getting that wrong would reintroduce the original complaint in a new place.

So this extracts renderEntities from the template, runs it under node against the shapes
_entity_report really returns, and asserts on the rendered text.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.getcwd())

if not shutil.which('node'):
    print('SKIP: node is not installed, cannot render the template JS')
    raise SystemExit(0)

fails = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


TPL = os.path.join(os.getcwd(), 'templates', 'finances.html')
src = io.open(TPL, encoding='utf-8').read()
start = src.index('    function renderEntities(rep) {')
end = src.index('    function openEntity(e) {')
render_fn = src[start:end]


def helper(decl):
    """Lift a helper's real definition out of the template.

    Hand-written stand-ins are worse than no test: the first draft of this file declared
    fmt as '$' + Math.round(n), which renders a loss as "$-2,266" where the page renders
    "-$2,266". Every assertion about a negative number was then checking the harness
    instead of the product. So the helpers come from the template itself and cannot drift
    from what ships.
    """
    i = src.index('    const %s = ' % decl)
    return src[i:src.index('\n', i)].strip()


def render(rep):
    harness = (
        '\n'.join(helper(d) for d in ('fmt', 'fmt2', 'esc', 'attrJson')) + '\n'
        "let _html='';\n"
        "const document={getElementById:()=>({set innerHTML(v){_html=v;},"
        "get innerHTML(){return _html;}})};\n"
        + render_fn +
        "\nrenderEntities(" + json.dumps(rep) + ");\n"
        "const text=_html.replace(/<[^>]+>/g,' ').replace(/&middot;/g,'.')"
        ".replace(/&mdash;/g,'-').replace(/&[a-z]+;/g,' ').replace(/\\s+/g,' ').trim();\n"
        "console.log(JSON.stringify({html:_html, text}));\n"
    )
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
        f.write(harness)
        path = f.name
    try:
        out = subprocess.run([shutil.which('node'), path], capture_output=True, text=True,
                             encoding='utf-8', errors='replace')
        if out.returncode != 0:
            raise AssertionError('node failed: %s' % (out.stderr or '')[-500:])
        d = json.loads(out.stdout.strip().split('\n')[-1])
        return d['html'], d['text']
    finally:
        os.unlink(path)


def body(text):
    """Just the table rows -- the legend below them explains what "vs pace" means, so a
    naive search for that phrase matches the explanation on every single render."""
    return text.split('The bold figure on each line')[0]


def pace(**kw):
    p = {'actual': 0.0, 'projected': 0.0, 'measured': 0.0, 'planned_projected': 0.0,
         'expected_to_date': 0.0, 'actual_to_date': 0.0, 'variance': 0.0,
         'variance_pct': None, 'comparable': False, 'measured_from': None,
         'partial_history': False, 'sources_unmeasured': [], 'days_elapsed': 303,
         'days_in_year': 365, 'fraction_elapsed': 0.8301,
         'expected_basis': 'gross', 'planned_net_projected': 0.0,
         'records_through': None, 'stale_periods': 0.0, 'records_stale': False}
    p.update(kw)
    return p


def span(total=0.0, days=303, frm='2026-01-01', through='2026-10-30', thin=False):
    return {'total': total, 'annualized': None, 'covered_from': frm,
            'covered_through': through, 'days_covered': days, 'days_in_year': 365,
            'partial_history': frm != '2026-01-01', 'thin': thin}


def conflict(miles=226.0, deduction=167.05, vehicles=('2024 Silverado 2500',),
             rows=1, total=163.87, cats=('biz_car_truck',),
             labels=('Car and truck, actual expenses (not with standard mileage)',)):
    return {'miles': miles, 'mileage_deduction': deduction, 'vehicles': list(vehicles),
            'expense_rows': rows, 'expense_total': total, 'categories': list(cats),
            'category_labels': list(labels), 'spend_ids': list(range(1, rows + 1)),
            'message': 'counted twice'}


def book(name, form=None, eid=1, income=0.0, actual=0.0, expenses=0.0, annualized=None,
         deductible=0.0, miles=0, mileage=0.0, moved=0.0, moved_count=0, sp=None,
         vconflict=None, **kw):
    return {'entity': {'id': eid, 'name': name, 'kind': 'farm', 'tax_form': form},
            'year': 2026, 'income': income, 'income_projected': income,
            'income_actual': actual, 'income_pace': pace(actual=actual, projected=income, **kw),
            'transfers_out': moved, 'transfer_count': moved_count,
            'expense_span': sp if sp is not None else span(expenses),
            'expenses': expenses, 'expenses_annualized': annualized,
            'net': round(income - expenses, 2), 'net_actual': round(actual - expenses, 2),
            'net_projected': (round(income - annualized, 2) if annualized is not None else None),
            'deductible_receipts': deductible, 'mileage_miles': miles,
            'mileage_deduction': mileage, 'receipts_on_file': 0, 'transactions': 0,
            'vehicle_conflict': vconflict,
            'by_category': [], 'assets': 0.0, 'debts': 0.0, 'tax_form': form}


print('--- a figure annualized from its own receipts is never captioned as a forecast ---')
# Chicken Tales: the projection IS the trailing receipts, so there is nothing to be behind.
html, text = render({'year': 2026, 'entities': [
    book('Chicken Tales LLC', form='Schedule F', income=49.50, actual=49.50,
         expenses=2315.35, annualized=2788.42, deductible=89.97,
         measured=49.50, planned_projected=0.0, comparable=False)]})
check('the book is listed', 'Chicken Tales LLC' in text, text[:200])
check('it says the figure is measured', 'measured, not forecast' in text, text)
check('and offers no pace verdict', 'vs pace' not in body(text), body(text))
check('the actual income is the figure shown', '$50' in text, text)
check('a real Schedule F loss is rendered negative',
      'neg' in html and '-$2,266' in text, text)

print('\n--- a book running on a projection gets the comparison, with its sign ---')
html, text = render({'year': 2026, 'entities': [
    book('Personal finance', eid=2, income=153605.16, actual=118400.00,
         expenses=128300.88, annualized=154559.00,
         measured=0.0, planned_projected=153605.16, comparable=True,
         expected_to_date=49200.00, actual_to_date=42269.63,
         variance=-6930.37, variance_pct=-14.1,
         expected_basis='net', planned_net_projected=112000.00)]})
check('the projection is shown as a projection', 'proj $153,605' in text, text)
check('the shortfall is shown against pace', '-$6,930' in text, text)
check('with its percentage', '(-14.1%)' in text, text)
check('and the basis is named, so take-home is not read as gross pay',
      'vs take-home pace' in text, text)
check('the take-home projection is spelled out',
      '$112,000 projected take-home' in text, text)
check('with what was banked against what was due by now',
      '$42,270 banked of $49,200 expected by now' in text, text)
check('and drawn as negative', 'neg' in html, html[:400])
check('the actual income leads the cell', '$118,400' in text, text)
check('expenses carry where they land at this rate',
      '$154,559' in text and 'at this rate' in text, text)

print('\n--- being ahead of pace reads as ahead, not as a bare number ---')
html, text = render({'year': 2026, 'entities': [
    book('Side gig', eid=3, income=20000.00, actual=18000.00, expenses=1000.00,
         annualized=1204.00, measured=0.0, planned_projected=20000.00, comparable=True,
         expected_to_date=16600.00, actual_to_date=18000.00,
         variance=1400.00, variance_pct=8.4, expected_basis='gross')]})
check('the surplus is signed', '+$1,400' in text, text)
check('and its percentage signed too', '(+8.4%)' in text, text)
check('and drawn as positive', 'pos' in html, html[:400])
check('a gross-basis row is not captioned take-home', 'take-home' not in body(text), body(text))

print('\n--- a young bank feed says so instead of looking like a collapse ---')
html, text = render({'year': 2026, 'entities': [
    book('Second job', eid=4, income=48000.00, actual=4000.00, expenses=0.0,
         annualized=0.0, measured=0.0, planned_projected=48000.00, comparable=True,
         expected_to_date=5917.81, actual_to_date=4000.00, variance=-1917.81,
         variance_pct=-32.4, partial_history=True, measured_from='2026-09-16',
         records_through='2026-10-15', stale_periods=1.0,
         expected_basis='net', planned_net_projected=36000.00)]})
check('both ends of the measured span are named',
      'measured 2026-09-16 to 2026-10-15' in text, text)
check('and explained', 'the span the records cover' in body(text), body(text))
check('a single period of lag is not called stale',
      'no income recorded' not in text, text)
check('the variance is the fortnight, not the year', '-$1,918' in text, text)
check('and $44,000 of phantom shortfall is nowhere on the page',
      '-$44,000' not in text and '$44,000' not in text, text)

print('\n--- nothing banked yet is reported as missing data, not as a shortfall ---')
html, text = render({'year': 2026, 'entities': [
    book('Commissions (estimated)', eid=5, income=5000.00, actual=0.0, expenses=0.0,
         measured=0.0, planned_projected=5000.00, comparable=False,
         sources_unmeasured=['Commissions (estimated)'])]})
check('it says there is nothing to measure yet',
      'no income records to measure yet' in text, text)
check('it offers no verdict', 'vs pace' not in body(text), body(text))
check('but still shows the projection', 'proj $5,000' in text, text)

print('\n--- the table explains which number is which ---')
html, text = render({'year': 2026, 'entities': [
    book('Chicken Tales LLC', form='Schedule F', income=49.50, actual=49.50,
         expenses=2315.35, annualized=2788.42, measured=49.50, comparable=False)]})
check('the income column is labelled actual and projected',
      'actual . projected' in text, text)
check('the expense column says it is annualized', 'actual . annualized' in text, text)
check('the legend explains what pace is measured against',
      'the same span the records cover' in text, text)
check('and why a measured figure has no verdict',
      'no forecast there to be ahead or behind of' in text, text)
check('and that a deposit is take-home rather than gross pay',
      'A bank deposit is take-home, not gross pay' in text, text)

print('\n--- an unassigned bucket still renders, and a missing pace block is survivable ---')
bare = book('Unassigned', eid=None, expenses=12.00)
bare.pop('income_pace')
bare.pop('income_actual')
bare.pop('expenses_annualized')
bare.pop('net_actual')
bare.pop('net_projected')
html, text = render({'year': 2026, 'entities': [book('Chicken Tales LLC', income=1.0)],
                     'unassigned': bare})
check('the unassigned row appears', 'Unassigned' in text, text)
check('explained as untagged', 'records not assigned to any books' in text, text)
check('and a row with no pace data does not break the render', '$12' in text, text)

print('\n--- income that stops being recorded is called out on the row ---')
# The window closes at the last record so a part-period cannot read as a deficit. The risk
# that introduces is the opposite one, and it has to surface somewhere.
html, text = render({'year': 2026, 'entities': [
    book('Job that went quiet', eid=7, income=48000.00, actual=4000.00, expenses=0.0,
         measured=0.0, planned_projected=48000.00, comparable=True,
         expected_to_date=4100.00, actual_to_date=4000.00, variance=-100.00,
         variance_pct=-2.4, expected_basis='gross', measured_from='2026-01-29',
         records_through='2026-02-27', stale_periods=16.2, records_stale=True)]})
check('the silence is stated in pay periods',
      'no income recorded for about 16 pay periods' in text, text)
check('and drawn as a problem', 'neg' in html, html[:600])
check('while the variance itself stays small and honest', '-$100' in text, text)
check('and the date the records stop is shown', '2026-02-27' in text, text)

print('\n--- money moved between accounts is named on the row, never folded into spending ---')
# The real numbers: $128,300.88 of "expenses" of which $56,657.30 was internal movement.
# If the expense cell shows only the smaller figure with nothing to explain it, the books
# look like they lost $56k; if it shows the larger one, the household looks broke.
html, text = render({'year': 2026, 'entities': [
    book('Personal finance', eid=2, income=153605.16, actual=42269.63,
         expenses=71643.58, annualized=188139.00, moved=56657.30, moved_count=63,
         sp=span(71643.58, days=139, frm='2026-06-12', through='2026-10-28'),
         measured=0.0, planned_projected=153605.16, comparable=True,
         expected_to_date=42467.19, actual_to_date=42269.63, variance=-197.56,
         variance_pct=-0.5, expected_basis='net', planned_net_projected=118724.58)]})
check('the expense figure is the spending', '$71,644' in text, text)
check('the movement is stated beside it',
      '$56,657 moved between accounts, not spent' in text, text)
check('the full $128,301 is nowhere, because nobody spent it',
      '$128,301' not in text and '$128,300' not in text, text)
check('the annualized rate carries the span it was measured over',
      '$188,139 at this rate, on 139 days of records' in text, text)
check('the pace verdict still reads as on-pace', '-$198' in text and '(-0.5%)' in text, text)

print('\n--- half a year of take-home is not read as half the income gone missing ---')
# "actual $59,448 vs proj $153,605" was read as $94k of missing pay. Every cheque was there:
# one figure was take-home since June, the other a full year before tax.
sp1 = span(94759.39, days=190, frm='2026-06-12', through='2026-12-18')
sp1['one_off'] = 18750.00
html, text = render({'year': 2026, 'entities': [
    book('Personal finance', eid=2, income=153605.16, actual=59447.87,
         expenses=94759.39, annualized=164768.00, sp=sp1,
         measured=0.0, planned_projected=153605.16, comparable=True,
         expected_to_date=59850.20, actual_to_date=59447.87, variance=-402.33,
         variance_pct=-0.7, expected_basis='net', planned_net_projected=118724.58,
         partial_history=True, measured_from='2026-06-10', records_through='2026-12-10')]})
check('the yearly figure says it is before tax', 'proj $153,605 before tax' in text, text)
check('and the row says earlier income was never recorded',
      'income before 2026-06-10 is not in these records' in text, text)
check('a one-time purchase is named beside the rate',
      '$18,750 of that is one-time, counted once' in text, text)
check('and the projected net says which money it is', 'projected, after tax' in text, text)
html, text = render({'year': 2026, 'entities': [
    book('Side gig', eid=3, income=20000.00, actual=18000.00, expenses=1000.00,
         annualized=1204.00, planned_projected=20000.00, comparable=True,
         expected_to_date=16600.00, actual_to_date=18000.00,
         variance=1400.00, variance_pct=8.4, expected_basis='gross')]})
check('a gross-basis book claims none of it',
      'before tax' not in body(text) and 'after tax' not in body(text)
      and 'one-time' not in body(text), body(text))

print('\n--- a ledger too short to carry a rate says so instead of inventing one ---')
html, text = render({'year': 2026, 'entities': [
    book('New books', eid=9, income=0.0, actual=0.0, expenses=940.00, annualized=None,
         sp=span(940.00, days=11, frm='2026-10-19', through='2026-10-29', thin=True))]})
check('the actual spend is shown', '$940' in text, text)
check('and the reason there is no projection',
      '11 days of records' in text and 'too few to project a year' in text, text)
check('no rate is asserted', 'at this rate' not in body(text), body(text))

print('\n--- arrivals nobody has classified are surfaced under the table ---')
# The mirror of the transfer bug: an inbound with no other half counts toward neither
# income nor spending, so a deficit on this page may be money that did arrive.
html, text = render({'year': 2026, 'entities': [
    book('Personal finance', eid=2, income=100.0, actual=50.0, expenses=10.0)],
    'unpaired_arrivals': {
        'count': 2, 'total': 6063.62, 'truncated': False,
        'arrivals': [
            {'posted_at': '2026-09-17', 'description': 'Deposit from Brokerage - 5930',
             'amount': 2852.16, 'account_name': 'SoFi Checking 0852', 'kind': 'transfer_in'},
            {'posted_at': '2026-07-20', 'description': 'Mobile Check Deposit',
             'amount': 3211.46, 'account_name': 'SoFi Savings 3808', 'kind': 'transfer_in'},
        ]}})
check('the total is called out', '$6,064 arrived that counts as neither income nor spending' in text, text)
check('with the count', '2 deposits classified as a transfer in' in text, text)
check('each arrival is listed with its date', '2026-09-17' in text, text)
check('its description', 'Deposit from Brokerage - 5930' in text, text)
check('the account it landed in', 'SoFi Checking 0852' in text, text)
check('and its amount', '$2,852' in text and '$3,211' in text, text)
check('it says what resolves it', 'Click one to match it to income you already entered' in text, text)
check('nothing is called a match that is not one', 'Looks like' not in text, text)
check('and it is drawn as something to act on', '#f59e0b' in html, html[-900:])

print('\n--- arrivals that are income already entered by hand ---')
entry = {'tie': 'deposit:66', 'date': '2026-10-09', 'amount': 4.5, 'description': 'Egg sales',
         'who': 'Chris <b>', 'source': 'Farm'}
arrivals = [{'id': 210, 'posted_at': '2026-10-09', 'description': 'Payment from Chris Smith',
             'amount': 4.5, 'account_name': 'PayPal', 'match': entry},
            {'id': 211, 'posted_at': '2026-09-25', 'description': 'Payment from aisle',
             'amount': 0.01, 'account_name': 'PayPal', 'match': None}]
html, text = render({'year': 2026, 'entities': [book('Farm', eid=1)], 'unpaired_arrivals': {
    'count': 2, 'total': 4.51, 'truncated': False, 'arrivals': arrivals}})
check('the likely entry is named on the row',
      'Looks like Egg sales from Chris' in text and 'Oct 9' in text, text)
check('whatever somebody typed is escaped', 'Chris <b>' not in html and 'Chris &lt;b' in html)
check('cents are shown, or $4.50 and $0.01 read as $5 and $0', '$4.50' in text and '$0.01' in text, text)
check('it can be matched in one click',
      'matchArrivals([210])' in html and 'matchArrivals([211])' not in html)
check('every row opens', 'openArrival(210)' in html and 'openArrival(211)' in html)
check('one match is not "all"', 'Match all' not in text, text)
again = {**arrivals[0], 'id': 212, 'match': {**entry, 'tie': 'event:3', 'who': None}}
html, text = render({'year': 2026, 'entities': [book('Farm', eid=1)], 'unpaired_arrivals': {
    'count': 3, 'total': 9.01, 'truncated': False, 'arrivals': arrivals + [again]}})
check('two or more can be matched together', 'Match all 2' in text, text)

print('\n--- no unclassified arrivals, no callout ---')
html, text = render({'year': 2026, 'entities': [
    book('Personal finance', eid=2, income=100.0, actual=50.0, expenses=10.0)],
    'unpaired_arrivals': {'count': 0, 'total': 0.0, 'arrivals': [], 'truncated': False}})
check('nothing is said when there is nothing waiting',
      'counts as neither income nor spending' not in text, text)
check('and an older response with no such key still renders',
      'Personal finance' in render({'year': 2026, 'entities': [
          book('Personal finance', eid=2, expenses=10.0)]})[1])

print('\n--- a truncated queue still reports the whole of it ---')
html, text = render({'year': 2026, 'entities': [book('Personal finance', eid=2)],
                     'unpaired_arrivals': {
                         'count': 57, 'total': 41200.00, 'truncated': True,
                         'arrivals': [{'posted_at': '2026-10-01', 'description': 'Zelle',
                                       'amount': 500.00, 'account_name': 'Checking'}]}})
check('the count is the real count, not the length of the list',
      '57 deposits' in text, text)
check('and the shortfall in the listing is admitted', 'showing 1 of 57' in text, text)

print('\n--- the legend explains both expense-side rules ---')
html, text = render({'year': 2026, 'entities': [
    book('Chicken Tales LLC', form='Schedule F', income=49.50, actual=49.50,
         expenses=2315.35, annualized=2788.42, measured=49.50, comparable=False)]})
check('that moving money is not spending it',
      'money moved between your own accounts is not spending' in text, text)
check('that the rate is measured over the records',
      'reaches back only as far as the bank feed does' in text, text)
check('that one large purchase is counted once, and smaller yearly bills are not',
      'is counted once instead of projected' in text
      and 'a smaller yearly bill is still stretched by the rate' in text, text)

print('\n--- one stale period is worded in the singular ---')
html, text = render({'year': 2026, 'entities': [
    book('Barely late', eid=8, income=12000.00, actual=900.00, comparable=True,
         planned_projected=12000.00, expected_to_date=950.00, actual_to_date=900.00,
         variance=-50.00, measured_from='2026-01-01', records_through='2026-09-20',
         stale_periods=1.9, records_stale=True)]})
check('it reads "1 pay period", not "1 pay periods"',
      'about 1 pay period<' in html, [x for x in html.split('<br>') if 'pay period' in x])

print('\n--- one vehicle deducted two ways is called out beside the Mileage column ---')
# The API half of this is tests/test_vehicle_method.py. What cannot be seen from Python is
# whether the warning reaches the screen at all: the block short-circuits on an empty
# filter, so a book without the key renders exactly like a book with no conflict, and the
# bug and the fix look identical from the server.
html, text = render({'year': 2026, 'entities': [
    book('Coldwell Banker Realty', form='Schedule C', eid=3, income=2398.15,
         actual=2398.15, expenses=163.87, miles=226.0, mileage=167.05,
         vconflict=conflict())]})
check('the warning is rendered', 'deducted two ways' in text, text[-400:])
check('it says the rate already covers it',
      'already includes fuel' in text, text)
check('it names the vehicle', '2024 Silverado 2500' in text, text)
check('it shows the miles already claimed', '226 mi' in text, text)
check('and what they were worth', '$167' in text, text)
check('it shows the colliding total', '$164' in text, text)
check('in the singular for one row', '1 row as actual expenses' in text, text)
check('it labels the category rather than slugging it',
      'Car and truck' in text and 'biz_car_truck' not in text, text)
check('it says nothing was changed for them',
      'yours to decide' in text, text)
check('it exempts equipment fuel, so a farm is not scared off a correct entry',
      'no mileage alternative' in text, text)
check('it is red, not the amber used for work merely outstanding',
      '#ef4444' in html, [x for x in html.split('border-left') if 'solid' in x][:2])

print('\n--- and stays silent when there is nothing wrong ---')
html, text = render({'year': 2026, 'entities': [
    book('Coldwell Banker Realty', form='Schedule C', eid=3, miles=226.0, mileage=167.05),
    book('Chicken Tales LLC', form='Schedule F', eid=1, expenses=158.26)]})
check('mileage alone raises nothing', 'deducted two ways' not in text, text)
check('but the mileage is still shown', '226 mi' in text, text)

print('\n--- two books in conflict are both listed ---')
html, text = render({'year': 2026, 'entities': [
    book('Coldwell Banker Realty', form='Schedule C', eid=3, miles=226.0, mileage=167.05,
         vconflict=conflict()),
    book('Chicken Tales LLC', form='Schedule F', eid=1, miles=40.0, mileage=30.40,
         vconflict=conflict(miles=40.0, deduction=30.40, rows=2, total=240.00,
                            cats=('farm_car_truck',), labels=('Car and truck',)))]})
check('both appear in the warning', text.count('deducted two ways') == 1
      and 'Chicken Tales LLC' in text.split('deducted two ways')[1], text[-500:])
check('the plural is used for two rows', '2 rows as actual expenses' in text, text)

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)
print('ALL BOOKS RENDER CHECKS PASSED')
