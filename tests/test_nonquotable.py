"""A placeholder holding is never sent to the price provider.

The 401k is tracked as one lump lot under the made-up symbol TA401K. Yahoo answers it with
"No data found, symbol may be delisted" after ~20s of retries. /api/portfolio/list already
skipped it, but the analyzer's 1-day price refresh, 5-day daily change, 1-month risk pass
and the correlation download each kept their own loop and kept asking -- the production
log showed all four. yfinance is stubbed here to record every symbol requested.
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='nonquot_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(TMP, 'd.db').replace(os.sep, '/')
os.environ['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL']
sys.path.insert(0, os.getcwd())

import pandas as pd  # noqa: E402

import app as A  # noqa: E402
import correlation_analyzer as CA  # noqa: E402
import portfolio_analyzer as PA  # noqa: E402

app = A.app
app.config['TESTING'] = True
db = A.db
fails = []
asked = []


def check(label, cond, extra=''):
    print(('  PASS  ' if cond else '  FAIL  ') + label + (('  -> ' + str(extra)) if extra and not cond else ''))
    if not cond:
        fails.append(label)


class FakeTicker:
    def __init__(self, sym):
        asked.append(sym)

    def history(self, *a, **k):
        return pd.DataFrame({'Close': [10.0, 11.0]})


class FakeTickers:
    def __init__(self, syms):
        self.tickers = {s: FakeTicker(s) for s in syms.split()}


def fake_download(tickers=None, **k):
    asked.extend(tickers.split())
    return pd.DataFrame()


for mod in (PA, CA):
    mod.yf.Ticker = FakeTicker
    mod.yf.Tickers = FakeTickers
    mod.yf.download = fake_download

with app.app_context():
    db.drop_all()
    db.create_all()
    db.session.add(A.User(id=1, google_id='g1', email='me@x.com', name='Me', role='admin',
                          privacy_consent_at=A.datetime.utcnow(),
                          privacy_consent_version=A.CONSENT_VERSION))
    for sym, qty, cost in (('AAPL', 2, 150.0), ('MSFT', 1, 300.0), ('TA401K', 1, 140000.0)):
        db.session.add(A.Portfolio(user_id=1, symbol=sym, asset_type='stock', quantity=qty,
                                   average_cost=cost, current_price=cost))
    db.session.commit()

    holdings = A.Portfolio.query.filter_by(user_id=1).all()
    pa = PA.PortfolioAnalyzer()

    print('\n--- the analyzer never asks for the placeholder ---')
    del asked[:]
    pa._update_portfolio_prices(holdings, [])
    check('the price refresh asks for the real tickers', {'AAPL', 'MSFT'} <= set(asked), asked)
    check('and not the 401k line', 'TA401K' not in asked, asked)
    ta = A.Portfolio.query.filter_by(symbol='TA401K').first()
    check('whose stored price is left alone', float(ta.current_price) == 140000.0,
          ta.current_price)

    del asked[:]
    pa._calculate_daily_change(1, 0)
    check('the daily change skips it', asked and 'TA401K' not in asked, asked)

    del asked[:]
    pa._calculate_portfolio_risk(holdings, [])
    check('the risk pass skips it', asked and 'TA401K' not in asked, asked)

    del asked[:]
    check('its risk contribution is zero without a lookup',
          pa._calculate_risk_contribution(ta, 'stock') == 0 and asked == [], asked)

    print('\n--- the correlation download leaves it out ---')
    del asked[:]
    CA.CorrelationAnalyzer().get_portfolio_correlation_matrix(1, period='3mo')
    check('the download asks for the real tickers only',
          sorted(asked) == ['AAPL', 'MSFT'], asked)

print('\n' + ('=' * 60))
if fails:
    print('FAILED (%d):' % len(fails))
    for x in fails:
        print('  - ' + x)
    sys.exit(1)
print('ALL NON-QUOTABLE CHECKS PASSED')
