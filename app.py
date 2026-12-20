"""Flask web application for financial chart analysis with local LLM."""

# Fix UTF-8 encoding for Windows PowerShell
import sys
import io
if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

from flask import Flask, render_template, request, jsonify, redirect, url_for, session, Response
from flask_login import login_required, current_user, logout_user
from functools import wraps
from data_fetcher import FinancialDataFetcher, normalize_crypto_symbol, NONQUOTABLE_SYMBOLS
from chart_generator import ChartGenerator
from pattern_recognizer import PatternRecognizer
from llm_analyzer import LLMAnalyzer
from claude_analyzer import ClaudeAnalyzer
from gemini_analyzer import GeminiAnalyzer
from tax_analyzer import TaxAnalyzer
import recurring_detector
import credit as credit_lib
import debt_planner
import household_budget
from config import Config
from datetime import datetime, timedelta, date
import json
import re
import csv
import hashlib
import uuid
import traceback
import pandas as pd
import os

# Phase 2: Database and Authentication
try:
    from models import db, User, Watchlist, Alert, Portfolio, Transaction, OptionsPosition, AnalysisHistory, MLPattern, MLPrediction, PortfolioSnapshot, PortfolioAccount, Dividend, DiscussionThread, ThreadReply, ThreadVote, CopyTradingFollow, Notification, PaperTrade, TradingSOP, Group, FinanceAccount, Debt, AIInsight, IncomeSource, IncomeEvent, RecurringBill, BudgetCategory, EverydayTarget, SpendTransaction, RecurringDecision, CreditScore, PlaidItem, PlaidAccount, PlaidDeposit, TaxDocument, TaxProfile, Household, HouseholdMember, Entity, MileageLog
    from db_config import init_database
    from auth import init_auth, get_auth_routes, require_api_auth
    from monitoring_service import init_monitoring_service, get_monitoring_service
    from ml_pattern_detector import MLPatternDetector
    PHASE2_ENABLED = True
except ImportError as e:
    print(f"⚠ Phase 2 features not available: {e}")
    print("ℹ Run 'install_phase2.bat' to enable database and authentication")
    PHASE2_ENABLED = False
    # Define dummy decorator for when auth is not available
    def require_api_auth(f):
        """Dummy auth decorator when Phase 2 is disabled"""
        return f

# Phase 3: Advanced Trading Intelligence
try:
    from options_analyzer import OptionsAnalyzer
    from trading_time_analyzer import TradingTimeAnalyzer
    from sentiment_analyzer import SentimentAnalyzer
    from risk_analyzer import RiskAnalyzer
    PHASE3_ENABLED = True
except ImportError as e:
    print(f"⚠ Phase 3 features not available: {e}")
    print("ℹ Run 'install_phase3.bat' to enable advanced analysis")
    PHASE3_ENABLED = False

# Phase 4: Portfolio Management & Real-Time Intelligence
try:
    from volatility_monitor import VolatilityMonitor
    from portfolio_analyzer import PortfolioAnalyzer
    from smart_alerts import SmartAlertsEngine
    from alert_suggestions import AlertSuggestionEngine
    from news_fetcher import NewsFetcher
    from correlation_analyzer import CorrelationAnalyzer
    from trade_journal import TradeJournal
    from politician_trades import PoliticianTradeTracker
    PHASE4_ENABLED = True
except ImportError as e:
    print(f"⚠ Phase 4 features not available: {e}")
    print("ℹ Phase 4 requires Phase 2 database and Phase 3 analyzers")
    PHASE4_ENABLED = False


from werkzeug.middleware.proxy_fix import ProxyFix

def _get_current_user_id():
    """Safely get current user ID without requiring login_manager"""
    uid = session.get('user_id')
    if uid:
        return uid
    try:
        if hasattr(app, 'login_manager') and current_user.is_authenticated:
            return current_user.id
    except (AttributeError, RuntimeError):
        # No login_manager, or no request context. Genuinely "there is no user here".
        pass
    except Exception:
        # Anything else means we could not DETERMINE the user, which is a very different
        # thing from there not being one. Reading current_user runs Flask-Login's user
        # loader, so a database problem surfaces here — and swallowing it turned a missing
        # tax_profiles column into a 401 "Authentication required" on every endpoint,
        # sending the reader after a session bug that did not exist. Fail honestly.
        logger.error("_get_current_user_id: could not resolve the current user",
                     exc_info=True)
        raise
    return None

app = Flask(__name__)
app.config.from_object(Config)
# Cap uploads (tax docs / receipts) at 15 MB — plenty for a PDF/photo, and it bounds the
# Postgres blob size. Larger uploads get a 413.
app.config['MAX_CONTENT_LENGTH'] = 15 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Add logging for debugging
import logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# Phase 2: Initialize database and authentication
if PHASE2_ENABLED:
    try:
        # Initialize database
        database = init_database(app)
        logger.info("✓ Database initialized")
        
        # Initialize authentication
        login_manager, google_oauth = init_auth(app)
        logger.info("✓ Authentication system initialized")
        
        # Initialize ML pattern detector
        ml_detector = MLPatternDetector()
        logger.info("✓ ML Pattern Detector initialized")
        
        # Base tick 60s; each user's own alert_check_interval gates actual checks.
        #
        # Skipped for scheduled jobs. init_monitoring_service() both creates AND starts the
        # thread, so any process that imports this module becomes an alert source -- and a
        # cron pod that imports app.py for its models would fire the same user's alerts the
        # web pods are already firing, duplicating every notification for the ~30 seconds
        # it lives. The jobs set TT_BACKGROUND_JOBS=0.
        if os.getenv('TT_BACKGROUND_JOBS', '1').strip().lower() not in ('0', 'false', 'no'):
            init_monitoring_service(app, check_interval=60)
            logger.info("✓ Real-time Monitoring Service initialized (60s base tick, per-user intervals)")
        else:
            logger.info("✓ Monitoring Service deliberately not started (TT_BACKGROUND_JOBS=0)")
        
        # Register authentication routes
        auth_routes = get_auth_routes(google_oauth)
        
        @app.route('/login')
        def login():
            return auth_routes['login']()
        
        @app.route('/authorize')
        def authorize():
            return auth_routes['authorize']()
        
        @app.route('/logout')
        def logout():
            return auth_routes['logout']()
        
        logger.info("✓ Authentication routes registered")
        
    except Exception as e:
        # exc_info matters: without the traceback this line names the exception but not
        # the statement that raised it, and the app then runs degraded — every endpoint
        # answering 401 because there is no login_manager — with no way to tell why.
        logger.critical("✗ Failed to initialize Phase 2 features: %s", e, exc_info=True)
        logger.critical("✗ AUTH IS DISABLED. The app will answer 401/503 on authenticated "
                        "endpoints until this is fixed.")
        PHASE2_ENABLED = False
else:
    logger.info("ℹ Running in Phase 1 mode (no authentication)")

# Phase 3: Initialize advanced analyzers
if PHASE3_ENABLED:
    try:
        options_analyzer = OptionsAnalyzer()
        logger.info("✓ Options Analyzer initialized")
        
        trading_time_analyzer = TradingTimeAnalyzer()
        logger.info("✓ Trading Time Analyzer initialized")
        
        sentiment_analyzer = SentimentAnalyzer()
        logger.info("✓ Sentiment Analyzer initialized")
        
        risk_analyzer = RiskAnalyzer()
        logger.info("✓ Risk Analyzer initialized")
        
    except Exception as e:
        logger.error(f"✗ Failed to initialize Phase 3 features: {e}")
        PHASE3_ENABLED = False
else:
    logger.info("ℹ Phase 3 features not available")

# Phase 4: Initialize portfolio management & volatility monitoring
if PHASE4_ENABLED and PHASE2_ENABLED:
    try:
        volatility_monitor = VolatilityMonitor()
        logger.info("✓ Volatility Monitor initialized")
        
        portfolio_analyzer = PortfolioAnalyzer()
        logger.info("✓ Portfolio Analyzer initialized")
        
        smart_alerts = SmartAlertsEngine()
        logger.info("✓ Smart Alerts Engine initialized")
        
        # Initialize alert suggestions engine with other analyzers
        pattern_rec = PatternRecognizer() if 'PatternRecognizer' in dir() else None
        sentiment_an = sentiment_analyzer if PHASE3_ENABLED else None
        alert_suggestions = AlertSuggestionEngine(
            pattern_recognizer=pattern_rec,
            sentiment_analyzer=sentiment_an,
            volatility_monitor=volatility_monitor,
            portfolio_analyzer=portfolio_analyzer
        )
        logger.info("✓ AI Alert Suggestion Engine initialized")
        
        # Initialize news fetcher
        news_fetcher = NewsFetcher()
        logger.info("✓ News Fetcher initialized")
        
        # Initialize correlation analyzer
        correlation_analyzer = CorrelationAnalyzer()
        logger.info("✓ Correlation Analyzer initialized")
        
    except Exception as e:
        logger.error(f"✗ Failed to initialize Phase 4 features: {e}")
        PHASE4_ENABLED = False
else:
    if not PHASE2_ENABLED:
        logger.info("ℹ Phase 4 requires Phase 2 (database)")
    else:
        logger.info("ℹ Phase 4 features not available")

# Initialize components
try:
    data_fetcher = FinancialDataFetcher()
    logger.info("✓ FinancialDataFetcher initialized")
except Exception as e:
    logger.error(f"✗ Failed to initialize FinancialDataFetcher: {e}")
    raise

try:
    chart_generator = ChartGenerator()
    logger.info("✓ ChartGenerator initialized")
except Exception as e:
    logger.error(f"✗ Failed to initialize ChartGenerator: {e}")
    raise

try:
    pattern_recognizer = PatternRecognizer()
    logger.info("✓ PatternRecognizer initialized")
except Exception as e:
    logger.error(f"✗ Failed to initialize PatternRecognizer: {e}")
    raise

try:
    llm_analyzer = LLMAnalyzer()
    logger.info("✓ LLMAnalyzer initialized")
    claude_analyzer = ClaudeAnalyzer()
    logger.info("✓ ClaudeAnalyzer initialized (available=%s)", claude_analyzer.available())
    gemini_analyzer = GeminiAnalyzer()
    logger.info("✓ GeminiAnalyzer initialized (available=%s)", gemini_analyzer.available())
    tax_analyzer = TaxAnalyzer()
    logger.info("✓ TaxAnalyzer initialized")
except Exception as e:
    logger.error(f"✗ Failed to initialize LLMAnalyzer: {e}")
    raise


def cached_ai_read(user_id, kind, system, facts, *, ttl_minutes=360, tier='default',
                   max_tokens=500, refresh=False):
    """Cost-controlled AI read: Claude → Gemini → local, memoized in AIInsight.

    The result is keyed by sha256(model|system|facts); an unchanged request within
    ttl_minutes is served from the DB with NO model call (the main AI cost control).
    tier='high' escalates the Claude call to the Opus model for high-stakes reasoning.
    Returns a dict shaped like the endpoints' JSON: {read, engine, model, cached}.
    Pass refresh=True (e.g. from ?refresh=1) to force a regeneration.
    """
    model = claude_analyzer.model_high if tier == 'high' else claude_analyzer.model
    input_hash = hashlib.sha256(f"{model}\x1f{system}\x1f{facts}".encode('utf-8')).hexdigest()
    now = datetime.utcnow()

    if not refresh:
        try:
            hit = (AIInsight.query
                   .filter_by(user_id=user_id, kind=kind, input_hash=input_hash)
                   .filter(AIInsight.expires_at > now)
                   .order_by(AIInsight.created_at.desc()).first())
            if hit:
                return hit.to_dict()
        except Exception as e:
            logger.warning(f"cached_ai_read lookup failed ({kind}): {e}")

    # Miss (or forced refresh) — run the fallback chain.
    read = claude_analyzer.read(system, facts, max_tokens=max_tokens, model=model)
    engine, used_model = ('claude', model) if read else (None, None)
    if not read:
        read = gemini_analyzer.read(system, facts)
        engine, used_model = ('gemini', gemini_analyzer._resolved_model or gemini_analyzer.model) if read else (None, None)
    if not read:
        try:
            local = llm_analyzer._call_llm([{'role': 'user', 'content': system + '\n\n' + facts}], timeout=60)
            if local and not (local.lstrip().startswith("{'") or "'choices'" in local or 'rkllm_chat' in local):
                read, engine, used_model = local, 'local', getattr(Config, 'FALLBACK_MODEL', 'local')
        except Exception as e:
            logger.warning(f"cached_ai_read local fallback failed ({kind}): {e}")
    if not read:
        return {'empty': True, 'message': 'AI is unavailable right now.', 'cached': False}

    read = read.strip()
    try:
        db.session.add(AIInsight(
            user_id=user_id, kind=kind, input_hash=input_hash, engine=engine,
            model=used_model, content=read, created_at=now,
            expires_at=now + timedelta(minutes=ttl_minutes)))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning(f"cached_ai_read store failed ({kind}): {e}")
    return {'read': read, 'engine': engine, 'model': used_model, 'cached': False}



def _can_use_ai():
    """Whether the caller may spend a paid AI call ('ai_analysis' permission).

    Admins bypass, per _effective_permissions. A newly registered account belongs to no
    group and therefore holds no permissions, so open registration cannot burn the API key.
    """
    uid = _get_current_user_id()
    if not uid:
        return False
    return user_has_permission(User.query.get(uid), 'ai_analysis')


def require_perm(perm):
    """Call-time permission gate, for routes defined above the RBAC block.

    Same import-order constraint as require_ai_permission: decorators run at module load,
    and @require_permission is defined over a thousand lines further down.
    """
    def wrapper(f):
        @wraps(f)
        def inner(*args, **kwargs):
            uid = _get_current_user_id()
            user = User.query.get(uid) if uid else None
            if not user:
                return jsonify({'error': 'Authentication required'}), 401
            if not user_has_permission(user, perm):
                return jsonify({'error': 'Permission denied', 'missing_permission': perm}), 403
            return f(*args, **kwargs)
        return inner
    return wrapper


def require_ai_permission(f):
    """Gate an endpoint that spends money on a paid AI provider.

    This exists instead of @require_permission('ai_analysis') purely because of import
    order: decorators are evaluated at module load, and several of these routes are defined
    over a thousand lines before the RBAC block. Wrapping the check in a call-time lookup
    sidesteps that without having to move working code.
    """
    @wraps(f)
    def inner(*args, **kwargs):
        if not _can_use_ai():
            return jsonify({'error': 'AI features require the "ai_analysis" permission. '
                                     'Ask an admin to grant it.',
                            'missing_permission': 'ai_analysis'}), 403
        return f(*args, **kwargs)
    return inner


# Initialize Trade Journal after LLM Analyzer (Feature #5)
if PHASE4_ENABLED and PHASE2_ENABLED:
    try:
        trade_journal = TradeJournal(llm_analyzer, claude_analyzer, gemini_analyzer)
        logger.info("✓ Trade Journal initialized")
    except Exception as e:
        logger.error(f"✗ Failed to initialize Trade Journal: {e}")


@app.before_request
def log_request():
    """Log all incoming requests."""
    logger.info(f"→ {request.method} {request.path}")


@app.after_request
def log_response(response):
    """Log all responses."""
    logger.info(f"← {request.method} {request.path} → {response.status_code}")
    return response


# The consent version a signed-in user must have accepted. It covers BOTH documents shown
# on the consent page — the privacy policy and the terms of service — which is why it is
# not named after either one. Bump it whenever what a user is agreeing to changes
# materially: everyone is re-prompted on their next request, and the version they accepted
# is recorded, so consent stays auditable per revision.
#
# 2026-09-05: consent extended to cover the terms of service, not the privacy policy alone.
CONSENT_VERSION = '2026-09-05'

# Reachable without having accepted the current policy. /privacy and /consent obviously must
# be, /logout must be so "decline" is always possible, and /login|/authorize must be so the
# sign-in round-trip can complete before consent is even evaluated.
CONSENT_EXEMPT_PATHS = {'/consent', '/privacy', '/terms', '/login', '/authorize',
                        '/logout', '/health', '/health/ready'}


@app.route('/privacy')
def privacy():
    """The privacy policy. Deliberately public — it has to be readable without an account,
    both for people deciding whether to sign up and for Plaid, which fetches the URL."""
    return render_template('privacy.html')


@app.route('/terms')
def terms():
    """Terms of service. Public for the same reason as /privacy — someone deciding whether to
    sign up has to be able to read what they would be agreeing to, before they have an
    account and therefore before the consent gate applies."""
    return render_template('terms.html')


@app.before_request
def require_privacy_consent():
    """Gate the application on acceptance of the current privacy policy.

    This is a before_request hook rather than a decorator because consent has to cover all
    130+ authenticated endpoints — decorating them individually would mean touching every
    one and would silently miss every route added afterwards. Token-authenticated API
    callers get a machine-readable 403 instead of an HTML redirect they cannot act on.
    """
    if not PHASE2_ENABLED:
        return None
    if request.endpoint == 'static' or request.path.startswith('/static/'):
        return None
    if request.path in CONSENT_EXEMPT_PATHS:
        return None
    try:
        if not current_user.is_authenticated:
            return None
        if getattr(current_user, 'privacy_consent_version', None) == CONSENT_VERSION:
            return None
    except Exception:
        # Auth stack unavailable — fail open rather than locking the app on a hook error.
        return None
    if request.path.startswith('/api/') or request.headers.get('Authorization', '').startswith('Bearer '):
        return jsonify({'error': 'Privacy policy acceptance required',
                        'code': 'consent_required',
                        'policy_version': CONSENT_VERSION}), 403
    return redirect(url_for('consent'))


@app.route('/consent', methods=['GET', 'POST'])
def consent():
    """Collect explicit consent for collection, processing and storage before first use."""
    if not PHASE2_ENABLED:
        return redirect(url_for('index'))
    try:
        if not current_user.is_authenticated:
            return redirect(url_for('login'))
    except Exception:
        return redirect(url_for('login'))
    if request.method == 'POST':
        if not request.form.get('accept'):
            return render_template('consent.html', version=CONSENT_VERSION,
                                   error='You must accept the privacy policy to continue.'), 400
        current_user.privacy_consent_at = datetime.utcnow()
        current_user.privacy_consent_version = CONSENT_VERSION
        db.session.commit()
        logger.info("Privacy consent recorded for user %s (version %s)",
                    current_user.id, CONSENT_VERSION)
        return redirect(url_for('index'))
    return render_template('consent.html', version=CONSENT_VERSION, error=None)


@app.route('/')
def index():
    """Public landing page for signed-out visitors; the dashboard for everyone else.

    This used to redirect anonymous visitors to /login, which immediately redirected
    off-domain to Google — so a visitor never saw a single page hosted here. Google OAuth
    verification requires a home page on the verified domain that describes what the app
    does and links the privacy policy, and a reviewer landing on a Google sign-in screen
    can see neither. The landing page is what they (and anyone deciding whether to sign up)
    actually get to read.
    """
    if PHASE2_ENABLED:
        try:
            authed = current_user.is_authenticated
        except Exception:
            authed = False
        if not authed:
            return render_template('landing.html')
    logger.debug("Rendering dashboard.html as main page")
    return render_template('dashboard.html')


@app.route('/api/test/yfinance', methods=['GET'])
def test_yfinance():
    """Test endpoint to verify Yahoo Finance connectivity."""
    try:
        symbol = request.args.get('symbol', 'AAPL')
        logger.info(f"Testing Yahoo Finance with symbol: {symbol}")
        
        # Try to fetch minimal data
        stock_data = data_fetcher.fetch_stock_data(symbol, period='5d', interval='1d')
        
        if stock_data is None:
            return jsonify({
                'status': 'failed',
                'error': 'No data returned from Yahoo Finance',
                'symbol': symbol,
                'message': 'Yahoo Finance API may be down or rate limiting'
            }), 503
        
        if stock_data.empty:
            return jsonify({
                'status': 'failed',
                'error': 'Empty data returned',
                'symbol': symbol,
                'message': 'Symbol may be invalid or data not available'
            }), 404
        
        return jsonify({
            'status': 'success',
            'symbol': symbol,
            'rows': len(stock_data),
            'columns': list(stock_data.columns),
            'latest_price': float(stock_data['Close'].iloc[-1]) if 'Close' in stock_data.columns else None,
            'message': 'Yahoo Finance connection working'
        }), 200
        
    except Exception as e:
        logger.error(f"Error testing Yahoo Finance: {e}", exc_info=True)
        return jsonify({
            'status': 'error',
            'error': str(e),
            'message': 'Exception during Yahoo Finance test'
        }), 500


@app.route('/dashboard')
def dashboard():
    """Render the enhanced dashboard with watchlist, alerts, and comparison features."""
    logger.debug("Rendering dashboard.html")
    if PHASE2_ENABLED:
        # Require login for Phase 2
        if not current_user.is_authenticated:
            return redirect(url_for('login'))
    return render_template('dashboard.html')


@app.route('/simple')
def simple():
    """Render the simple/classic interface."""
    logger.debug("Rendering index.html (simple interface)")
    return render_template('index.html')


@app.route('/portfolio')
@login_required
def portfolio():
    """Render the portfolio analytics dashboard (Phase 4)."""
    logger.debug("Rendering portfolio.html")
    if not PHASE4_ENABLED:
        return "Portfolio features are not enabled", 503
    return render_template('portfolio.html')


@app.route('/copytrading')
@login_required
def copytrading():
    """Render the copy trading research page."""
    logger.debug("Rendering copytrading.html")
    return render_template('copytrading.html')


@app.route('/tax')
@login_required
def tax_center():
    """Render the Tax Center — realized gains and (later) harvesting, wash sales, forms."""
    if not PHASE4_ENABLED:
        return "Tax features are not enabled", 503
    return render_template('tax.html')


@app.route('/paper')
@login_required
def paper_trading():
    """Render the Paper Trading module — simulate trades + expectancy stats."""
    if not PHASE4_ENABLED:
        return "Not available", 503
    return render_template('paper.html')


@app.route('/profile')
@login_required
def profile_page():
    """Profile & Settings hub — profile, preferences, and the Trading SOP."""
    return render_template('profile.html')


@app.route('/finances')
@login_required
def finances_page():
    """Personal finances — net worth, debts, cash flow, and an AI advisor."""
    return render_template('finances.html')


# ===================== PERSONAL FINANCES (net worth / debt / outlook) =====================

FINANCE_ACCOUNT_TYPES = {'checking', 'savings', 'cash', 'brokerage', 'retirement', 'property', 'vehicle', 'other'}
DEBT_TYPES = {'mortgage', 'heloc', 'home_equity', 'credit_card', 'auto', 'personal', 'student', 'home_improvement', 'other'}


def _finance_income(user):
    """Monthly gross income: sum of the user's active IncomeSource rows, falling back to
    the legacy preferences.monthlyGrossIncome number for users who haven't added sources."""
    try:
        rows = IncomeSource.query.filter(_visible(IncomeSource, user.id),
                                         IncomeSource.active.is_(True)).all()
        if rows:
            return round(sum(r.gross_monthly() for r in rows), 2)
    except Exception as e:
        logger.warning(f"_finance_income source sum failed: {e}")
    try:
        return float((user.preferences or {}).get('monthlyGrossIncome') or 0)
    except (TypeError, ValueError):
        return 0.0


def _seed_income_from_prefs(user):
    """One-time migration: if the user has a legacy preferences.monthlyGrossIncome but no
    IncomeSource rows yet, seed a single salaried source so the new UI shows their income."""
    try:
        if IncomeSource.query.filter_by(user_id=user.id).first():
            return
        monthly = float((user.preferences or {}).get('monthlyGrossIncome') or 0)
        if monthly <= 0:
            return
        db.session.add(IncomeSource(
            user_id=user.id, name='Primary income', owner='me', type='salary',
            annual_salary=round(monthly * 12.0, 2), pay_frequency='biweekly'))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning(f"_seed_income_from_prefs failed: {e}")


@app.route('/api/finance/accounts', methods=['GET'])
@require_api_auth
def finance_list_accounts():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    rows = FinanceAccount.query.filter(_visible(FinanceAccount, uid)).order_by(FinanceAccount.balance.desc()).all()
    return jsonify({'accounts': [a.to_dict() for a in rows]})


@app.route('/api/finance/accounts', methods=['POST'])
@require_api_auth
def finance_create_account():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required'}), 400
    t = (d.get('type') or 'cash').lower()
    a = FinanceAccount(user_id=uid, name=name[:120],
                       type=t if t in FINANCE_ACCOUNT_TYPES else 'other',
                       balance=float(d.get('balance') or 0), notes=(d.get('notes') or None))
    db.session.add(a)
    db.session.commit()
    return jsonify(a.to_dict()), 201


@app.route('/api/finance/accounts/<int:aid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_account(aid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    a = _get_editable(FinanceAccount, aid, uid)
    if not a:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(a)
        db.session.commit()
        return jsonify({'success': True})
    d = request.get_json() or {}
    if 'name' in d and (d.get('name') or '').strip():
        a.name = d['name'].strip()[:120]
    if 'type' in d:
        t = (d.get('type') or 'cash').lower()
        a.type = t if t in FINANCE_ACCOUNT_TYPES else 'other'
    if 'balance' in d:
        a.balance = float(d.get('balance') or 0)
    if 'notes' in d:
        a.notes = d.get('notes') or None
    db.session.commit()
    return jsonify(a.to_dict())


def _apply_transfer_to(x, raw):
    """Set where a transfer landed, and mark the row a transfer because it now is one.

    A destination is what distinguishes moving money from spending it, so setting one
    implies the category rather than asking the user to set both and stay consistent. The
    category is what the totals actually filter on, and letting the two disagree would put a
    transfer back into the spend figures with a destination attached -- the exact bug this
    field exists to fix.

    Refuses a transfer into the account it came from: that is a no-op, not a record.
    """
    kind, _, rid = (raw or '').partition(':')
    try:
        rid = int(rid)
    except (TypeError, ValueError):
        rid = None
    if kind == 'debt' and rid and Debt.query.filter_by(id=rid, user_id=x.user_id).first():
        if x.debt_id and x.debt_id == rid:
            raise ValueError('a transfer cannot land in the account it came from')
        x.to_debt_id, x.to_account_id = rid, None
    elif kind == 'account' and rid and FinanceAccount.query.filter_by(
            id=rid, user_id=x.user_id).first():
        if x.account_id and x.account_id == rid:
            raise ValueError('a transfer cannot land in the account it came from')
        x.to_account_id, x.to_debt_id = rid, None
    else:
        x.to_account_id = x.to_debt_id = None
    if x.to_account_id or x.to_debt_id:
        x.category = 'transfer'


def _apply_bill_paid_from(x, raw):
    """Set where a bill is paid from: a bank account or a credit card.

    Bills used to reach only FinanceAccount, so a charge that lands on a card -- a tax
    payment, a tuition instalment, an annual premium put on a rewards card -- had nowhere
    truthful to point and got recorded as coming out of checking on the due date. That is
    the wrong date as well as the wrong source: the cash actually leaves when the card is
    paid, which can be the better part of two months later.

    Refuses to charge a bill to the very card it pays off. That combination is not a typo
    worth guessing at -- it is a loop, and silently dropping half of it would leave the
    record looking deliberate.
    """
    kind, _, rid = (raw or '').partition(':')
    try:
        rid = int(rid)
    except (TypeError, ValueError):
        rid = None
    if kind == 'debt' and rid and Debt.query.filter_by(id=rid, user_id=x.user_id).first():
        if x.linked_debt_id and x.linked_debt_id == rid:
            raise ValueError('a bill cannot be charged to the same card it pays off')
        x.paid_by_debt_id, x.from_account_id = rid, None
    elif kind == 'account' and rid and FinanceAccount.query.filter_by(
            id=rid, user_id=x.user_id).first():
        x.from_account_id, x.paid_by_debt_id = rid, None
    else:
        x.from_account_id = x.paid_by_debt_id = None


def _clean_fee_lines(raw):
    """Normalise and bound a debt's fee rows, or None if nothing usable remains.

    Bounded here rather than trusted, same as the match bands and payroll deductions: these
    feed an effective-APR figure that gets compared against real loan rates, and a nonsense
    row would quietly distort the comparison.
    """
    out = []
    for row in (raw or [])[:20]:
        try:
            amt = round(float(row.get('amount') or 0), 2)
        except (AttributeError, TypeError, ValueError):
            continue
        if not (0 < amt <= 1000000):
            continue
        f = (row.get('frequency') or 'one_time').lower()
        out.append({'label': str(row.get('label') or 'Fee')[:60], 'amount': amt,
                    'frequency': f if f in Debt.FEE_PER_YEAR else 'one_time'})
    return out or None


def _opt_float(v):
    """A number, or None for anything blank. Distinguishing "not recorded" from zero is
    what lets a missing credit limit be reported instead of silently flattering a ratio."""
    if v in (None, ''):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _apply_promo_fields(x, d):
    """Set promo_ends_on / apr_after_promo from a request body. Returns an error string or None.

    Only keys present in the body are touched, and blank clears. An unreadable date is an
    error rather than a silent clear: dropping the end date would quietly turn a 21-month
    promotion back into a permanent 0%, which is the exact mistake these fields exist to stop.
    """
    if 'promo_ends_on' in d:
        raw = (d.get('promo_ends_on') or '').strip()
        when = _parse_csv_date(raw) if raw else None
        if raw and not when:
            return 'promo_ends_on is not a date'
        x.promo_ends_on = when
    if 'apr_after_promo' in d:
        v = _opt_float(d.get('apr_after_promo'))
        if v is not None and not 0 <= v < 100:
            return 'apr_after_promo must be a percentage'
        x.apr_after_promo = v
    return None


def _promo_note(d):
    """' until 2028-09-16, then 28.24%' for a debt dict on a promo, else ''. A 0% rate read
    to a model without its end date invites exactly the advice the promo fields prevent."""
    if not d.get('promo_active'):
        return ''
    return ' until %s, then %s%%' % (d.get('promo_ends_on'), d.get('apr_after_promo'))


def _by_current_rate(rows):
    """Highest rate charged today first. Not ORDER BY apr: a promo that has ended still has
    0 in that column, and would sort to the bottom of the list it should now top."""
    return sorted(rows, key=lambda x: -x.current_apr())


@app.route('/api/finance/debts', methods=['GET'])
@require_api_auth
def finance_list_debts():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    rows = _by_current_rate(Debt.query.filter(_visible(Debt, uid)).all())
    return jsonify({'debts': [x.to_dict() for x in rows]})


@app.route('/api/finance/debts', methods=['POST'])
@require_api_auth
def finance_create_debt():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required'}), 400
    t = (d.get('type') or 'other').lower()
    x = Debt(user_id=uid, name=name[:120], type=t if t in DEBT_TYPES else 'other',
             lender=(d.get('lender') or None), balance=float(d.get('balance') or 0),
             apr=float(d.get('apr') or 0), min_payment=float(d.get('min_payment') or 0),
             secured=bool(d.get('secured')), notes=(d.get('notes') or None),
             credit_limit=_opt_float(d.get('credit_limit')),
             fee_lines=_clean_fee_lines(d.get('fee_lines')))
    # An opening balance is read off a statement, so it already contains every payment
    # made up to the day it was read. Stamping that day is what stops the payment pass
    # retiring those payments a second time -- see _payment_floor.
    x.balance_as_of = _parse_csv_date((d.get('balance_as_of') or '').strip()) or date.today()
    # An APR is read off the same statement, so it is current as of the same day unless
    # the caller says otherwise. Stamped even when the APR is 0, because "0% as of today"
    # is a real promotional rate with an expiry, not an absent value.
    x.apr_as_of = _parse_csv_date((d.get('apr_as_of') or '').strip()) or date.today()
    err = _apply_promo_fields(x, d)
    if err:
        return jsonify({'error': err}), 400
    db.session.add(x)
    db.session.commit()
    return jsonify(x.to_dict()), 201


@app.route('/api/finance/debts/<int:did>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_debt(did):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    x = _get_editable(Debt, did, uid)
    if not x:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(x)
        db.session.commit()
        return jsonify({'success': True})
    d = request.get_json() or {}
    if 'name' in d and (d.get('name') or '').strip():
        x.name = d['name'].strip()[:120]
    if 'type' in d:
        t = (d.get('type') or 'other').lower()
        x.type = t if t in DEBT_TYPES else 'other'
    for f in ('lender', 'notes'):
        if f in d:
            setattr(x, f, d.get(f) or None)
    before_balance = float(x.balance or 0)
    before_apr = float(x.apr or 0)
    for f in ('balance', 'apr', 'min_payment', 'escrow_monthly'):
        if f in d:
            setattr(x, f, float(d.get(f) or 0))
    # A corrected balance is a fresh statement reading unless the caller says otherwise,
    # so it supersedes every payment up to today. Only a CHANGED figure restamps: editing
    # the APR alone must not silently re-date the balance and swallow the payments since.
    if 'balance_as_of' in d:
        x.balance_as_of = _parse_csv_date((d.get('balance_as_of') or '').strip())
    elif 'balance' in d and round(float(x.balance or 0), 2) != round(before_balance, 2):
        x.balance_as_of = date.today()
    # Same rule for the rate, judged independently: a caller correcting a balance has said
    # nothing about the APR, and re-dating an untouched rate would launder a stale number
    # into a fresh-looking one. Only a CHANGED APR restamps.
    if 'apr_as_of' in d:
        x.apr_as_of = _parse_csv_date((d.get('apr_as_of') or '').strip())
    elif 'apr' in d and round(float(x.apr or 0), 3) != round(before_apr, 3):
        x.apr_as_of = date.today()
    if 'secured' in d:
        x.secured = bool(d.get('secured'))
    if 'credit_limit' in d:
        # Blank clears it back to unknown, which is a different state from a zero limit.
        x.credit_limit = _opt_float(d.get('credit_limit'))
    if 'fee_lines' in d:
        x.fee_lines = _clean_fee_lines(d.get('fee_lines'))
    err = _apply_promo_fields(x, d)
    if err:
        db.session.rollback()
        return jsonify({'error': err}), 400
    db.session.commit()
    return jsonify(x.to_dict())


@app.route('/api/finance/income', methods=['PUT'])
@require_api_auth
def finance_set_income():
    """Store monthly gross income (for DTI) in the user's preferences."""
    if not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    try:
        inc = float(d.get('monthly_gross_income') or 0)
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid income'}), 400
    current_user.preferences = {**(current_user.preferences or {}), 'monthlyGrossIncome': inc}
    db.session.commit()
    return jsonify({'success': True, 'monthly_gross_income': inc})


INCOME_SOURCE_TYPES = {'salary', 'hourly', 'self_employed', 'other'}
INCOME_OWNERS = {'me', 'spouse', 'joint', 'other'}
PAY_FREQUENCIES = {'weekly', 'biweekly', 'semimonthly', 'monthly'}
WEEKEND_RULES = ('none', 'before', 'after')
INCOME_TAX_FORMS = {'W2', '1099', 'none'}


def _clean_match_tiers(raw):
    """Normalise and bound an employer match schedule, or None if nothing usable is left.

    Bounded here rather than trusted: a band with a nonsense width or rate would silently
    distort every match figure downstream, and the schedule is entered by hand from a plan
    document. Nothing about any particular plan is assumed — the shape is whatever the
    document says.
    """
    tiers = []
    for t in (raw or [])[:12]:
        try:
            w = round(float(t.get('employee_pct') or 0), 2)
            m = round(float(t.get('match_pct') or 0), 2)
        except (AttributeError, TypeError, ValueError):
            continue
        if 0 < w <= 100 and 0 <= m <= 500:
            tiers.append({'employee_pct': w, 'match_pct': m})
    return tiers or None


def _apply_income_fields(x, d):
    """Copy validated income fields from request dict d onto IncomeSource x."""
    if 'name' in d and (d.get('name') or '').strip():
        x.name = d['name'].strip()[:120]
    if 'owner' in d:
        o = (d.get('owner') or 'me').lower()
        x.owner = o if o in INCOME_OWNERS else 'me'
    if 'type' in d:
        t = (d.get('type') or 'salary').lower()
        x.type = t if t in INCOME_SOURCE_TYPES else 'salary'
    if 'pay_frequency' in d:
        f = (d.get('pay_frequency') or 'biweekly').lower()
        x.pay_frequency = f if f in PAY_FREQUENCIES else 'biweekly'
    if 'tax_form' in d:
        tf = (d.get('tax_form') or 'W2')
        x.tax_form = tf if tf in INCOME_TAX_FORMS else 'W2'
    if 'pay_day_2' in d:
        raw = d.get('pay_day_2')
        if raw in (None, '', 0, '0'):
            x.pay_day_2 = None
        else:
            try:
                n = int(raw)
            except (TypeError, ValueError):
                raise ValueError('pay_day_2 must be a day of the month')
            if not 1 <= n <= 31:
                raise ValueError('pay_day_2 must be between 1 and 31')
            x.pay_day_2 = n
    if 'weekend_rule' in d:
        r = (d.get('weekend_rule') or 'none').lower()
        if r not in WEEKEND_RULES:
            raise ValueError('weekend_rule must be one of: %s' % ', '.join(WEEKEND_RULES))
        x.weekend_rule = r
    if 'irregular' in d:
        x.irregular = bool(d.get('irregular'))
    for f in ('annual_salary', 'hourly_rate', 'hours_per_week', 'ot_multiplier',
              'ot_threshold_hours', 'estimated_annual', 'est_tax_rate'):
        if f in d:
            try:
                setattr(x, f, float(d.get(f) or 0))
            except (TypeError, ValueError):
                pass
    if 'next_pay_date' in d:
        npd = (d.get('next_pay_date') or '').strip()
        try:
            x.next_pay_date = datetime.strptime(npd, '%Y-%m-%d').date() if npd else None
        except ValueError:
            x.next_pay_date = None

    # ---- payroll detail, which belongs to this job rather than to the household
    if 'pretax_retirement_mode' in d:
        m = (d.get('pretax_retirement_mode') or '').lower()
        if m in ('amount', 'percent'):
            x.pretax_retirement_mode = m
    for f in ('pretax_retirement_pct', 'roth_retirement_pct'):
        if f in d:
            try:
                # A deferral over 100% of pay is a typo, not a plan.
                setattr(x, f, min(max(float(d.get(f) or 0), 0.0), 100.0))
            except (TypeError, ValueError):
                pass
    for f in ('pretax_retirement_annual', 'roth_retirement_annual', 'pretax_other_annual',
              'pretax_health_annual', 'pretax_hsa_annual', 'posttax_deductions_annual',
              'ytd_federal_withheld', 'ytd_state_withheld'):
        if f in d:
            try:
                setattr(x, f, max(float(d.get(f) or 0), 0.0))
            except (TypeError, ValueError):
                pass
    if 'employer_match_tiers' in d:
        x.employer_match_tiers = _clean_match_tiers(d.get('employer_match_tiers'))
    if 'payroll_deductions' in d:
        # Entered per check, straight off the stub. Bounded and normalised here rather than
        # trusted, the same as the match bands.
        lines = []
        for row in (d.get('payroll_deductions') or [])[:30]:
            try:
                amt = round(float(row.get('per_check') or 0), 2)
            except (AttributeError, TypeError, ValueError):
                continue
            if not (0 < amt <= 100000):
                continue
            t = (row.get('treatment') or 'posttax').lower()
            lines.append({'label': str(row.get('label') or 'Deduction')[:60],
                          'per_check': amt,
                          'treatment': t if t in ('section125', 'posttax') else 'posttax'})
        x.payroll_deductions = lines or None
    if 'ytd_as_of' in d:
        raw = (d.get('ytd_as_of') or '').strip()
        try:
            x.ytd_as_of = datetime.strptime(raw, '%Y-%m-%d').date() if raw else None
        except ValueError:
            x.ytd_as_of = None
    if 'active' in d:
        x.active = bool(d.get('active'))


@app.route('/api/finance/incomes', methods=['GET'])
@require_api_auth
def finance_list_incomes():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    user = User.query.get(uid)
    _seed_income_from_prefs(user)  # one-time migration of the legacy single number
    rows = IncomeSource.query.filter(_visible(IncomeSource, uid)).order_by(IncomeSource.created_at).all()
    active = [r for r in rows if r.active]
    return jsonify({
        'incomes': [r.to_dict(include_events=True) for r in rows],
        'total_gross_monthly': round(sum(r.gross_monthly() for r in active), 2),
        'total_gross_annual': round(sum(r.gross_annual() for r in active), 2),
        'total_net_monthly': round(sum(r.net_monthly() for r in active), 2),
        'total_tax_setaside_monthly': round(sum(r.tax_setaside_monthly() for r in active), 2),
    })


@app.route('/api/finance/incomes', methods=['POST'])
@require_api_auth
def finance_create_income():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required'}), 400
    x = IncomeSource(user_id=uid, name=name[:120])
    # A rejected value is the caller's mistake, not a server fault. Letting the
    # ValueError escape returns a 500 AND leaves the session dirty, so the NEXT request
    # fails its user lookup and answers 401 -- a validation error that logs you out.
    try:
        _apply_income_fields(x, d)
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.add(x)
    db.session.commit()
    return jsonify(x.to_dict()), 201


@app.route('/api/finance/incomes/<int:iid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_income(iid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    x = _get_editable(IncomeSource, iid, uid)
    if not x:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(x)
        db.session.commit()
        return jsonify({'success': True})
    try:
        _apply_income_fields(x, request.get_json() or {})
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify(x.to_dict(include_events=True))


@app.route('/api/finance/incomes/<int:iid>/events', methods=['GET', 'POST'])
@require_api_auth
def finance_income_events(iid):
    """List or log actual payments (commission checks) against an irregular income source."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    src = _get_editable(IncomeSource, iid, uid)
    if not src:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'GET':
        return jsonify({'events': [e.to_dict() for e in src.events]})
    d = request.get_json() or {}
    dt = (d.get('date') or '').strip()
    try:
        edate = datetime.strptime(dt, '%Y-%m-%d').date() if dt else date.today()
    except ValueError:
        return jsonify({'error': 'invalid date (YYYY-MM-DD)'}), 400
    try:
        amt = float(d.get('gross_amount') or 0)
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid gross_amount'}), 400
    ev = IncomeEvent(income_source_id=src.id, user_id=uid, date=edate,
                     gross_amount=amt, description=(d.get('description') or None))
    db.session.add(ev)
    db.session.commit()
    # Return the refreshed source (annualization now reflects the new event).
    return jsonify({'event': ev.to_dict(), 'source': src.to_dict(include_events=True)}), 201


@app.route('/api/finance/incomes/<int:iid>/events/<int:eid>', methods=['DELETE'])
@require_api_auth
def finance_delete_income_event(iid, eid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    ev = IncomeEvent.query.filter_by(id=eid, income_source_id=iid, user_id=uid).first()
    if not ev:
        return jsonify({'error': 'Not found'}), 404
    db.session.delete(ev)
    db.session.commit()
    return jsonify({'success': True})


# Must stay in step with RecurringBill.FREQ_PER_YEAR, which is what turns any of these
# into a monthly figure for the budget floor.
BILL_FREQUENCIES = {'weekly', 'biweekly', 'semimonthly', 'monthly', 'quarterly',
                    'semiannual', 'annual', 'one_time'}
BUDGET_KINDS = {'expense', 'savings', 'income'}
# Schedule F, Part II. A farm's costs do not map onto a household's: "groceries" and
# "subscriptions" say nothing about seed, feed or custom hire, and at tax time the return
# wants these lines specifically. Slugs carry the farm_ prefix so they cannot collide with
# a household category of the same name — insurance, utilities, taxes and repairs all exist
# in both worlds and mean different things.
FARM_CATEGORIES = {
    'farm_car_truck': 'Car and truck',
    'farm_chemicals': 'Chemicals',
    'farm_conservation': 'Conservation expenses',
    'farm_custom_hire': 'Custom hire (machine work)',
    'farm_depreciation': 'Depreciation',
    'farm_employee_benefits': 'Employee benefit programs',
    'farm_feed': 'Feed',
    'farm_fertilizer': 'Fertilizer and lime',
    'farm_freight': 'Freight and trucking',
    'farm_fuel': 'Gasoline, fuel and oil',
    'farm_insurance': 'Insurance (other than health)',
    'farm_interest': 'Interest',
    'farm_labor': 'Labor hired',
    'farm_pension': 'Pension and profit-sharing',
    'farm_rent_lease': 'Rent or lease',
    'farm_repairs': 'Repairs and maintenance',
    'farm_seeds': 'Seeds and plants',
    'farm_storage': 'Storage and warehousing',
    'farm_supplies': 'Supplies',
    'farm_taxes': 'Taxes',
    'farm_utilities': 'Utilities',
    'farm_vet': 'Veterinary, breeding and medicine',
    'farm_other': 'Other farm expenses',
}

# Schedule C lines, worded for a small service business such as a real estate agent. The
# extras beyond the form's own lines are the ones agents actually spend on -- MLS and board
# dues, continuing education, lockboxes and signs -- so they are not all dumped in "other".
BUSINESS_CATEGORIES = {
    'biz_advertising': 'Advertising (signs, listings, photography)',
    'biz_car_truck': 'Car and truck, actual expenses (not with standard mileage)',
    'biz_parking_tolls': 'Parking and tolls',
    'biz_commissions_fees': 'Commissions and fees (brokerage splits, transaction fees)',
    'biz_contract_labor': 'Contract labor',
    'biz_depreciation': 'Depreciation',
    'biz_insurance': 'Insurance (E&O, business)',
    'biz_interest': 'Interest (business)',
    'biz_legal_professional': 'Legal and professional services',
    'biz_office': 'Office expense',
    'biz_rent_lease': 'Rent or lease',
    'biz_repairs': 'Repairs and maintenance',
    'biz_supplies': 'Supplies (lockboxes, staging)',
    'biz_taxes_licenses': 'Taxes and licenses (license renewal)',
    'biz_travel': 'Travel',
    'biz_meals': 'Meals (50% deductible)',
    'biz_utilities': 'Utilities',
    'biz_phone_internet': 'Phone and internet (business share)',
    'biz_dues_subscriptions': 'Dues and subscriptions (MLS, board, association)',
    'biz_education': 'Continuing education',
    'biz_gifts': 'Client gifts ($25 per person limit)',
    'biz_other': 'Other business expenses',
}

# Which extra categories each kind of books offers on top of the household set.
ENTITY_CATEGORY_SETS = {'farm': FARM_CATEGORIES, 'business': BUSINESS_CATEGORIES}

# Business meals are half deductible; everything else in the books counts in full.
_HALF_DEDUCTIBLE = {'biz_meals'}

# Categories that claim the SAME cost the standard mileage rate already covers. A book
# cannot have both for one vehicle: the rate includes fuel, oil, repairs, insurance and
# depreciation, so a car-and-truck expense row beside a logged trip deducts the same mile
# twice. Only _business_books warns -- see _vehicle_method_conflict.
#
# farm_fuel is deliberately NOT in here. Schedule F splits the two on purpose: line 10
# "Car and truck" is the vehicle, line 14 "Gasoline, fuel and oil" is the equipment. A farm
# that logs truck miles AND buys tractor diesel is doing the right thing in both places,
# and flagging that pairing would cry wolf on the single most common farm arrangement --
# which is this install's own (one Silverado on mileage for the realty, tractors on diesel
# for the farm). Off-road equipment has no mileage option, so there is nothing to conflict.
VEHICLE_ACTUAL_CATEGORIES = {'biz_car_truck', 'farm_car_truck'}

# IRS business standard mileage rates, by the date they took effect. 2026 changed mid-year:
# fuel prices pushed the rate from 72.5 to 76 cents for July through December, so a trip's
# rate depends on its date, not just its year.
MILEAGE_RATES = [(date(2024, 1, 1), 0.67), (date(2025, 1, 1), 0.70),
                 (date(2026, 1, 1), 0.725), (date(2026, 7, 1), 0.76)]


def mileage_rate(on):
    rate = MILEAGE_RATES[0][1]
    for start, r in MILEAGE_RATES:
        if on >= start:
            rate = r
    return rate


def categories_for_entity(kind):
    """Category slugs valid for a set of books of this kind, household ones included.

    Household categories stay available everywhere on purpose: a farm still buys insurance
    through the same account, and forcing a choice between the two vocabularies would make
    some spending unrecordable.
    """
    return set(HOUSEHOLD_CATEGORIES) | set(ENTITY_CATEGORY_SETS.get(kind or '', {}))


def category_label(slug):
    """Human name for a slug. Farm lines read as their Schedule F wording."""
    return FARM_CATEGORIES.get(slug) or BUSINESS_CATEGORIES.get(slug) or (slug or '').replace('_', ' ')


HOUSEHOLD_CATEGORIES = {'housing', 'utilities', 'transportation', 'insurance', 'food',
                        'debt', 'subscriptions', 'healthcare', 'childcare', 'savings',
                        'entertainment', 'personal', 'taxes', 'education', 'transfer',
                        'other'}

# Categories that move money rather than spend it. Excluded from every spend total: a
# transfer between your own accounts, and a credit-card payment, are the same dollars in a
# new place. Counting them as spending double-counts -- the purchase was already recorded
# when the card was used -- and it is what made one month read as $75,706 of outgoings
# against $13,000 of income.
NON_SPEND_CATEGORIES = {'transfer'}

# Everything accepted anywhere. Validation uses this so a farm category is never rejected
# just because the record has not been tagged to the farm yet — the tag and the category
# are set in the same form, and the order the fields happen to be applied in should not
# decide whether the save works.
BUDGET_CATEGORIES = set(HOUSEHOLD_CATEGORIES) | set(FARM_CATEGORIES) | set(BUSINESS_CATEGORIES)


# Merchant/description keyword -> budget category, first match wins. Deliberately dumb and
# deterministic: auto-categorizing a 400-row import must not cost an AI call (see the Phase 0
# cost controls), and a wrong guess is one dropdown away from fixed.
# Wordings that mean "a payment toward a card", and nothing else.
#
# Kept apart from the general transfer rule because the two need opposite treatment at
# sync time. Plaid classifies a card payment as LOAN_PAYMENTS, which maps to 'debt' --
# spending -- and the purchases that payment settles were already counted when the card
# was used. So these have to beat Plaid's own category.
#
# The general transfer words cannot: 'transfer' matches "Online Transfer to CHK ...08",
# which on one real household was repaying a family member. That is spending wearing a
# transfer's clothes, and letting it outrank Plaid would hide it. These phrases do not
# appear on genuine spending.
CARD_PAYMENT_WORDS = ('epayment', 'card ending', 'payment thank you', 'payment-thank you',
                      'autopay', 'card online', 'online payment', 'mobile payment',
                      'payment to chase')


def _looks_like_card_payment(text):
    t = (text or '').lower()
    # Banks abbreviate. "CAPITAL ONE ONLINE PYMT" and "CAPITAL ONE MOBILE PYMT" are the
    # same event as "ONLINE PAYMENT, THANK YOU", which this already caught, but they
    # matched none of the words above -- so Plaid's LOAN_PAYMENTS won and two card-payment
    # credits landed in 'debt' as negative rows, subtracting $2,817.51 from the very
    # category their other half belongs to. Normalising the spelling beats adding
    # 'online pymt' and 'mobile pymt' to the list: every phrase above now covers its
    # abbreviation too, including the ones the next bank will spell this way.
    for abbr in ('pymt', 'pmt'):
        t = t.replace(abbr, 'payment')
    return any(w in t for w in CARD_PAYMENT_WORDS)


# Wordings that name an ACCOUNT the money moved to or from, rather than a payee. These are
# checked ahead of Plaid's category, like the card wordings above and for the same reason:
# which direction money moved between two of your own accounts is not something a merchant
# categoriser can know better than the description does. Plaid labelled "Online Transfer to
# CHK ...0849" a LOAN_PAYMENT, which maps to 'debt' -- and because that is truthy the
# keyword rules were never consulted, so $550 of moving money between two of his own
# chequing accounts read as debt service. 'xfer' is the same story at $2.99.
#
# Deliberately narrow, and narrower than the transfer rule in SPEND_CATEGORY_RULES: every
# phrase has to name chequing, savings or a transfer in so many words. 'autopay' and
# 'online payment' are kept OUT even though they sit in that rule, because "DTE ENERGY
# AUTOPAY" is the electric bill, and a bare 'online transfer' is out too -- "Online
# Transfer to WATERCRESS FIN" would be a loan payment, not an internal move.
ACCOUNT_TRANSFER_WORDS = ('bank transfer', 'internal transfer', 'transfer to chk',
                          'transfer to sav', 'xfer', 'to checking', 'to savings',
                          'from checking', 'from savings')


def _looks_like_account_transfer(text):
    return any(w in (text or '').lower() for w in ACCOUNT_TRANSFER_WORDS)


def _looks_like_balance_transfer(text):
    """A balance moved from one card to another: the same debt at a new address.

    Plaid calls it a LOAN_PAYMENT, which maps to 'debt', so a $14,150 transfer would read as
    $14,150 of spending in one month. Pairing cannot be relied on to catch it, because the
    old card is often credited a week or two after the new one is charged and
    TRANSFER_PAIR_DAYS is four. The FEE is excluded: that is money actually spent.

    Citi never says "balance transfer". It sends "BALCON AUTHORIZATION", for balance
    consolidation, and one of those read as $14,599.99 of everyday spending. Only as the
    first word: "EL BALCON" is somewhere to eat.
    """
    t = (text or '').lower().strip()
    return ('balance transfer' in t or bool(re.match(r'bal(ance)? ?con(solidation)?\b', t))) and 'fee' not in t


SPEND_CATEGORY_RULES = [
    # Money moving, not money spent -- see NON_SPEND_CATEGORIES. Deliberately ahead of the
    # card rules: 'AMEX EPAYMENT' is a payment TOWARD a card, and the purchases it settles
    # were already recorded when the card was used. Counting it again as 'debt' is the
    # double-count that made a month of transfers read as $75,706 of spending.
    ('transfer', ('transfer', 'to checking', 'to savings', 'from checking', 'from savings',
                  'epayment', 'card online', 'online payment', 'payment thank you',
                  'payment-thank you',
                  # "Payment to Chase card ending in 4807" matched none of the above and
                  # landed in 'debt', so a card payment counted as spending AND the
                  # purchases it settled counted again when the card was used.
                  'card ending', 'payment to chase', 'mobile payment',
                  # The abbreviated spellings, for the CSV importer -- which never calls
                  # _looks_like_card_payment and so cannot benefit from the normalising it
                  # does. Both phrases are specific enough to mean nothing else; the bare
                  # 'pymt' is deliberately NOT here, because 'UWM MORTGAGE PYMT' is the
                  # mortgage and 'NELNET LOAN PMT' is debt service.
                  'online pymt', 'mobile pymt',
                  'autopay', 'bank transfer', 'internal transfer', 'ach withdrawal',
                  # Buying an asset moves money; it does not consume it. A weekly $50
                  # into a brokerage and a crypto purchase are the same kind of event as
                  # 'to savings', and filing them as spending overstates outgoings by
                  # the amount you managed to invest -- the exact inversion that made a
                  # month of internal moves read as $75,706 of spending. On real data
                  # these were landing in 'other': $500 of SoFi Securities across ten
                  # weekly buys and $770 of Kraken.
                  'sofi securities', 'kraken')),
    # 'uwm' and 'unitedwholesale' are the mortgage servicer by name. The generic words
    # below never matched it, so four identical $3,103.88 payments were filed as 'other'
    # and only the two that were hand-corrected ever read as housing. A lender's name is
    # not a synonym for 'mortgage', and the importer has to be told it.
    ('housing', ('rent', 'mortgage', 'hoa ', 'property mgmt', 'landlord',
                 'uwm', 'unitedwholesale')),
    ('utilities', ('electric', 'energy', 'water dept', 'sewer', 'utility', 'comcast', 'xfinity',
                   'verizon', 'at&t', 'spectrum', 't-mobile', 'internet')),
    ('transportation', ('shell', 'exxon', 'chevron', 'sunoco', 'wawa', 'speedway', 'uber', 'lyft',
                        'parking', 'toll', 'e-zpass', 'dmv', 'autozone', 'jiffy lube')),
    ('insurance', ('insurance', 'geico', 'allstate', 'progressive', 'state farm')),
    # 'costco' and 'walmart' are deliberately absent: both sell fuel under the same
    # merchant name, and this rule only runs when Plaid has no category of its own -- so
    # forcing 'food' here is how a tank of petrol ends up in the grocery budget. Left
    # uncategorised they fall to 'other' and can be filed in bulk, which is honest.
    ('food', ('grocer', 'wegmans', 'kroger', 'safeway', 'aldi', 'trader joe', 'whole foods',
              'restaurant', 'pizza', 'coffee', 'starbucks',
              'doordash', 'grubhub', 'ubereats', 'chipotle', 'mcdonald')),
    ('subscriptions', ('netflix', 'spotify', 'hulu', 'disney+', 'patreon', 'adobe', 'github',
                       'openai', 'anthropic', 'subscription', 'icloud', 'dropbox')),
    ('healthcare', ('pharmacy', 'cvs', 'walgreens', 'dental', 'medical', 'clinic', 'hospital',
                    'optometr', 'urgent care')),
    ('childcare', ('daycare', 'childcare', 'preschool', 'babysit')),
    ('entertainment', ('cinema', 'theater', 'steam games', 'playstation', 'xbox', 'concert',
                       'ticketmaster', 'stubhub')),
    # Interest and late fees are the cost of carrying the debt, not a payment against it,
    # and they are the single most expensive thing a set of household books can hide. Ten
    # rows under three different wordings -- "Interest Charge on Purchases", "INTEREST
    # CHARGED TO STANDARD PURCH", "INTEREST CHARGE:PURCHASES" -- totalled $3,826.86 over
    # 139 days of records, a $10,048.95 annual rate, and every one of them sat in 'other'
    # between an Amazon order and a Home Depot run. A category total cannot prompt a
    # payoff decision it never shows.
    ('debt', ('loan pmt', 'student loan', 'card payment', 'credit card pmt',
              'interest charge', 'interest charged', 'late fee')),
    # Deliberately AFTER debt: 'student loan' is debt service, and an education rule
    # placed first would claim it. No bare 'student' or 'college' here for the same
    # reason -- they appear inside merchant names and place names that have nothing to do
    # with tuition.
    ('education', ('tuition', 'asu student', 'nbs-asu', 'bursar')),
    ('taxes', ('irs ', 'us treasury', 'tax pmt', 'franchise tax')),
]

# Date layouts seen in real bank exports, tried in order when no explicit date_format is given.
CSV_DATE_FORMATS = ('%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y', '%Y/%m/%d', '%d-%b-%Y', '%b %d, %Y',
                    '%m-%d-%Y', '%d/%m/%Y')


def _guess_spend_category(text):
    t = (text or '').lower()
    # Ahead of the rules, because the first of them claims anything containing 'transfer'
    # and would file the fee as money that merely moved.
    if _looks_like_balance_transfer(text):
        return 'transfer'
    if 'balance transfer' in t and 'fee' in t:
        return 'debt'
    for cat, keys in SPEND_CATEGORY_RULES:
        if any(k in t for k in keys):
            return cat
    return 'other'


def _resolve_category(plaid_category, text):
    """Plaid's category where it says something, the keyword rules where it does not.

    Plaid's personal_finance_category beats keyword matching on a merchant name and should
    win -- but 'other' is not an answer. It is where BANK_FEES, TRANSFER_OUT,
    GENERAL_SERVICES and every primary we have no mapping for all land, so it carries no
    information at all. It is still truthy, and `pc.category_for(txn) or guess(...)` treated
    it as a verdict, which meant the keyword rules were never consulted for any of it.

    That is not hypothetical. The mortgage rule shipped on 2026-11-05 made
    _guess_spend_category('UWM') return 'housing', it was verified in the running pod, and
    the very next sync still filed $3,103.88 of mortgage into 'other' -- because Plaid
    labels that ACH with one of the three primaries above and the keyword rule was never
    reached. A fix that the import path cannot consult is not a fix.

    So: a specific answer from either side beats 'other' from Plaid, and Plaid still wins
    whenever it is specific.
    """
    guess = _guess_spend_category(text)
    if plaid_category and plaid_category != 'other':
        return plaid_category
    if guess and guess != 'other':
        return guess
    return plaid_category or guess or 'other'


def _parse_csv_date(s, explicit=None):
    s = (s or '').strip()
    if not s:
        return None
    for fmt in ([explicit] if explicit else []) + list(CSV_DATE_FORMATS):
        try:
            return datetime.strptime(s, fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def _parse_csv_amount(s):
    """Bank exports write money as '$1,234.56', '(45.00)' for negatives, or bare. Returns None
    if there is no number in there at all."""
    t = str(s or '').strip()
    if not t:
        return None
    neg = t.startswith('(') and t.endswith(')')
    t = t.strip('()').replace('$', '').replace(',', '').replace(' ', '')
    if not t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _month_bounds(month=None):
    """('YYYY-MM' or None) -> (first_day, last_day). Defaults to the current month."""
    today = date.today()
    first = date(today.year, today.month, 1)
    if month:
        try:
            y, m = str(month).split('-')[:2]
            first = date(int(y), int(m), 1)
        except (ValueError, TypeError, IndexError):
            pass
    nxt = date(first.year + (1 if first.month == 12 else 0), (first.month % 12) + 1, 1)
    return first, nxt - timedelta(days=1)


# A spread longer than three years is a capital purchase, not a budget line.
MAX_SPREAD_MONTHS = 36


def _spend_actuals(user_id, start, end, detail=False):
    """Budget spend per category over [start, end]. Refunds are negative, so they net out.

    A purchase spread over several months contributes its share to each month it covers,
    whenever it was paid -- so the query reaches back far enough to catch a prebuy made
    months ago that is still being used this month. With detail=True also returns the
    spread portion per category, so the card can say how much of a month is a bulk buy.
    """
    rows = SpendTransaction.query.filter(
        _visible(SpendTransaction, user_id),
        SpendTransaction.posted_at >= start,
        SpendTransaction.posted_at <= end).all()
    out, spread = {}, {}
    for t in rows:
        c = t.category or 'other'
        if c in NON_SPEND_CATEGORIES or (t.spread_months or 1) > 1:
            continue            # spread purchases are counted by coverage below
        out[c] = out.get(c, 0) + float(t.amount or 0)

    # A spread can start before the payment (paid late) or after it (a prebuy), so look a
    # full spread-length either side of the window.
    reach = timedelta(days=31 * (MAX_SPREAD_MONTHS + 1))
    for t in SpendTransaction.query.filter(
            _visible(SpendTransaction, user_id),
            SpendTransaction.spread_months > 1,
            SpendTransaction.posted_at >= start - reach,
            SpendTransaction.posted_at <= end + reach).all():
        c = t.category or 'other'
        if c in NON_SPEND_CATEGORIES:
            continue
        m = date(start.year, start.month, 1)
        while m <= end:
            share = t.spread_share(m)
            if share:
                out[c] = out.get(c, 0) + share
                spread[c] = spread.get(c, 0) + share
            m = date(m.year + (m.month // 12), m.month % 12 + 1, 1)
    out = {c: round(v, 2) for c, v in out.items()}
    spread = {c: round(v, 2) for c, v in spread.items()}
    return (out, spread) if detail else out


def _spend_rows(user_id, start, end):
    """(transaction, amount, first-of-month) for everything that counts as spending.

    Mirrors _spend_actuals exactly -- transfers excluded, a spread purchase contributing
    its monthly shares rather than its face value -- so anything measured here adds up to
    what the budget shows.
    """
    for t in SpendTransaction.query.filter(
            _visible(SpendTransaction, user_id),
            SpendTransaction.posted_at >= start,
            SpendTransaction.posted_at <= end).all():
        if (t.category or 'other') in NON_SPEND_CATEGORIES or (t.spread_months or 1) > 1:
            continue
        yield t, float(t.amount or 0), date(t.posted_at.year, t.posted_at.month, 1)

    reach = timedelta(days=31 * (MAX_SPREAD_MONTHS + 1))
    for t in SpendTransaction.query.filter(
            _visible(SpendTransaction, user_id),
            SpendTransaction.spread_months > 1,
            SpendTransaction.posted_at >= start - reach,
            SpendTransaction.posted_at <= end + reach).all():
        if (t.category or 'other') in NON_SPEND_CATEGORIES:
            continue
        m = date(start.year, start.month, 1)
        while m <= end:
            share = t.spread_share(m)
            if share:
                yield t, share, m
            m = date(m.year + (m.month // 12), m.month % 12 + 1, 1)


def _spend_items(user_id, start, end):
    """The same spending _spend_actuals totals, but one (merchant, category, amount)
    at a time.

    Needed because an average can be destroyed by a single row, and a total cannot tell
    you that.
    """
    for t, amount, _month in _spend_rows(user_id, start, end):
        yield (t.merchant or t.description or ''), (t.category or 'other'), amount


def _apply_spend_fields(x, d):
    if 'posted_at' in d:
        s = (d.get('posted_at') or '').strip()
        pd_ = _parse_csv_date(s)
        if pd_:
            x.posted_at = pd_
    if 'description' in d and (d.get('description') or '').strip():
        x.description = d['description'].strip()[:200]
    if 'merchant' in d:
        x.merchant = (d.get('merchant') or None)
    if 'category' in d:
        c = (d.get('category') or 'other').lower()
        x.category = c if c in BUDGET_CATEGORIES else 'other'
        # A person said so. The sync must not quietly undo it on the next update.
        x.category_locked = True
        if x.category not in NON_SPEND_CATEGORIES and x.full_amount is None:
            x.repeat_of_id = None       # they say it is a purchase of its own
    if 'amount' in d:
        try:
            amount = round(float(d.get('amount') or 0), 2)
            if x.repeat_of_id and amount != round(float(x.amount or 0), 2):
                x.repeat_of_id = x.full_amount = None       # theirs now, not a worked-out share
            x.amount = amount
        except (TypeError, ValueError):
            pass
    if 'paid_from' in d:
        # "kind:id", because a FinanceAccount and a Debt can share an id and a bare number
        # cannot say which was meant.
        raw = (d.get('paid_from') or '')
        kind, _, rid = raw.partition(':')
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            rid = None
        if kind == 'debt' and rid and Debt.query.filter_by(id=rid, user_id=x.user_id).first():
            x.debt_id, x.account_id = rid, None
        elif kind == 'account' and rid and FinanceAccount.query.filter_by(
                id=rid, user_id=x.user_id).first():
            x.account_id, x.debt_id = rid, None
        else:
            x.account_id = x.debt_id = None
    if 'account_id' in d:
        try:
            x.account_id = int(d['account_id']) if d.get('account_id') not in (None, '') else None
        except (TypeError, ValueError):
            x.account_id = None
    if 'spread_months' in d:
        raw = d.get('spread_months')
        if raw in (None, ''):
            x.spread_months = None
        else:
            try:
                n = int(float(raw))
            except (TypeError, ValueError):
                raise ValueError('spread_months must be a whole number of months')
            if not 1 <= n <= MAX_SPREAD_MONTHS:
                raise ValueError('a purchase can be spread over 1 to %d months' % MAX_SPREAD_MONTHS)
            x.spread_months = n if n > 1 else None
    if 'spread_start' in d:
        raw = (d.get('spread_start') or '').strip()
        if not raw:
            x.spread_start = None
        else:
            try:
                parsed = datetime.strptime(raw[:7], '%Y-%m').date()
            except ValueError:
                raise ValueError('spread_start must be a month, YYYY-MM')
            x.spread_start = date(parsed.year, parsed.month, 1)
    if not x.spread_months:
        x.spread_start = None       # a start month means nothing without a spread
    if 'transfer_to' in d:
        _apply_transfer_to(x, d.get('transfer_to'))
    if 'pending' in d:
        x.pending = bool(d.get('pending'))
    if 'notes' in d:
        x.notes = (d.get('notes') or None)


def _apply_bill_fields(x, d):
    if 'name' in d and (d.get('name') or '').strip():
        x.name = d['name'].strip()[:120]
    if 'payee' in d:
        x.payee = (d.get('payee') or None)
    if 'category' in d:
        c = (d.get('category') or 'other').lower()
        x.category = c if c in BUDGET_CATEGORIES else 'other'
        # A person said so. The sync must not quietly undo it on the next update.
        x.category_locked = True
    if 'frequency' in d:
        f = (d.get('frequency') or 'monthly').lower()
        # Refused rather than coerced. Falling back to 'monthly' silently changes what the
        # number MEANS -- a semiannual bill quietly became a 6x overstatement, and the only
        # symptom was a property-tax line claiming $32,938 a year. A category that does not
        # match can safely become 'other'; a frequency cannot.
        if f not in BILL_FREQUENCIES:
            raise ValueError('frequency must be one of: %s' % ', '.join(sorted(BILL_FREQUENCIES)))
        x.frequency = f
    if 'amount' in d:
        try:
            x.amount = float(d.get('amount') or 0)
        except (TypeError, ValueError):
            pass
    if 'due_day' in d:
        try:
            x.due_day = int(d['due_day']) if d.get('due_day') not in (None, '') else None
        except (TypeError, ValueError):
            x.due_day = None
    if 'next_due_date' in d:
        nd = (d.get('next_due_date') or '').strip()
        try:
            x.next_due_date = datetime.strptime(nd, '%Y-%m-%d').date() if nd else None
        except ValueError:
            x.next_due_date = None
    if 'autopay' in d:
        x.autopay = bool(d.get('autopay'))
    for f in ('linked_debt_id', 'from_account_id', 'paid_by_debt_id'):
        if f in d:
            try:
                setattr(x, f, int(d[f]) if d.get(f) not in (None, '') else None)
            except (TypeError, ValueError):
                setattr(x, f, None)
    # After linked_debt_id, so the pays-off-itself check sees the value being saved now
    # rather than whatever was on the row before.
    if 'paid_from' in d:
        _apply_bill_paid_from(x, d.get('paid_from'))
    if 'notes' in d:
        x.notes = (d.get('notes') or None)
    if 'active' in d:
        x.active = bool(d.get('active'))


@app.route('/api/finance/bills', methods=['GET', 'POST'])
@require_api_auth
def finance_bills():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'GET':
        rows = RecurringBill.query.filter(_visible(RecurringBill, uid)).order_by(RecurringBill.category, RecurringBill.name).all()
        return jsonify({
            'bills': [b.to_dict() for b in rows],
            'total_monthly': round(sum(b.monthly_amount() for b in rows if b.active), 2),
        })
    d = request.get_json() or {}
    if not (d.get('name') or '').strip():
        return jsonify({'error': 'name is required'}), 400
    b = RecurringBill(user_id=uid, name='')
    try:
        _apply_bill_fields(b, d)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db.session.add(b)
    db.session.commit()
    return jsonify(b.to_dict()), 201


@app.route('/api/finance/bills/<int:bid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_bill(bid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    b = _get_editable(RecurringBill, bid, uid)
    if not b:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(b)
        db.session.commit()
        return jsonify({'success': True})
    try:
        _apply_bill_fields(b, request.get_json() or {})
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify(b.to_dict())


@app.route('/api/finance/budgets', methods=['GET', 'POST'])
@require_api_auth
def finance_budgets():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'GET':
        month = request.args.get('month')
        return jsonify({'budgets': _budget_rollup(uid, month),
                        'month': _month_bounds(month)[0].strftime('%Y-%m')})
    d = request.get_json() or {}
    cat = (d.get('category') or '').strip().lower()
    if not cat:
        return jsonify({'error': 'category is required'}), 400
    cat = cat if cat in BUDGET_CATEGORIES else 'other'
    row = BudgetCategory.query.filter_by(user_id=uid, category=cat).first()
    if not row:
        row = BudgetCategory(user_id=uid, category=cat)
        db.session.add(row)
    try:
        row.monthly_limit = float(d.get('monthly_limit') or 0)
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid monthly_limit'}), 400
    k = (d.get('kind') or 'expense').lower()
    row.kind = k if k in BUDGET_KINDS else 'expense'
    if 'notes' in d:
        row.notes = (d.get('notes') or None)
    db.session.commit()
    return jsonify(row.to_dict()), 201


@app.route('/api/finance/budgets/<int:bid>', methods=['DELETE'])
@require_api_auth
def finance_delete_budget(bid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    row = _get_editable(BudgetCategory, bid, uid)
    if not row:
        return jsonify({'error': 'Not found'}), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify({'success': True})


# ===================== HOUSEHOLDS: shared finances between partners =====================
# Sharing is per-record (share_level on each model), not all-or-nothing, because "my spouse
# sees the joint checking but not my personal card" is the normal case. Two levels: 'view'
# lets a partner see a record and have it roll into household totals; 'edit' also lets them
# change it. Anything left 'none' stays private even inside a household.
#
# PlaidItem and TaxProfile are deliberately NOT shareable: a bank access token stays
# owner-only regardless of what the household agrees to share, and a tax profile describes
# one filer's return rather than a joint asset.

SHARE_LEVELS = ('none', 'view', 'edit')


def _household_ids(user_id):
    """Households this user is an ACTIVE member of. Pending invitations grant nothing."""
    rows = HouseholdMember.query.filter_by(user_id=user_id, status='active').all()
    return [r.household_id for r in rows]


def _household_partner_ids(user_id):
    """Other active members of this user's households — whose shared records they may see."""
    hids = _household_ids(user_id)
    if not hids:
        return []
    rows = HouseholdMember.query.filter(HouseholdMember.household_id.in_(hids),
                                        HouseholdMember.status == 'active',
                                        HouseholdMember.user_id.isnot(None),
                                        HouseholdMember.user_id != user_id).all()
    return sorted({r.user_id for r in rows})


def _visible(model, user_id, partner_ids=None):
    """Filter clause for rows this user may SEE: their own, plus partners' shared rows.

    Returned as a clause rather than a query so callers can compose it with their own
    filters (month ranges, categories) instead of each re-deriving the sharing rules.
    """
    partner_ids = _household_partner_ids(user_id) if partner_ids is None else partner_ids
    own = (model.user_id == user_id)
    if not partner_ids:
        return own
    return db.or_(own, db.and_(model.user_id.in_(partner_ids),
                               model.share_level.in_(('view', 'edit'))))


def _visible_user_ids(user_id):
    """User ids whose records may contribute to this user's household totals."""
    return [user_id] + _household_partner_ids(user_id)


def _can_edit(record, user_id):
    """Owner always; a partner only when the record is explicitly shared as editable."""
    if record is None:
        return False
    if record.user_id == user_id:
        return True
    return (getattr(record, 'share_level', 'none') == 'edit'
            and record.user_id in _household_partner_ids(user_id))


def _get_editable(model, rid, user_id):
    """Fetch a record this user may MODIFY: their own, or a partner's shared as 'edit'.

    Returns None both when the record does not exist and when it exists but is only shared
    for viewing — the caller 404s either way, so a partner cannot probe for the existence
    of records they may not touch.
    """
    rec = model.query.filter(model.id == rid, _visible(model, user_id)).first()
    return rec if _can_edit(rec, user_id) else None


def _get_viewable(model, rid, user_id):
    """Fetch a record this user may READ — their own, or a partner's shared at any level.
    Used where viewing is the whole point (opening a shared document) and requiring 'edit'
    would defeat view-level sharing."""
    return model.query.filter(model.id == rid, _visible(model, user_id)).first()


def _claim_household_invites(user):
    """Attach any pending invitations addressed to this user's email.

    Invitations are stored against an email because the invitee may not have an account
    yet; they are claimed here on sign-in, matched against the address Google returned.
    That means membership can never be obtained by guessing an id.
    """
    if not user or not user.email:
        return 0
    pending = HouseholdMember.query.filter(
        HouseholdMember.status == 'invited',
        HouseholdMember.user_id.is_(None),
        db.func.lower(HouseholdMember.invited_email) == user.email.lower()).all()
    claimed = 0
    for m in pending:
        if HouseholdMember.query.filter_by(household_id=m.household_id,
                                           user_id=user.id).first():
            continue          # already a member by another route
        m.user_id = user.id
        claimed += 1
    if claimed:
        db.session.commit()
    return claimed


@app.route('/api/household', methods=['GET', 'POST'])
@require_api_auth
def household_index():
    """GET: the household this user belongs to, plus any pending invitations addressed to
    them. POST: create a household (the creator becomes its owner)."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    user = User.query.get(uid)
    if request.method == 'GET':
        _claim_household_invites(user)
        out = []
        for hid in _household_ids(uid):
            h = db.session.get(Household, hid)
            if not h:
                continue
            members = HouseholdMember.query.filter_by(household_id=hid).all()
            users = {u.id: u for u in User.query.filter(
                User.id.in_([m.user_id for m in members if m.user_id])).all()} if members else {}
            out.append(h.to_dict(members=None) | {
                'members': [m.to_dict(users.get(m.user_id)) for m in members]})
        pending = [m.to_dict() for m in HouseholdMember.query.filter_by(
            user_id=uid, status='invited').all()]
        return jsonify({'households': out, 'pending_invitations': pending,
                        'share_levels': list(SHARE_LEVELS)})

    d = request.get_json() or {}
    if _household_ids(uid):
        return jsonify({'error': 'You already belong to a household'}), 400
    h = Household(name=(d.get('name') or 'Our household').strip()[:120], created_by=uid)
    db.session.add(h)
    db.session.flush()
    db.session.add(HouseholdMember(household_id=h.id, user_id=uid, role='owner',
                                   status='active', joined_at=datetime.utcnow()))
    db.session.commit()
    return jsonify(h.to_dict()), 201


@app.route('/api/household/<int:hid>/invite', methods=['POST'])
@require_api_auth
def household_invite(hid):
    """Invite someone by email. Only an owner may invite."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    me = HouseholdMember.query.filter_by(household_id=hid, user_id=uid, status='active').first()
    if not me or me.role != 'owner':
        return jsonify({'error': 'Only a household owner can invite'}), 403
    d = request.get_json() or {}
    email = (d.get('email') or '').strip().lower()
    if '@' not in email:
        return jsonify({'error': 'A valid email address is required'}), 400
    existing = HouseholdMember.query.filter(
        HouseholdMember.household_id == hid,
        db.func.lower(HouseholdMember.invited_email) == email).first()
    if existing:
        return jsonify({'error': 'Already invited'}), 400
    invitee = User.query.filter(db.func.lower(User.email) == email).first()
    m = HouseholdMember(household_id=hid, invited_email=email,
                        user_id=(invitee.id if invitee else None),
                        relationship=(d.get('relationship') or 'partner')[:30],
                        role='member', status='invited')
    db.session.add(m)
    db.session.commit()
    logger.info('Household %s invited %s', hid, email)
    return jsonify(m.to_dict(invitee)), 201


@app.route('/api/household/invitations/<int:mid>', methods=['POST', 'DELETE'])
@require_api_auth
def household_respond(mid):
    """Accept (POST) or decline (DELETE) an invitation addressed to you."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    user = User.query.get(uid)
    m = HouseholdMember.query.filter_by(id=mid).first()
    ok = m and m.status == 'invited' and (
        m.user_id == uid or (m.invited_email and user.email
                             and m.invited_email.lower() == user.email.lower()))
    if not ok:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        m.status = 'declined'
        db.session.commit()
        return jsonify({'success': True, 'status': 'declined'})
    if _household_ids(uid):
        return jsonify({'error': 'You already belong to a household'}), 400
    m.user_id = uid
    m.status = 'active'
    m.joined_at = datetime.utcnow()
    db.session.commit()
    return jsonify(m.to_dict(user))


@app.route('/api/household/members/<int:mid>', methods=['DELETE'])
@require_api_auth
def household_remove_member(mid):
    """Remove a member, or leave the household yourself.

    Records are never deleted with the membership — they belong to whoever created them.
    Everything they shared simply stops being visible to the others.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    m = HouseholdMember.query.filter_by(id=mid).first()
    if not m:
        return jsonify({'error': 'Not found'}), 404
    me = HouseholdMember.query.filter_by(household_id=m.household_id, user_id=uid,
                                         status='active').first()
    if not me or (me.role != 'owner' and m.user_id != uid):
        return jsonify({'error': 'Not permitted'}), 403
    db.session.delete(m)
    db.session.commit()
    return jsonify({'success': True})


# Model name -> class, for the generic share endpoint. Only these are shareable; anything
# absent here cannot be shared through the API at all.
SHAREABLE_MODELS = {
    'account': ('FinanceAccount', None),
    'debt': ('Debt', None),
    'income': ('IncomeSource', None),
    'bill': ('RecurringBill', None),
    'budget': ('BudgetCategory', None),
    'transaction': ('SpendTransaction', None),
    'document': ('TaxDocument', None),
    'credit_score': ('CreditScore', None),
}


def _shareable_class(kind):
    name = (SHAREABLE_MODELS.get(kind) or (None, None))[0]
    return {'FinanceAccount': FinanceAccount, 'Debt': Debt, 'IncomeSource': IncomeSource,
            'RecurringBill': RecurringBill, 'BudgetCategory': BudgetCategory,
            'SpendTransaction': SpendTransaction, 'TaxDocument': TaxDocument,
            'CreditScore': CreditScore}.get(name)


@app.route('/api/household/share/<kind>/<int:rid>', methods=['PUT'])
@require_api_auth
def household_share(kind, rid):
    """Set a record's share level. Only the record's OWNER may change it — a partner with
    'edit' can modify the record's contents but cannot widen who else sees it."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    model = _shareable_class(kind)
    if not model:
        return jsonify({'error': 'That kind of record cannot be shared',
                        'shareable': sorted(SHAREABLE_MODELS)}), 400
    rec = model.query.filter_by(id=rid, user_id=uid).first()
    if not rec:
        return jsonify({'error': 'Not found'}), 404
    level = ((request.get_json() or {}).get('share_level') or '').lower()
    if level not in SHARE_LEVELS:
        return jsonify({'error': 'share_level must be one of %s' % (SHARE_LEVELS,)}), 400
    if level != 'none' and not _household_ids(uid):
        return jsonify({'error': 'Create a household before sharing anything'}), 400
    rec.share_level = level
    db.session.commit()
    return jsonify({'id': rec.id, 'kind': kind, 'share_level': rec.share_level})


# ===================== ENTITIES: separate books (farm, rental, personal) =====================
# Sharing answers "who may SEE this record"; an entity answers "whose BOOKS does it belong
# to". They are orthogonal — a farm receipt can be visible to a spouse and still belong to
# the farm's Schedule F — which is why entity_id is its own column rather than a share
# level or a household flag.
#
# entity_id NULL means unassigned, deliberately: forcing every historical record into a
# default entity would silently claim personal spending as business expense, and an
# unassigned bucket that you can see and triage is much safer than a wrong default.

ENTITY_KINDS = ('personal', 'household', 'business', 'farm', 'rental', 'other')

# Which entity kinds file as a business, and on what. Used to label the report and to
# decide whether a deductible-expense total is meaningful at all.
ENTITY_TAX_FORMS = {'farm': 'Schedule F', 'business': 'Schedule C', 'rental': 'Schedule E'}

ENTITY_TAGGABLE = {
    'account': FinanceAccount, 'debt': Debt, 'income': IncomeSource,
    'bill': RecurringBill, 'budget': BudgetCategory,
    'transaction': SpendTransaction, 'document': TaxDocument,
}


def _visible_entities(user_id):
    """Entities this user may tag records with: their own, plus any belonging to their
    household — a jointly-run farm has to be taggable by both partners."""
    hids = _household_ids(user_id)
    clause = (Entity.user_id == user_id)
    if hids:
        clause = db.or_(clause, Entity.household_id.in_(hids))
    return Entity.query.filter(clause, Entity.active.is_(True))


MAX_TRIP_MILES = 2000


def _apply_trip_fields(t, d, uid):
    """Validate and set a trip. Raises ValueError with the reason, for a 400."""
    if 'trip_date' in d or t.trip_date is None:
        raw = (d.get('trip_date') or '').strip()
        try:
            t.trip_date = datetime.strptime(raw, '%Y-%m-%d').date()
        except ValueError:
            raise ValueError('trip_date must be a date, YYYY-MM-DD')
    if 'purpose' in d or not t.purpose:
        purpose = (d.get('purpose') or '').strip()
        if not purpose:
            raise ValueError('a business purpose is required -- the IRS will ask what the drive was for')
        t.purpose = purpose[:200]
    for f, n in (('origin', 160), ('destination', 160), ('vehicle', 80)):
        if f in d:
            setattr(t, f, ((d.get(f) or '').strip()[:n] or None))
    if 'notes' in d:
        t.notes = (d.get('notes') or '').strip() or None
    if 'round_trip' in d:
        t.round_trip = bool(d.get('round_trip'))

    def num(v):
        if v in (None, ''):
            return None
        try:
            return round(float(v), 1)
        except (TypeError, ValueError):
            raise ValueError('odometer and miles must be numbers')

    if 'start_odometer' in d or 'end_odometer' in d:
        t.start_odometer, t.end_odometer = num(d.get('start_odometer')), num(d.get('end_odometer'))
    if t.start_odometer is not None and t.end_odometer is not None:
        if t.end_odometer <= t.start_odometer:
            raise ValueError('the ending odometer must be higher than the starting one')
        t.miles = round(t.end_odometer - t.start_odometer, 1)     # the readings win over a typed figure
    elif 'miles' in d:
        t.miles = num(d.get('miles'))
    if t.miles is None or t.miles <= 0:
        raise ValueError('miles must be more than zero')
    if t.total_miles() > MAX_TRIP_MILES:
        raise ValueError('a single trip over %d miles is almost certainly a typo' % MAX_TRIP_MILES)
    if 'entity_id' in d:
        eid = d.get('entity_id')
        if eid in (None, ''):
            t.entity_id = None
        else:
            try:
                eid = int(eid)
            except (TypeError, ValueError):
                raise ValueError('entity_id must be a number')
            if not _visible_entities(uid).filter(Entity.id == eid).first():
                raise ValueError('those books were not found')
            t.entity_id = eid


@app.route('/api/finance/mileage', methods=['GET', 'POST'])
@require_api_auth
def finance_mileage():
    """The business mileage log and what it is worth at the IRS rate."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'POST':
        t = MileageLog(user_id=uid)
        try:
            _apply_trip_fields(t, request.get_json() or {}, uid)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400
        db.session.add(t)
        db.session.commit()
        out = t.to_dict()
        out['rate'] = mileage_rate(t.trip_date)
        out['deduction'] = round(t.total_miles() * out['rate'], 2)
        return jsonify(out), 201

    try:
        yr = int(request.args.get('year') or datetime.now().year)
    except ValueError:
        yr = datetime.now().year
    q = MileageLog.query.filter(_visible(MileageLog, uid),
                                MileageLog.trip_date >= date(yr, 1, 1),
                                MileageLog.trip_date <= date(yr, 12, 31))
    ent = request.args.get('entity')
    if ent:
        q = q.filter(MileageLog.entity_id == int(ent)) if ent != 'none' else q.filter(MileageLog.entity_id.is_(None))
    books = {e.id: e.name for e in _visible_entities(uid).all()}
    trips, by_book = [], {}
    for t in q.order_by(MileageLog.trip_date.desc(), MileageLog.id.desc()).all():
        r = t.to_dict()
        r['rate'] = mileage_rate(t.trip_date)
        r['deduction'] = round(t.total_miles() * r['rate'], 2)
        r['book'] = books.get(t.entity_id)
        trips.append(r)
        b = by_book.setdefault(t.entity_id, {'entity_id': t.entity_id, 'book': books.get(t.entity_id),
                                             'miles': 0.0, 'deduction': 0.0, 'trips': 0})
        b['miles'] = round(b['miles'] + r['total_miles'], 1)
        b['deduction'] = round(b['deduction'] + r['deduction'], 2)
        b['trips'] += 1
    vehicles = sorted({v for (v,) in db.session.query(MileageLog.vehicle).filter(
        MileageLog.user_id == uid, MileageLog.vehicle.isnot(None)).distinct().all()})
    return jsonify({
        'year': yr, 'trips': trips, 'count': len(trips),
        'totals': {'miles': round(sum(r['total_miles'] for r in trips), 1),
                   'deduction': round(sum(r['deduction'] for r in trips), 2)},
        'by_book': sorted(by_book.values(), key=lambda b: -b['miles']),
        'rates': [{'from': d0.isoformat(), 'rate': r} for d0, r in MILEAGE_RATES],
        'vehicles': vehicles,
    })


@app.route('/api/finance/mileage/<int:tid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_mileage(tid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    t = _get_editable(MileageLog, tid, uid)
    if not t:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(t)
        db.session.commit()
        return jsonify({'success': True})
    try:
        _apply_trip_fields(t, request.get_json() or {}, uid)
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    out = t.to_dict()
    out['rate'] = mileage_rate(t.trip_date)
    out['deduction'] = round(t.total_miles() * out['rate'], 2)
    return jsonify(out)


@app.route('/api/finance/entities', methods=['GET', 'POST'])
@require_api_auth
def finance_entities():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'GET':
        rows = _visible_entities(uid).order_by(Entity.name).all()
        return jsonify({
            'entities': [e.to_dict() for e in rows],
            'kinds': list(ENTITY_KINDS),
            'taggable': sorted(ENTITY_TAGGABLE),
            # What each kind of books may categorise spending as, so the form can offer the
            # right vocabulary instead of asking a farm to file seed under "groceries".
            'household_categories': sorted(HOUSEHOLD_CATEGORIES),
            'category_sets': {k: [{'value': slug, 'label': label}
                                  for slug, label in sorted(cats.items(),
                                                            key=lambda kv: kv[1])]
                              for k, cats in ENTITY_CATEGORY_SETS.items()},
        })
    d = request.get_json() or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required'}), 400
    kind = (d.get('kind') or 'personal').lower()
    kind = kind if kind in ENTITY_KINDS else 'personal'
    hids = _household_ids(uid)
    e = Entity(user_id=uid, name=name[:120], kind=kind,
               tax_form=(d.get('tax_form') or ENTITY_TAX_FORMS.get(kind)),
               household_id=(hids[0] if (hids and d.get('shared_with_household')) else None),
               notes=(d.get('notes') or None))
    db.session.add(e)
    db.session.commit()
    return jsonify(e.to_dict()), 201


@app.route('/api/finance/entities/<int:eid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_entity(eid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    e = Entity.query.filter_by(id=eid, user_id=uid).first()
    if not e:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        # Deactivate rather than delete: records still point here, and dropping the row
        # would either break those references or silently untag a year of bookkeeping.
        e.active = False
        db.session.commit()
        return jsonify({'success': True, 'deactivated': True})
    d = request.get_json() or {}
    if (d.get('name') or '').strip():
        e.name = d['name'].strip()[:120]
    if (d.get('kind') or '').lower() in ENTITY_KINDS:
        e.kind = d['kind'].lower()
    if 'tax_form' in d:
        e.tax_form = (d.get('tax_form') or None)
    if 'notes' in d:
        e.notes = (d.get('notes') or None)
    if 'shared_with_household' in d:
        hids = _household_ids(uid)
        e.household_id = hids[0] if (hids and d.get('shared_with_household')) else None
    db.session.commit()
    return jsonify(e.to_dict())


@app.route('/api/finance/entity/<kind>/<int:rid>', methods=['PUT'])
@require_api_auth
def finance_tag_entity(kind, rid):
    """Assign (or clear) the entity a record's books belong to."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    model = ENTITY_TAGGABLE.get(kind)
    if not model:
        return jsonify({'error': 'That kind of record cannot be tagged',
                        'taggable': sorted(ENTITY_TAGGABLE)}), 400
    rec = _get_editable(model, rid, uid)
    if not rec:
        return jsonify({'error': 'Not found'}), 404
    raw = (request.get_json() or {}).get('entity_id')
    if raw in (None, '', 0):
        rec.entity_id = None
    else:
        try:
            eid = int(raw)
        except (TypeError, ValueError):
            return jsonify({'error': 'entity_id must be a number or null'}), 400
        if not _visible_entities(uid).filter(Entity.id == eid).first():
            return jsonify({'error': 'Unknown entity'}), 404
        rec.entity_id = eid
    db.session.commit()
    return jsonify({'id': rec.id, 'kind': kind, 'entity_id': rec.entity_id})


def _year_elapsed(yr, today=None):
    """How much of a calendar year has run: (days elapsed, days in the year, fraction).

    A closed year is 1.0, a year that has not started is 0.0, and the year in progress is
    counted inclusive of today. The whole point of all three is that a year-to-date actual
    may only ever be set against the same slice of a projection.
    """
    today = today or date.today()
    start, end = date(yr, 1, 1), date(yr, 12, 31)
    total = (end - start).days + 1
    if today >= end:
        return total, total, 1.0
    if today < start:
        return 0, total, 0.0
    elapsed = (today - start).days + 1
    return elapsed, total, elapsed / float(total)


def _income_view(srcs, yr, today=None, nets=None):
    """Actual income and projected income for one set of books, each on its own footing.

    Books reported income one way and expenses the other: a full-year projection against
    ten months of real spending, which read as $25k ahead for no better reason than the
    calendar. So three figures, and never a comparison between two of them that measure
    different spans:

      actual            money that genuinely arrived inside the year
      projected         the full-year figure the rest of the app plans from
      expected_to_date  that projection cut down to the span the records actually cover

    Two things are deliberately kept OUT of the variance, because including them would
    manufacture a shortfall that does not exist:

    A source whose projection comes from its own receipts (an irregular one, annualizing
    its trailing 12 months) is `measured`, not projected. Comparing its actuals to its
    projection compares a number to itself and always reads as exactly on pace.

    A source is measured only over the span its records cover -- at BOTH ends. The two W2
    sources here project $153k off nine synced deposits each, so charging them from Jan 1
    reported the household $35,846 behind on income it was in fact paid; and charging them
    out to today, past the last payday, reported a further $4,048 against cheques landing
    at 98.3% and 100.4% of estimate. A source with no records at all is excluded from both
    sides and counted in `sources_unmeasured`, so the gap is reported as missing data
    instead of being quietly averaged into the verdict.

    `nets` is {source_id: {...}} from _net_paycheck_estimates, and without it this compares
    net money against a gross projection. A bank deposit is take-home; an IncomeEvent is
    gross. Measuring the first against a gross salary reported this household as 29.5%
    behind on income when the gap was the withholding wedge almost exactly -- the same
    error, in the same direction, that the cash-flow ledger was fixed for. So each source
    is held against the projection on the basis of the records that will meet it, blended
    when it has both kinds, and `expected_basis` says which was used.
    """
    elapsed, year_days, frac = _year_elapsed(yr, today)
    jan1, dec31 = date(yr, 1, 1), date(yr, 12, 31)
    end = min(today or date.today(), dec31)
    srcs = list(srcs)

    actual = round(sum(x.received_in_year(yr) for x in srcs), 2)
    projected = round(sum(x.gross_annual() for x in srcs), 2)
    measured = [x for x in srcs if x.projection_basis() == 'actuals']
    planned = [x for x in srcs if x.projection_basis() != 'actuals']

    exp_to_date, act_in_window, unmeasured, earliest = 0.0, 0.0, [], None
    net_planned, saw_gross, saw_net = 0.0, False, False
    through, stale_periods = None, 0.0
    for x in planned:
        first = x.first_received_on(jan1)
        gross_annual = x.gross_annual()
        net_annual = float(((nets or {}).get(x.id) or {}).get('net_annual', gross_annual))
        net_planned += net_annual
        if not first or frac <= 0:
            unmeasured.append(x.name)
            continue
        # BOTH ends of the window are bounded by the records, never by the calendar.
        #
        # The start backs up to cover the period the first payment earned, so a salary paid
        # exactly on target is not read as ahead merely because the window opened on payday
        # rather than on the 1st. Clamped at Jan 1: this measures one year.
        #
        # The end stops at the last record, because pay arrives on paydays and the stretch
        # since the last one has nothing due in it yet. Measuring to today instead charged
        # this household $4,048 against salaries landing at 98.3% and 100.4% of estimate --
        # one next payday a week out, one cheque not yet synced.
        cover = x.pay_period_days()
        wstart = max(jan1, first - timedelta(days=cover)) if cover else first
        wend = min(end, x.last_received_on(jan1, end) or end)
        if wend < wstart:
            wend = wstart
        earliest = wstart if earliest is None else min(earliest, wstart)
        through = wend if through is None else min(through, wend)
        if cover:
            stale_periods = max(stale_periods, (end - wend).days / float(cover))
        span = (wend - wstart).days + 1

        # Hold the projection on the same basis as the records that will meet it: gross for
        # hand-logged events, take-home for bank deposits, weighted by each when a source
        # has both. Without this the comparison is net money against gross pay.
        ev, dep = x.received_split_between(wstart, wend)
        got = round(ev + dep, 2)
        saw_gross = saw_gross or ev > 0
        saw_net = saw_net or dep > 0
        basis_annual = ((gross_annual * ev + net_annual * dep) / got) if got > 0 else net_annual
        exp_to_date += basis_annual * span / float(year_days)
        act_in_window += got

    exp_to_date = round(exp_to_date, 2)
    act_in_window = round(act_in_window, 2)
    variance = round(act_in_window - exp_to_date, 2)
    return {
        'actual': actual,
        'projected': projected,
        'measured': round(sum(x.gross_annual() for x in measured), 2),
        'planned_projected': round(sum(x.gross_annual() for x in planned), 2),
        # The same plan priced as take-home, which is what the pace line is actually built
        # on wherever the records are bank deposits.
        'planned_net_projected': round(net_planned, 2),
        # 'net' | 'gross' | 'mixed' — so the UI captions the comparison rather than leaving
        # a reader to assume a take-home figure is gross pay.
        'expected_basis': ('mixed' if saw_gross and saw_net
                           else ('gross' if saw_gross else 'net')),
        'expected_to_date': exp_to_date,
        'actual_to_date': act_in_window,
        'variance': variance,
        'variance_pct': round(variance / exp_to_date * 100.0, 1) if exp_to_date > 0 else None,
        # False means "do not draw a verdict from this" — nothing to compare, or no records
        # to compare it over. The UI shows the figures and withholds the ahead/behind line.
        'comparable': bool(exp_to_date > 0),
        'measured_from': earliest.isoformat() if earliest else None,
        # The window closes at the records, so how far behind today they end is reported
        # rather than charged. More than about a period and a half of silence means pay
        # stopped or the feed did -- a fact about the records, not an income variance, and
        # the one thing closing the window at the records could otherwise hide.
        'records_through': through.isoformat() if through else None,
        'stale_periods': round(stale_periods, 2),
        'records_stale': bool(stale_periods > 1.5),
        'partial_history': bool(earliest and earliest > jan1),
        'sources_unmeasured': unmeasured,
        'days_elapsed': elapsed,
        'days_in_year': year_days,
        'fraction_elapsed': round(frac, 4),
    }


# A span this short says more about when the feed was connected than about a spending rate.
# Six weeks is roughly where one rent payment and one full billing cycle are inside the
# window, below which "at this rate" is arithmetic rather than information.
ANNUALIZE_MIN_DAYS = 45

# A purchase has to clear both of these to be treated as a one-off. The share alone would
# catch ordinary rows on a small set of books, where any single bill is a tenth of the
# total; the floor alone would catch a routine bill on a large one.
ONE_OFF_MIN_AMOUNT = 5000.0
ONE_OFF_MIN_SHARE = 0.10


def _one_off_total(rows, total):
    """How much of this spending was single large purchases with nothing like them nearby.

    A $18,750 travel trailer inside a 190-day ledger was projected as $36,020 of trailers a
    year. A row counts as a one-off only when it is large in dollars, large against the
    books, and no other row from the same payee is even half its size -- so a mortgage or a
    quarterly tax bill, however large, still carries the rate.
    """
    def payee(t):
        return recurring_detector.merchant_key(
            getattr(t, 'merchant', None) or getattr(t, 'description', None) or '')

    found = 0.0
    for t in rows:
        amt = float(t.amount or 0)
        if amt < ONE_OFF_MIN_AMOUNT or amt < total * ONE_OFF_MIN_SHARE:
            continue
        key = payee(t)
        # An unnamed row cannot be shown to be unique, so it is left in the rate.
        if not key or any(o is not t and payee(o) == key and float(o.amount or 0) >= amt / 2.0
                          for o in rows):
            continue
        found += amt
    return round(found, 2)


def _expense_view(rows, yr, today=None):
    """What was actually spent, and where that lands by December at the same rate.

    The rate is taken over the span the records cover, not over the calendar. Dividing by
    the fraction of the YEAR elapsed assumes the ledger starts on 1 January; a bank feed
    that only reaches back four months does not. On real data the elapsed-year denominator
    (0.83) was applied to a ledger covering 0.38 of the year, understating the full-year
    rate by half -- the same error, at the same end of the same window, that made the
    income pace view report a salary paid in full as thousands short. Both sides of a
    comparison have to be measured over the span that actually has records in it.

    Returns None for `annualized` rather than a number when the span is too short to carry
    one, because a wrong rate is worse than an absent one -- but zero spending annualizes
    to zero, which is knowledge, not an absence of it. A large one-off (a vehicle, a roof)
    is counted once rather than annualized, see _one_off_total, and reported as `one_off`
    so the figure can be followed. Yearly bills below that size are still stretched by the
    rate, which is why the span travels with it.
    """
    today = today or date.today()
    jan1, dec31 = date(yr, 1, 1), date(yr, 12, 31)
    end = min(today, dec31)
    _, year_days, frac = _year_elapsed(yr, today)
    rows = list(rows)

    total = round(sum(float(t.amount or 0) for t in rows), 2)
    dates = [t.posted_at for t in rows if t.posted_at]
    first = min(dates) if dates else None
    # The window closes at the last record for the same reason the income one does: the
    # stretch since the final transaction has nothing in it yet, and charging the rate for
    # it would read as a spending slowdown that has not happened.
    last = min(max(dates), end) if dates else None
    span = ((last - first).days + 1) if (first and last and last >= first) else 0

    # Three different answers, because "nothing was spent", "the year has not started" and
    # "too few days to infer a rate" are three different statements and only the last one
    # is an absence of knowledge. Collapsing them blanked the projected net on a book that
    # genuinely has no expenses -- Coldwell Banker, $2,398.15 of commission against no
    # costs, lost its projection to a guard meant for short ledgers.
    one_off = 0.0
    if frac <= 0:
        annualized = None
    elif not total:
        annualized = 0.0
    elif span >= ANNUALIZE_MIN_DAYS:
        one_off = _one_off_total(rows, total)
        annualized = round((total - one_off) * year_days / float(span) + one_off, 2)
    else:
        annualized = None
    return {
        'total': total,
        'annualized': annualized,
        'one_off': one_off,
        'covered_from': first.isoformat() if first else None,
        'covered_through': last.isoformat() if last else None,
        'days_covered': span,
        'days_in_year': year_days,
        # True when the ledger does not reach back to 1 January, which is what makes
        # annualizing over the elapsed year wrong in the first place.
        'partial_history': bool(first and first > jan1),
        'thin': bool(total and span < ANNUALIZE_MIN_DAYS),
    }


def _entity_report(user_id, entity_id, year=None, nets=None):
    """A set of books for one entity over a calendar year.

    Expenses come from the spending ledger; the deductible total comes from receipts
    explicitly marked deductible, and is reported SEPARATELY from total expenses rather
    than replacing it — "what I spent" and "what I can deduct" are different questions and
    conflating them is how people over-claim.
    """
    yr = int(year or datetime.now().year)
    start, end = date(yr, 1, 1), date(yr, 12, 31)
    ent = _visible_entities(user_id).filter(Entity.id == entity_id).first() if entity_id else None
    if entity_id and not ent:
        return None

    def scoped(model):
        q = model.query.filter(_visible(model, user_id))
        return q.filter(model.entity_id == entity_id) if entity_id \
            else q.filter(model.entity_id.is_(None))

    txns = scoped(SpendTransaction).filter(SpendTransaction.posted_at >= start,
                                           SpendTransaction.posted_at <= end).all()
    # Money moved between the owner's own accounts is not spending -- see
    # NON_SPEND_CATEGORIES, and _pair_transfers, which recognizes a move by finding both
    # halves of it. Every other spend total in this app drops these rows first. This one
    # did not, and on real data 44% of a household book was internal movement: $56,657 of
    # $128,301, where a cheque from checking to savings counted as an expense on the way
    # out and as nothing on the way in. The books reported a $56k deficit nobody had spent.
    #
    # Totalled separately rather than silently dropped, the way the spending report does
    # it: a transfer is a real movement, and a reader reconciling these books against a
    # bank statement has to be able to see where the money went.
    spend_rows = [t for t in txns if (t.category or 'other') not in NON_SPEND_CATEGORIES]
    moved_rows = [t for t in txns if (t.category or 'other') in NON_SPEND_CATEGORIES
                  and not t.repeat_of_id]
    by_cat = {}
    for t in spend_rows:
        c = t.category or 'other'
        by_cat[c] = round(by_cat.get(c, 0) + float(t.amount or 0), 2)
    exp = _expense_view(spend_rows, yr)
    expenses = exp['total']
    moved = round(sum(float(t.amount or 0) for t in moved_rows), 2)

    docs = [d for d in scoped(TaxDocument).all() if (d.tax_year or yr) == yr]
    deductible = round(sum(float(d.amount or 0) for d in docs if d.deductible), 2)

    srcs = scoped(IncomeSource).filter(IncomeSource.active.is_(True)).all()
    # Take-home per source, so the pace comparison meets bank deposits with a take-home
    # projection. Deliberately NOT scoped to this entity's sources: the estimator divides
    # household income tax by each job's share of total taxable wages, so handing it one
    # book's subset would load the household's whole tax bill onto that book and understate
    # its take-home. Worth passing in from a caller reporting several books, which
    # otherwise runs a full tax estimate per book to rebuild the same map.
    if nets is None:
        nets = _net_paycheck_estimates(user_id) if srcs else {}
    inc = _income_view(srcs, yr, nets=nets)
    income = inc['projected']
    # What the projection leaves to spend. Salaries are priced as take-home, because the
    # spending beside it was paid out of take-home: the gross figure less spending read as
    # $35k better than the household could have done. A source measured from its own
    # receipts has no separate estimate and goes in as received.
    income_net = round(inc['planned_net_projected'] + inc['measured'], 2)

    # Expenses are already actuals, so the only figure missing for a like-for-like
    # full-year view is where they land by December at the same rate -- measured over the
    # span the ledger covers, which is not the same as the span of the year so far. See
    # _expense_view: it returns None rather than a rate it cannot support.
    expenses_annualized = exp['annualized']

    accounts = scoped(FinanceAccount).all()
    debts = scoped(Debt).all()
    miles, mileage = _mileage_for(user_id, entity_id, start, end)

    return {
        'entity': ent.to_dict() if ent else {'id': None, 'name': 'Unassigned',
                                             'kind': 'unassigned', 'tax_form': None},
        'year': yr,
        # `income` and `net` keep their old meaning (the projection, and it less actual
        # expenses) because the tax estimate and the saved reports are built on them.
        # Everything a reader should compare like with like is alongside, named for what it
        # measures rather than left to be inferred.
        'income': income,
        'income_projected': income,
        'income_projected_net': income_net,
        'income_actual': inc['actual'],
        'income_pace': inc,
        'expenses': expenses,
        'expenses_annualized': expenses_annualized,
        # What the ledger moved rather than spent, and over what span it was measured.
        # Both are reported because both change how the expense figure should be read, and
        # neither can be inferred from it.
        'transfers_out': moved,
        'transfer_count': len(moved_rows),
        'expense_span': exp,
        'net': round(income - expenses, 2),
        # Actual against actual: both sides the same span, which is the comparison the
        # books could not make before.
        'net_actual': round(inc['actual'] - expenses, 2),
        'net_projected': (round(income_net - expenses_annualized, 2)
                          if expenses_annualized is not None else None),
        'deductible_receipts': deductible,
        'mileage_miles': miles,
        'mileage_deduction': mileage,
        # Reported here as well as in _business_books because this is the table a person
        # actually reads a book's mileage off, and a warning nobody is shown is not a
        # warning. Same helper, so the two cannot drift apart.
        'vehicle_conflict': _vehicle_method_conflict(user_id, entity_id, start, end),
        'receipts_on_file': len(docs),
        'transactions': len(txns),
        # Labelled as well as slugged, so a farm's lines read as their Schedule F wording
        # rather than as "farm_custom_hire" on a report meant for an accountant.
        'by_category': sorted(({'category': c, 'label': category_label(c), 'amount': a}
                               for c, a in by_cat.items()), key=lambda r: -r['amount']),
        'assets': round(sum(float(a.balance or 0) for a in accounts), 2),
        'debts': round(sum(float(x.balance or 0) for x in debts), 2),
        'tax_form': (ent.tax_form if ent else None) or (
            ENTITY_TAX_FORMS.get(ent.kind) if ent else None),
    }


@app.route('/api/finance/entities/report', methods=['GET'])
@require_api_auth
def finance_entity_report():
    """Per-entity books for a year, including an Unassigned bucket.

    Unassigned is reported as its own line rather than hidden: records nobody has tagged
    are the ones most likely to be misfiled, and a farm total that silently excludes them
    reads as complete when it is not.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        yr = int(request.args.get('year') or datetime.now().year)
    except (TypeError, ValueError):
        yr = datetime.now().year
    eid = request.args.get('entity_id')
    if eid:
        rep = _entity_report(uid, int(eid), yr)
        if rep is None:
            return jsonify({'error': 'Unknown entity'}), 404
        return jsonify(rep)
    # Derived once for the whole response: every book needs the same take-home map, and
    # building it runs a full tax estimate.
    nets = _net_paycheck_estimates(uid)
    reports = [_entity_report(uid, e.id, yr, nets=nets)
               for e in _visible_entities(uid).order_by(Entity.name).all()]
    unassigned = _entity_report(uid, None, yr, nets=nets)
    # Reported here, next to the net it distorts, rather than on a page of its own: an
    # arrival nobody has classified is money missing from the income side of these very
    # books, and a reader looking at a deficit is the reader who needs to know.
    return jsonify({'year': yr, 'entities': reports, 'unassigned': unassigned,
                    'unpaired_arrivals': _unpaired_arrivals(
                        uid, date(yr, 1, 1), date(yr, 12, 31)),
                    'business_entities': [r for r in reports if r['tax_form']]})


# ===================== PLAID: connected bank / brokerage accounts =====================
# Every route here is gated on 'plaid_link'. A newly registered account holds no
# permissions, so open registration can never reach anyone's banking data.

def _plaid():
    from plaid_client import PlaidClient
    return PlaidClient(Config.PLAID_CLIENT_ID, Config.PLAID_SECRET, Config.PLAID_ENV)


def _record_item_error(item, e):
    """Put a Plaid failure onto the item, CODE included.

    This was five copies of the same two lines in this file plus a sixth in the sync job,
    every one of them keeping str(e) and discarding e.code. The cost was not the
    duplication: with only the prose stored, nothing downstream could tell a connection
    that update mode would repair from one that was gone for good, so the UI tested
    status == 'login_required' and offered no route out of any other failure. See
    PlaidItem.recovery.
    """
    item.status = 'login_required' if e.code == 'ITEM_LOGIN_REQUIRED' else 'error'
    item.last_error = str(e)[:255]
    item.last_error_code = (getattr(e, 'code', None) or None)
    return item.status


def _plaid_item_or_404(uid, iid):
    return PlaidItem.query.filter_by(id=iid, user_id=uid).first()


@app.route('/api/plaid/status', methods=['GET'])
@require_api_auth
@require_perm('plaid_link')
def plaid_status():
    """Whether Plaid is usable, without exposing which credentials are set."""
    import plaid_client as pc
    c = _plaid()
    return jsonify({
        'configured': c.available(),
        'environment': c.env,
        'encryption_ready': pc.encryption_ready(),
        'products': Config.PLAID_PRODUCTS,
    })


@app.route('/api/plaid/link-token', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_link_token():
    """Mint a short-lived link_token for Plaid Link in the browser.

    Refuses up front when the encryption key is missing: better to fail before the user
    hands their bank credentials to Link than to succeed and discover afterwards that the
    resulting access token cannot be stored safely.
    """
    import plaid_client as pc
    uid = _get_current_user_id()
    if not pc.encryption_ready():
        return jsonify({'error': 'PLAID_ENCRYPTION_KEY is not configured; refusing to start '
                                 'a connection whose access token could not be encrypted.'}), 503
    d = request.get_json(silent=True) or {}
    access_token = None
    if d.get('item_id'):
        # Update mode — re-authenticate an item Plaid has flagged as login_required.
        item = _plaid_item_or_404(uid, d['item_id'])
        if not item:
            return jsonify({'error': 'Not found'}), 404
        access_token = pc.decrypt_token(item.access_token_enc)
    try:
        out = _plaid().link_token_create(
            uid, Config.PLAID_PRODUCTS, access_token=access_token,
            consented=Config.PLAID_CONSENTED_PRODUCTS)
    except pc.PlaidError as e:
        return jsonify({'error': str(e), 'code': e.code}), 502
    return jsonify({'link_token': out.get('link_token'), 'expiration': out.get('expiration')})


@app.route('/api/plaid/exchange', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_exchange():
    """Trade the browser's public_token for a long-lived access_token and store it encrypted."""
    import plaid_client as pc
    uid = _get_current_user_id()
    d = request.get_json(silent=True) or {}
    public_token = (d.get('public_token') or '').strip()
    if not public_token:
        return jsonify({'error': 'public_token is required'}), 400
    client = _plaid()
    try:
        ex = client.exchange_public_token(public_token)
        access_token = ex['access_token']
        item_id = ex['item_id']
        inst_id, inst_name, inst_products = None, None, None
        try:
            inst_id = ((client.item_get(access_token) or {}).get('item') or {}).get('institution_id')
            if inst_id:
                inst = (client.institution_get(inst_id) or {}).get('institution') or {}
                inst_name = inst.get('name')
                # Capabilities cached at connect time, so the first sync already knows
                # not to ask Kraken for liabilities. See PlaidItem.institution_products.
                if isinstance(inst.get('products'), list):
                    inst_products = inst['products']
        except pc.PlaidError:
            pass          # naming the institution is cosmetic; never fail the connect over it
    except pc.PlaidError as e:
        return jsonify({'error': str(e), 'code': e.code}), 502
    except KeyError:
        return jsonify({'error': 'Unexpected response from Plaid'}), 502

    item = PlaidItem.query.filter_by(user_id=uid, item_id=item_id).first()
    # A second connection to an institution already connected is almost always an
    # accident, and an expensive one: Plaid's transaction ids are per Item, so the new
    # connection re-imports history that external_id dedupe cannot recognise, and both
    # sets of accounts then feed the same records, which _apply_plaid_balance SUMS.
    # That is how one relink duplicated 48 rows and overstated assets by $31,785.34.
    #
    # Refused rather than silently absorbed, because the right answer for a WORKING
    # connection is update mode, which keeps everything. A genuine second login at the
    # same bank does exist, so the refusal can be overridden explicitly.
    superseded = None
    if not item and inst_id:
        prior = PlaidItem.query.filter_by(user_id=uid, institution_id=inst_id).first()
        if prior is not None:
            if prior.recovery() == 'relink':
                # The old one is gone from Plaid and cannot be repaired. This IS the
                # replacement, so let it through and carry its records across.
                superseded = prior
            elif not d.get('allow_duplicate'):
                return jsonify({
                    'error': ('%s is already connected. To grant access to new products, '
                              're-authorize that connection instead of adding a second '
                              'one — a second connection duplicates your history and '
                              'double-counts balances.'
                              % (prior.institution_name or 'That institution')),
                    'code': 'ALREADY_CONNECTED', 'item_id': prior.id,
                    'institution_name': prior.institution_name,
                    'recovery': prior.recovery(),
                    'hint': 'POST /api/plaid/link-token with {"item_id": %d} for update '
                            'mode, or resend with allow_duplicate=true if this really is '
                            'a separate login.' % prior.id,
                }), 409
    if not item:
        item = PlaidItem(user_id=uid, item_id=item_id)
        db.session.add(item)
    item.access_token_enc = pc.encrypt_token(access_token)
    item.institution_id = inst_id
    item.institution_name = inst_name
    if inst_products is not None:
        item.institution_products = inst_products
        item.institution_products_at = datetime.utcnow()
    item.status = 'active'
    item.last_error = item.last_error_code = None
    db.session.commit()
    logger.info("Plaid item connected for user %s (%s)", uid, inst_name or item_id)
    body = item.to_dict()
    if superseded is not None and superseded.id != item.id:
        body['adopted'] = _adopt_plaid_item(item, superseded, client=client,
                                            token=access_token)
    return jsonify(body), 201


@app.route('/api/plaid/items', methods=['GET'])
@require_api_auth
@require_perm('plaid_link')
def plaid_items():
    uid = _get_current_user_id()
    rows = PlaidItem.query.filter_by(user_id=uid).order_by(PlaidItem.created_at).all()
    return jsonify({'items': [i.to_dict() for i in rows]})


# Enough months for a monthly average to mean something without reaching back to a job the
# person no longer has.
INCOME_RECON_MONTHS = 3


def _income_reconciliation(user_id, months=INCOME_RECON_MONTHS, today=None):
    """Measured deposits against the estimated income, which is the point of keeping them.

    The comparison is NET, not gross. IncomeSource records a salary before tax; what lands
    in a checking account is after withholding, and comparing the two directly would report
    a 25% shortfall for someone whose pay is entirely normal. IncomeSource.net_monthly()
    already models the deductions, so that is the side used.

    Card payments are excluded outright. A payment to a credit card is money moving between
    the user's own accounts, and counting it as income would inflate the figure by roughly
    the amount they spend.
    """
    today = today or date.today()
    since = today - timedelta(days=months * 31)
    rows = PlaidDeposit.query.filter(PlaidDeposit.user_id == user_id,
                                     PlaidDeposit.posted_at >= since).all()

    by_kind = {}
    for d in rows:
        by_kind.setdefault(d.kind or 'unknown', []).append(d)
    # A bank deposit settling a hand entry is the same money as that entry, which is
    # already in `rows` as income of its own.
    counted = [d for d in rows if d.kind == 'income' and not d.settles_deposit_id]
    observed_monthly = round(sum(float(d.amount or 0) for d in counted) / float(months), 2) \
        if counted else 0.0

    sources = IncomeSource.query.filter(_visible(IncomeSource, user_id),
                                        IncomeSource.active.is_(True)).all()
    # Irregular sources are excluded from the expectation: they have no schedule, so their
    # absence over three months is not evidence of anything.
    regular = [r for r in sources if not r.irregular]
    gross_monthly = round(sum(r.gross_monthly() for r in regular), 2)

    # IncomeSource.net_monthly() is NOT take-home. It deducts a set-aside for 1099 income and
    # returns GROSS for anything withheld at source, which is most people — comparing bank
    # deposits against it would report a 30% shortfall for a perfectly ordinary W2 paycheck.
    # The tax estimate already models withholding and retirement deferrals, so take-home is
    # derived from that instead.
    expected_monthly = gross_monthly
    basis = 'gross'
    try:
        est = _income_tax_estimate(user_id) or {}
        # take_home already nets off income tax, state tax, FICA, Section 125 deductions,
        # retirement and post-tax items. This used to approximate it as gross less tax and
        # deferrals, which ignored FICA entirely — several thousand a year — and had to
        # apologise in the observation text for not knowing about health insurance.
        if est.get('take_home_monthly'):
            expected_monthly = est['take_home_monthly']
            basis = 'take-home after tax, FICA, benefits and retirement'
    except Exception as e:
        logger.warning('income reconciliation: tax estimate unavailable: %s', e)

    variance = round(observed_monthly - expected_monthly, 2) if expected_monthly else None
    variance_pct = (round(variance / expected_monthly * 100, 1)
                    if expected_monthly and variance is not None else None)
    return {
        'months': months,
        'since': since.isoformat(),
        'observed_monthly_net': observed_monthly,
        'expected_monthly_net': expected_monthly,
        'expected_basis': basis,
        'gross_monthly': gross_monthly,
        'variance': variance,
        'variance_pct': variance_pct,
        'counted_deposits': len(counted),
        'has_data': bool(rows),
        'has_estimate': bool(regular),
        'by_kind': {k: {'count': len(v),
                        'total': round(sum(float(x.amount or 0) for x in v), 2)}
                    for k, v in sorted(by_kind.items())},
        'unattributed': [d.to_dict() for d in rows
                         if d.kind == 'income' and not d.income_source_id][:20],
        'irregular_excluded': len(sources) - len(regular),
    }


@app.route('/api/finance/income/reconciliation', methods=['GET'])
@require_api_auth
def finance_income_reconciliation():
    """What actually landed, against what the income module predicted."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        months = min(max(int(request.args.get('months', INCOME_RECON_MONTHS)), 1), 24)
    except (TypeError, ValueError):
        months = INCOME_RECON_MONTHS
    return jsonify(_income_reconciliation(uid, months=months))


_DEPOSIT_KIND_LABELS = {'income': 'Income', 'transfer_in': 'Transfer in',
                        'card_payment': 'Card payment', 'refund': 'Refund',
                        'own_account': 'From own account',
                        'unknown': 'Unclassified'}


def _ledger_rows(uid, start, end):
    """Every movement of money in [start, end], in one list, signed the way a bank shows it:
    money in positive, money out negative.

    Spending and deposits live in separate tables on purpose -- a deposit must never be
    summed into spending -- and until now nothing put them side by side, so paychecks were
    invisible and a statement could not be reconciled against anything. This is that view.
    It sums nothing across the two; each row says which direction it moves.
    """
    plaid_names = {a.account_id: a.display_name()
                   for a in PlaidAccount.query.filter_by(user_id=uid).all()}
    fin = {a.id: a.name for a in FinanceAccount.query.filter(_visible(FinanceAccount, uid)).all()}
    debts = {d.id: d.name for d in Debt.query.filter(_visible(Debt, uid)).all()}
    books = {e.id: e.name for e in _visible_entities(uid).all()}
    sources = {x.id: x for x in IncomeSource.query.filter(_visible(IncomeSource, uid)).all()}
    # Anything the user has not filed lands in their default book rather than in a pile
    # called "unassigned". Reported as `book_default` so the UI can show it as an
    # assumption rather than a decision.
    fallback = _default_book_id(uid)

    rows = []
    for t in SpendTransaction.query.filter(
            _visible(SpendTransaction, uid),
            SpendTransaction.posted_at >= start, SpendTransaction.posted_at <= end).all():
        amt = float(t.amount or 0)
        cat = t.category or 'other'
        if t.plaid_account_id:
            key, name = t.plaid_account_id, plaid_names.get(t.plaid_account_id, 'Connected account')
        elif t.debt_id:
            key, name = 'debt:%d' % t.debt_id, debts.get(t.debt_id, 'Card')
        elif t.account_id:
            key, name = 'account:%d' % t.account_id, fin.get(t.account_id, 'Account')
        else:
            key, name = 'none', 'No account'
        rows.append({
            'kind': 'spend', 'id': t.id,
            'posted_at': t.posted_at.isoformat(),
            'description': t.description, 'merchant': t.merchant,
            'amount': round(-amt, 2),
            'direction': 'transfer' if cat in NON_SPEND_CATEGORIES else ('in' if amt < 0 else 'out'),
            'category': cat, 'category_label': category_label(cat),
            'account_key': key, 'account_name': name,
            'book_id': t.entity_id or fallback,
            'book': books.get(t.entity_id or fallback),
            'book_default': t.entity_id is None and fallback is not None,
            'source': t.source, 'pending': bool(t.pending),
            'spread_months': t.spread_months if (t.spread_months or 1) > 1 else None,
            'txn': t.to_dict(),
        })
    for d in PlaidDeposit.query.filter(
            PlaidDeposit.user_id == uid,
            PlaidDeposit.posted_at >= start, PlaidDeposit.posted_at <= end).all():
        src = sources.get(d.income_source_id)
        rows.append({
            'kind': 'deposit', 'id': d.id,
            'posted_at': d.posted_at.isoformat(),
            'description': d.description, 'merchant': d.merchant,
            'amount': round(float(d.amount or 0), 2),
            'direction': ('transfer' if d.kind in ('transfer_in', 'card_payment', 'own_account')
                          else 'in'),
            'category': d.kind, 'category_label': src.name if src else _DEPOSIT_KIND_LABELS.get(d.kind, d.kind),
            'income_source_id': d.income_source_id,
            # A tied deposit is the cheque for income already logged by hand. It is real
            # money arriving, so it still shows as `in` on the bank side -- the flag is
            # what lets the UI label it as settling that payment instead of looking like a
            # second copy of it.
            'income_event_id': d.income_event_id,
            'settles_deposit_id': d.settles_deposit_id,
            'settles_logged_income': (d.income_event_id is not None
                                      or d.settles_deposit_id is not None),
            'account_key': d.plaid_account_id or 'none',
            'account_name': plaid_names.get(d.plaid_account_id, 'Connected account'),
            # A deposit's own book wins, then the book of the income source behind it,
            # then the default. Before any of this existed income took its book solely
            # from the source, so an unattributed deposit had no book at all.
            'book_id': _deposit_book(d, src, fallback),
            'book': books.get(_deposit_book(d, src, fallback)),
            'book_default': (d.entity_id is None and not (src and src.entity_id)
                             and fallback is not None),
            'entity_id': d.entity_id,
            'source': d.source or 'plaid', 'pending': False, 'spread_months': None,
            'deposit': d.to_dict(),
        })
    rows.sort(key=lambda r: (r['posted_at'], r['kind'], r['id']), reverse=True)
    return rows


@app.route('/api/finance/transactions/bulk', methods=['POST'])
@require_api_auth
def finance_bulk_file():
    """Set the book and/or the category on many rows at once.

    Filing was one row at a time through a modal, which is fine for a correction and
    useless for a backlog: every transaction since the last tidy-up arrives unfiled, so
    the pile grows by a month every month and nobody is going to open sixty modals.

    Book and category are independent -- send either, or both. Sending neither is a
    mistake rather than a no-op, because a request that quietly does nothing looks
    exactly like one that worked.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    spend_ids = [int(i) for i in (d.get('spend_ids') or []) if str(i).isdigit()]
    deposit_ids = [int(i) for i in (d.get('deposit_ids') or []) if str(i).isdigit()]
    if not spend_ids and not deposit_ids:
        return jsonify({'error': 'No rows selected'}), 400

    set_book = 'entity_id' in d
    set_cat = 'category' in d
    if not set_book and not set_cat:
        return jsonify({'error': 'Nothing to change -- send a book, a category, or both'}), 400

    bid = None
    if set_book:
        raw = d.get('entity_id')
        if raw not in (None, '', 0, '0'):
            try:
                bid = int(raw)
            except (TypeError, ValueError):
                return jsonify({'error': 'entity_id must be a number'}), 400
            if not Entity.query.filter(Entity.id == bid, _visible(Entity, uid)).first():
                return jsonify({'error': 'book not found'}), 404

    cat = None
    if set_cat:
        cat = (d.get('category') or '').strip().lower()
        if cat and cat not in BUDGET_CATEGORIES:
            return jsonify({'error': 'unknown category: %s' % cat}), 400

    changed = 0
    if spend_ids:
        for t in SpendTransaction.query.filter(_visible(SpendTransaction, uid),
                                               SpendTransaction.id.in_(spend_ids)).all():
            if set_book:
                t.entity_id = bid
            if set_cat and cat:
                t.category = cat
                t.category_locked = True
                if cat not in NON_SPEND_CATEGORIES and t.full_amount is None:
                    t.repeat_of_id = None
            changed += 1
    if deposit_ids:
        for dep in PlaidDeposit.query.filter(PlaidDeposit.user_id == uid,
                                             PlaidDeposit.id.in_(deposit_ids)).all():
            # A deposit's "category" is its kind, which the bank decides. Only the book
            # is the user's to set here.
            if set_book:
                dep.entity_id = bid
                changed += 1
    db.session.commit()
    return jsonify({'changed': changed})


@app.route('/api/finance/ledger', methods=['GET'])
@require_api_auth
def finance_ledger():
    """All money in and out for a month, filterable by direction, account, book and text."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    start, end = _month_bounds(request.args.get('month'))
    rows = _ledger_rows(uid, start, end)

    accounts = {}
    for r in rows:
        accounts[r['account_key']] = r['account_name']
    for a in PlaidAccount.query.filter_by(user_id=uid).all():
        accounts.setdefault(a.account_id, a.display_name())

    direction = (request.args.get('direction') or 'all').lower()
    if direction in ('in', 'out', 'transfer'):
        rows = [r for r in rows if r['direction'] == direction]
    acct = request.args.get('account')
    if acct:
        rows = [r for r in rows if r['account_key'] == acct]
    book = request.args.get('book')
    if book == 'none':
        # Rows nobody has filed. Once a default book existed, book_id stopped ever being
        # empty, so this filter silently matched nothing and $6,310 of genuinely unfiled
        # spending became impossible to find -- the default made the problem invisible
        # rather than solving it. book_default is the honest test: filed by assumption.
        rows = [r for r in rows if r.get('book_default') or not r['book_id']]
    elif book:
        rows = [r for r in rows if str(r['book_id'] or '') == book]
    term = (request.args.get('q') or '').strip().lower()
    if term:
        rows = [r for r in rows if term in ('%s %s %s' % (r['description'] or '', r['merchant'] or '',
                                                          r['category_label'] or '')).lower()]

    def total(pred, sign=1):
        return round(sum(sign * r['amount'] for r in rows if pred(r)), 2)

    money_in = total(lambda r: r['direction'] == 'in')
    money_out = total(lambda r: r['direction'] == 'out', -1)
    per_acct = {}
    for r in rows:
        a = per_acct.setdefault(r['account_key'], {'account': r['account_name'], 'in': 0.0, 'out': 0.0})
        if r['direction'] == 'in':
            a['in'] = round(a['in'] + r['amount'], 2)
        elif r['direction'] == 'out':
            a['out'] = round(a['out'] - r['amount'], 2)
    return jsonify({
        'month': start.strftime('%Y-%m'),
        'rows': rows,
        'count': len(rows),
        'totals': {
            'money_in': money_in,
            'money_out': money_out,
            'net': round(money_in - money_out, 2),
            'transfers_in': total(lambda r: r['direction'] == 'transfer' and r['amount'] > 0),
            'transfers_out': total(lambda r: r['direction'] == 'transfer' and r['amount'] < 0, -1),
        },
        'by_account': sorted(({**v, 'net': round(v['in'] - v['out'], 2)} for v in per_acct.values()),
                             key=lambda v: v['account']),
        'accounts': sorted(({'key': k, 'name': v} for k, v in accounts.items()), key=lambda x: x['name']),
        'books': [{'id': e.id, 'name': e.name} for e in _visible_entities(uid).all()],
    })


def _default_book_id(user_id):
    """The book to file anything the user has not filed themselves, or None."""
    u = User.query.get(user_id)
    pref = (getattr(u, 'preferences', None) or {}) if u else {}
    try:
        bid = int(pref.get('default_entity_id') or 0)
    except (TypeError, ValueError):
        return None
    if not bid:
        return None
    return bid if Entity.query.filter(Entity.id == bid, _visible(Entity, user_id)).first() else None


def _set_default_book_id(user_id, bid):
    u = User.query.get(user_id)
    if not u:
        raise ValueError('user not found')
    if bid in (None, '', 0, '0'):
        bid = None
    else:
        bid = int(bid)
        if not Entity.query.filter(Entity.id == bid, _visible(Entity, user_id)).first():
            raise ValueError('book not found')
    # A JSON column is only marked dirty if the object identity changes, so rebuild it.
    pref = dict(getattr(u, 'preferences', None) or {})
    if bid is None:
        pref.pop('default_entity_id', None)
    else:
        pref['default_entity_id'] = bid
    u.preferences = pref
    return bid


def _income_payer_key(dep):
    """What identifies the payer on a deposit."""
    return recurring_detector.merchant_key(dep.merchant or dep.description or '')


def _attribute_deposits(user_id):
    """Link deposits to the income source that produced them. Returns how many were set.

    Matching on NAME alone does not work here and it is worth saying why: a payroll line
    reads "GENESEE CHRISTIA PAYROLL PPD" while the source the household calls it is
    "Happy elephant - salary", and the hosting income arrives as "NEXCESS" against a
    source named "Liquid web - hourly". There is no string distance that bridges those,
    and guessing would attach income to the wrong book, which is worse than leaving it
    unfiled.

    So it LEARNS. Attribute one deposit from a payer by hand and every other deposit from
    that payer -- past and future -- follows. Name matching is kept as a second pass for
    the easy cases where the payer really is named after the source.
    """
    learned = {}
    for d in PlaidDeposit.query.filter(PlaidDeposit.user_id == user_id,
                                       PlaidDeposit.income_source_id.isnot(None)).all():
        k = _income_payer_key(d)
        if k:
            learned.setdefault(k, d.income_source_id)

    by_name = {}
    for src in IncomeSource.query.filter(_visible(IncomeSource, user_id)).all():
        k = recurring_detector.merchant_key(src.name)
        if k:
            by_name.setdefault(k, src.id)

    n = 0
    for d in PlaidDeposit.query.filter(PlaidDeposit.user_id == user_id,
                                       PlaidDeposit.income_source_id.is_(None),
                                       PlaidDeposit.kind == 'income').all():
        k = _income_payer_key(d)
        if not k:
            continue
        sid = learned.get(k)
        if not sid:
            # Same first-token rule the bill matcher uses, and only when it is unambiguous.
            first = k.split()[0]
            hits = {v for bk, v in by_name.items() if bk == k or bk.split()[0] == first}
            sid = hits.pop() if len(hits) == 1 else None
        if sid:
            d.income_source_id = sid
            n += 1
    return n


@app.route('/api/finance/default-book', methods=['GET', 'PUT'])
@require_api_auth
def finance_default_book():
    """The book that anything unfiled belongs to."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'PUT':
        try:
            _set_default_book_id(uid, (request.get_json() or {}).get('entity_id'))
        except ValueError as e:
            db.session.rollback()
            return jsonify({'error': str(e)}), 400
        db.session.commit()
    return jsonify({'entity_id': _default_book_id(uid)})


@app.route('/api/finance/deposits/attribute-all', methods=['POST'])
@require_api_auth
def finance_attribute_all_deposits():
    """Apply what the user has already taught us to every unattributed deposit."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    n = _attribute_deposits(uid)
    db.session.commit()
    return jsonify({'linked': n})


def _deposit_book(dep, src, fallback):
    return dep.entity_id or (src.entity_id if src else None) or fallback


def _named_as_income(x, sid):
    """Naming the job a deposit came from says it is income, so file it as income.

    Left as the bank's transfer_in it dropped off the unnamed list and was still counted
    nowhere. Something filed as a refund changes too, but only when the source is new:
    saving a form that merely repeats it decides nothing.
    """
    if (x.kind in UNCOUNTED_DEPOSIT_KINDS
            or (x.kind in ('refund', 'own_account') and sid != x.income_source_id)):
        x.kind, x.kind_locked = 'income', True


def _apply_deposit_fields(x, d, uid):
    """Validate and apply the editable parts of a deposit. Raises ValueError."""
    if 'posted_at' in d:
        parsed = _parse_csv_date((d.get('posted_at') or '').strip())
        if not parsed:
            raise ValueError('posted_at must be a date')
        x.posted_at = parsed
    if 'description' in d:
        x.description = (d.get('description') or '').strip()[:200] or None
    if 'merchant' in d:
        x.merchant = (d.get('merchant') or '').strip()[:160] or None
    if 'amount' in d:
        try:
            amt = round(float(d.get('amount') or 0), 2)
        except (TypeError, ValueError):
            raise ValueError('amount must be a number')
        if amt <= 0:
            raise ValueError('amount must be greater than zero')
        x.amount = amt
    if 'kind' in d:
        k = (d.get('kind') or 'income').lower()
        if k not in PlaidDeposit.KINDS:
            raise ValueError('kind must be one of: %s' % ', '.join(PlaidDeposit.KINDS))
        x.kind = k
        x.kind_locked = True
    if 'income_source_id' in d:
        sid = d.get('income_source_id')
        if sid in (None, '', 0, '0'):
            x.income_source_id = None
        else:
            try:
                sid = int(sid)
            except (TypeError, ValueError):
                raise ValueError('income_source_id must be a number')
            if not IncomeSource.query.filter(IncomeSource.id == sid,
                                             _visible(IncomeSource, uid)).first():
                raise ValueError('income source not found')
            if 'kind' not in d:
                _named_as_income(x, sid)
            x.income_source_id = sid
    if 'income_event_id' in d:
        eid = d.get('income_event_id')
        if eid in (None, '', 0, '0'):
            x.income_event_id = None
        else:
            try:
                eid = int(eid)
            except (TypeError, ValueError):
                raise ValueError('income_event_id must be a number')
            # IncomeEvent carries no share_level -- it is reached through its source -- so
            # ownership is checked directly rather than through _visible.
            ev = IncomeEvent.query.filter(IncomeEvent.id == eid,
                                          IncomeEvent.user_id == uid).first()
            if not ev:
                raise ValueError('income event not found')
            # Tying means "this deposit is that logged payment arriving", so the two must
            # belong to the same source. A deposit with no source yet adopts the event's
            # instead of being refused: attributing it is the point of the tie.
            if x.income_source_id is None:
                x.income_source_id = ev.income_source_id
            elif x.income_source_id != ev.income_source_id:
                raise ValueError('that income event belongs to a different income source')
            x.income_event_id = eid
    if 'settles_deposit_id' in d:
        tid = d.get('settles_deposit_id')
        if tid in (None, '', 0, '0'):
            x.settles_deposit_id = None
        else:
            try:
                tid = int(tid)
            except (TypeError, ValueError):
                raise ValueError('settles_deposit_id must be a number')
            # The same rules as an event tie, plus the ones a self-referencing link needs:
            # only the BANK side settles, only a HAND entry is settled, and one hand entry is
            # one piece of money, so it can be claimed once.
            t = PlaidDeposit.query.filter_by(id=tid, user_id=uid).first()
            if not t or not t.is_manual():
                raise ValueError('that is not income you entered by hand')
            if x.is_manual():
                raise ValueError('only a deposit from the bank can settle a hand entry')
            if PlaidDeposit.query.filter(PlaidDeposit.user_id == uid,
                                         PlaidDeposit.settles_deposit_id == t.id,
                                         PlaidDeposit.id != (x.id or 0)).first():
                raise ValueError('that entry is already settled by another deposit')
            if x.income_source_id is None:
                x.income_source_id = t.income_source_id
            elif t.income_source_id and x.income_source_id != t.income_source_id:
                raise ValueError('that entry belongs to a different income source')
            x.settles_deposit_id = t.id
            # Tying says what this deposit IS: that income, arriving. Left as the
            # classifier's transfer_in it would show as a transfer, and -- the hand entry
            # being the counted side -- nothing is lost by calling it what it is.
            x.kind = 'income'
            x.kind_locked = True
    if x.settles_deposit_id and x.income_event_id:
        raise ValueError('a deposit settles a logged payment or a hand entry, not both')
    if 'entity_id' in d:
        bid = d.get('entity_id')
        if bid in (None, '', 0, '0'):
            x.entity_id = None
        else:
            try:
                bid = int(bid)
            except (TypeError, ValueError):
                raise ValueError('entity_id must be a number')
            if not Entity.query.filter(Entity.id == bid, _visible(Entity, uid)).first():
                raise ValueError('book not found')
            x.entity_id = bid


@app.route('/api/finance/deposits', methods=['POST'])
@require_api_auth
def finance_create_deposit():
    """Record income by hand -- a farm sale, a commission, a cheque.

    Everything in this table used to arrive from Plaid, so income that never touches a
    connected account (cash for eggs, a settlement cheque) could not be recorded at all,
    and the farm and realty books had no income side.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    x = PlaidDeposit(
        user_id=uid, source='manual', kind='income',
        external_id='%s%s' % (PlaidDeposit.MANUAL_DEPOSIT_PREFIX, uuid.uuid4().hex),
        posted_at=date.today(), amount=0)
    try:
        _apply_deposit_fields(x, d, uid)
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    if not float(x.amount or 0):
        return jsonify({'error': 'amount is required'}), 400
    db.session.add(x)
    db.session.commit()
    return jsonify(x.to_dict()), 201


@app.route('/api/finance/deposits/<int:did>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_deposit(did):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    x = PlaidDeposit.query.filter_by(id=did, user_id=uid).first()
    if not x:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        # A synced row would simply come back on the next sync, and deleting it would
        # look like it worked until then. Only hand-entered income can be removed.
        if not x.is_manual():
            return jsonify({'error': 'This came from the bank feed and cannot be deleted. '
                                     'Re-file it instead.'}), 400
        # A bank deposit that settled this entry was not counted BECAUSE this one was.
        # Release it, so the money is still counted once rather than not at all.
        PlaidDeposit.query.filter_by(user_id=uid, settles_deposit_id=x.id).update(
            {'settles_deposit_id': None}, synchronize_session=False)
        db.session.delete(x)
        db.session.commit()
        return jsonify({'success': True})
    try:
        _apply_deposit_fields(x, request.get_json() or {}, uid)
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify(x.to_dict())


def _reconcile_deposit(x, item, uid):
    """Say what one bank deposit was. Raises ValueError with a reason a person can act on.

    Whatever it was filed as before is dropped first, so changing your mind is the same
    single step as deciding, and no leftover match can keep the money out of the totals.
    """
    if x.is_manual():
        raise ValueError('you entered that one by hand; match the bank deposit to it instead')
    what = item.get('as')
    x.settles_deposit_id = x.income_event_id = x.income_source_id = None
    if what == 'match':
        kind, _, rid = str(item.get('tie') or '').partition(':')
        field = {'deposit': 'settles_deposit_id', 'event': 'income_event_id'}.get(kind)
        if not field or not rid.isdigit():
            raise ValueError('choose the income it matches')
        if kind == 'event' and PlaidDeposit.query.filter(
                PlaidDeposit.user_id == uid, PlaidDeposit.income_event_id == int(rid),
                PlaidDeposit.id != x.id).first():
            raise ValueError('that payment is already matched to another deposit')
        _apply_deposit_fields(x, {'kind': 'income', field: int(rid)}, uid)
    elif what == 'income':
        if not item.get('income_source_id'):
            raise ValueError('choose which income it is')
        _apply_deposit_fields(x, {'kind': 'income',
                                  'income_source_id': item['income_source_id']}, uid)
    elif what in ('refund', 'own_account'):
        _apply_deposit_fields(x, {'kind': what}, uid)
    elif what == 'clear':
        acct = PlaidAccount.query.filter_by(user_id=uid, account_id=x.plaid_account_id).first()
        x.kind = _classify_deposit({'personal_finance_category': {'primary': x.pfc_primary}},
                                   acct.type if acct else None)
        x.kind_locked = False
    else:
        raise ValueError('say what it was: match, income, refund, own_account or clear')


@app.route('/api/finance/deposits/reconcile', methods=['POST'])
@require_api_auth
def finance_reconcile_deposits():
    """File one or many bank deposits. All of them or none: half a batch would leave the
    reader working out which half."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    items = (request.get_json() or {}).get('items')
    if (not isinstance(items, list) or not 0 < len(items) <= 300
            or not all(isinstance(i, dict) for i in items)):
        return jsonify({'error': 'items must be a list of 1 to 300 deposits'}), 400
    for item in items:
        did = str(item.get('id') or '')
        x = PlaidDeposit.query.filter_by(id=int(did), user_id=uid).first() if did.isdigit() else None
        if not x:
            db.session.rollback()
            return jsonify({'error': 'deposit not found', 'id': item.get('id')}), 404
        what = ('%s, $%.2f: ' % (x.description or 'Deposit', float(x.amount or 0))
                if len(items) > 1 else '')
        try:
            _reconcile_deposit(x, item, uid)
        except ValueError as e:
            db.session.rollback()
            return jsonify({'error': what + str(e), 'id': item.get('id')}), 400
    db.session.commit()
    return jsonify({'changed': len(items)})


@app.route('/api/finance/deposits/<int:did>/matches', methods=['GET'])
@require_api_auth
def finance_deposit_matches(did):
    """The income already entered by hand that one bank deposit could be, likeliest first."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    x = PlaidDeposit.query.filter_by(id=did, user_id=uid).first()
    if not x:
        return jsonify({'error': 'Not found'}), 404
    if x.is_manual():
        return jsonify({'error': 'that is income you entered by hand'}), 400
    recorded = _recorded_income(uid, keep=x)
    likely = (_suggest_matches([x], recorded).get(x.id) or {}).get('tie')
    tie = ('deposit:%d' % x.settles_deposit_id if x.settles_deposit_id
           else 'event:%d' % x.income_event_id if x.income_event_id else None)
    amt = round(float(x.amount or 0), 2)
    recorded.sort(key=lambda r: (r['tie'] != tie, r['tie'] != likely, r['amount'] != amt,
                                 abs((r['date'] - x.posted_at).days), r['tie']))
    acct = PlaidAccount.query.filter_by(user_id=uid, account_id=x.plaid_account_id).first()
    return jsonify({
        'deposit': {**x.to_dict(), 'account_name': acct.display_name() if acct else None,
                    'kind_label': _DEPOSIT_KIND_LABELS.get(x.kind, x.kind), 'tie': tie,
                    # Still to be named, as opposed to filed and being looked at again.
                    'waiting': (x.kind in UNCOUNTED_DEPOSIT_KINDS and not tie
                                and not x.income_source_id)},
        'likely': likely,
        'candidates': [_match_out(r) for r in recorded[:60]],
        'more': max(0, len(recorded) - 60),
    })


# Balances that move in both directions. Only the payment side reaches this app when the
# account itself is not connected, so these are never adjusted from a transaction.
REVOLVING_DEBT_TYPES = {'credit_card', 'line_of_credit', 'heloc'}


def _debt_is_bank_reported(user_id, debt_id):
    """True when a connected account supplies this debt's balance."""
    return PlaidAccount.query.filter_by(user_id=user_id, linked_debt_id=debt_id).first() is not None


def _payment_floor(debt):
    """The date up to and including which payments are already inside debt.balance.

    A hand-entered balance is a statement figure: whoever typed it read it off the lender
    AFTER some payments had posted, so those payments are already in it. Nothing recorded
    which ones, and _apply_debt_payments therefore applied every unapplied row in the
    ledger -- however old -- to whatever figure it found.

    That is not hypothetical. Three debts here were created on 2026-08-21 at round opening
    figures and a backfill on 13 October applied payments from June, July and August:

        1st Mortgage      $342,000.00 entered, 1 payment pre-dating it, $1,341.19 removed
        Home Improvement   $56,000.00 entered, 3 payments pre-dating it,  $601.57 removed
        Car Loan           $26,000.00 entered, 3 payments pre-dating it, $1,452.54 removed

    $3,395.30 of principal retired a second time. Debt understated is net worth
    overstated, so the comparison is deliberately `<=`, not `<`: when a payment posts on
    the very day a balance is stated there is no way to know which side of it the figure
    was read, and the safe guess is the one that leaves a debt looking too big rather than
    too small.

    balance_as_of is the answer when it is set. For a row that predates the column,
    created_at is the honest fallback -- a balance cannot describe a lender's figure from
    before the record existed. date.min when there is neither, which applies everything
    and preserves the old behaviour rather than silently skipping a whole ledger.
    """
    if getattr(debt, 'balance_as_of', None):
        return debt.balance_as_of
    if debt.created_at:
        return debt.created_at.date() if hasattr(debt.created_at, 'date') else debt.created_at
    return date.min


def _split_payment(debt, amount):
    """Split a payment into (interest, principal) for the CURRENT balance.

    The whole payment is not principal, and treating it as though it were is not a rounding
    error. A $750 payment against a roof loan at 11.9% on $56,000 is $555.33 of interest
    and $194.67 of principal -- take the full $750 off and the loan appears to clear in
    six years instead of twenty-four.

    A 0% plan has no interest, so the whole payment reduces it, which is what a tuition
    plan should do. A payment smaller than the month's interest reduces nothing rather
    than growing the balance: negative amortisation is real, but inferring it from a bank
    feed is a guess, and quietly inflating a debt is the worse failure.
    """
    bal = float(debt.balance or 0)
    rate = debt.current_apr() / 100.0 / 12.0
    interest = round(bal * rate, 2) if rate > 0 else 0.0
    escrow = round(float(getattr(debt, 'escrow_monthly', 0) or 0), 2)
    principal = round(max(0.0, amount - interest - escrow), 2)
    return interest, min(principal, bal)


def _apply_debt_payments(user_id, since=None):
    """Move the balance of a debt the bank does not report, when a payment for it posts.

    A synced card gets its balance from the bank on every sync. A hand-tracked debt has no
    feed, so nothing ever moved it: a tuition plan sat at its opening figure for months
    while the payment left the account every one of them, and the payoff plan, the
    net-worth figure and the interest forecast were all built on a number that never
    changed.

    Only debts with no connected account are touched. Applying a payment to a synced card
    would fight the bank's own figure and lose.
    """
    bills = [b for b in RecurringBill.query.filter(
        _visible(RecurringBill, user_id), RecurringBill.active.is_(True)).all()
        if b.linked_debt_id]
    if not bills:
        return 0

    by_key = {}
    for b in bills:
        if _debt_is_bank_reported(user_id, b.linked_debt_id):
            continue
        # Revolving credit is excluded, and not as a precaution. An installment loan only
        # ever goes down, so payment minus interest IS the new balance. A card goes up
        # too, and the only side visible here is the payment leaving the bank -- the
        # purchases land on the card itself. Applying one side of a two-sided account
        # walks the balance steadily, confidently wrong.
        d = Debt.query.filter_by(id=b.linked_debt_id, user_id=user_id).first()
        if not d or (d.type or '') in REVOLVING_DEBT_TYPES:
            continue
        for cand in (b.payee, b.name):
            k = recurring_detector.merchant_key(cand)
            if k:
                by_key.setdefault(k, b.linked_debt_id)
    if not by_key:
        return 0

    q = SpendTransaction.query.filter(
        _visible(SpendTransaction, user_id),
        SpendTransaction.debt_applied_at.is_(None),
        SpendTransaction.amount > 0)
    if since:
        q = q.filter(SpendTransaction.posted_at >= since)

    debts, applied = {}, 0
    # Oldest first: each payment's interest is computed on the balance the one before it
    # left behind, so order changes the answer.
    for t in sorted(q.all(), key=lambda x: (x.posted_at, x.id)):
        k = recurring_detector.merchant_key(t.merchant or t.description or '')
        if not k:
            continue
        did = by_key.get(k)
        if not did:
            first = k.split()[0] if k.split() else ''
            hits = {v for bk, v in by_key.items() if bk.split() and bk.split()[0] == first}
            did = hits.pop() if len(hits) == 1 else None
        if not did:
            continue
        debt = debts.get(did) or Debt.query.filter_by(id=did, user_id=user_id).first()
        if not debt:
            continue
        debts[did] = debt
        # Already inside the stored figure. Left unapplied rather than marked applied:
        # the row is not spent work, it is evidence, and if the balance is later restated
        # as of an earlier date it should be picked up then.
        if t.posted_at and t.posted_at <= _payment_floor(debt):
            continue
        interest, principal = _split_payment(debt, round(float(t.amount), 2))
        debt.balance = round(max(0.0, float(debt.balance or 0) - principal), 2)
        # The balance now describes the world just after this payment, so say so. Without
        # this the floor would never move and every later run would re-apply from the
        # original figure's date.
        debt.balance_as_of = t.posted_at
        t.debt_applied_at = datetime.utcnow()
        if not t.to_debt_id and not t.debt_id:
            t.to_debt_id = did
        applied += 1
    return applied


@app.route('/api/finance/debts/apply-payments', methods=['POST'])
@require_api_auth
def finance_apply_debt_payments():
    """Catch a hand-tracked debt up with the payments already in the ledger."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    n = _apply_debt_payments(uid)
    db.session.commit()
    return jsonify({'applied': n})


@app.route('/api/finance/bills/advance', methods=['POST'])
@require_api_auth
def finance_advance_bills():
    """Roll bills whose stored due date has passed on to their next occurrence.

    Runs on every Plaid sync too; this is for catching up without waiting for one.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    moved = _advance_stale_bills(uid)
    return jsonify({'advanced': len(moved), 'bills': moved})


@app.route('/api/finance/debts/<int:did>/payment', methods=['POST'])
@require_api_auth
def finance_debt_payment(did):
    """Record a payment against a debt the app tracks by hand.

    A synced card gets its balance from the bank. A hand-tracked debt -- a tuition plan,
    a family loan -- does not, so nothing moved its balance and it sat at its opening
    figure forever. This writes BOTH halves: the balance comes down, and the money leaving
    the account is recorded as a transfer so it never counts as spending.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    debt = _get_editable(Debt, did, uid)
    if not debt:
        return jsonify({'error': 'Not found'}), 404
    d = request.get_json() or {}
    try:
        amount = round(float(d.get('amount') or 0), 2)
    except (TypeError, ValueError):
        return jsonify({'error': 'amount must be a number'}), 400
    if amount <= 0:
        return jsonify({'error': 'amount must be greater than zero'}), 400
    when = _parse_csv_date((d.get('posted_at') or '').strip()) or date.today()

    txn = None
    raw_from = (d.get('from_account_id') or '')
    if raw_from:
        try:
            acct_id = int(raw_from)
        except (TypeError, ValueError):
            return jsonify({'error': 'from_account_id must be a number'}), 400
        if not FinanceAccount.query.filter(FinanceAccount.id == acct_id,
                                           _visible(FinanceAccount, uid)).first():
            return jsonify({'error': 'account not found'}), 404
        txn = SpendTransaction(
            user_id=uid, posted_at=when, amount=amount, category='transfer',
            description='Payment to %s' % debt.name, merchant=debt.name,
            account_id=acct_id, to_debt_id=debt.id, source='manual')
        db.session.add(txn)

    before = float(debt.balance or 0)
    interest, principal = _split_payment(debt, amount)
    debt.balance = round(max(0.0, before - principal), 2)
    # Moved forward only. A payment entered out of order -- last month's, recorded late --
    # still reduces the balance, but it must not drag the as-of date backwards and let the
    # automatic pass re-apply everything in between.
    if debt.balance_as_of is None or when > debt.balance_as_of:
        debt.balance_as_of = when
    if txn is not None:
        # Marked as already applied, or the automatic pass would find this row later and
        # pay the same money down a second time.
        txn.debt_applied_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'success': True, 'balance_before': round(before, 2),
                    'balance': float(debt.balance), 'paid': amount,
                    'interest': interest, 'principal': principal,
                    'transaction_id': txn.id if txn is not None else None}), 201


@app.route('/api/finance/deposits', methods=['GET'])
@require_api_auth
def finance_deposits():
    """Incoming amounts, which are deliberately NOT in the spending ledger."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    # The arrivals whose other half was never found, which count toward nothing until
    # someone says what they are. See _unpaired_arrivals.
    if request.args.get('unpaired') in ('1', 'true', 'yes'):
        return jsonify(_unpaired_arrivals(uid, limit=300))
    q = PlaidDeposit.query.filter_by(user_id=uid)
    kind = (request.args.get('kind') or '').lower()
    if kind in PlaidDeposit.KINDS:
        q = q.filter(PlaidDeposit.kind == kind)
    rows = q.order_by(PlaidDeposit.posted_at.desc()).limit(300).all()
    names = {a.account_id: a.display_name()
             for a in PlaidAccount.query.filter_by(user_id=uid).all()}
    out = []
    for d in rows:
        r = d.to_dict()
        r['account_name'] = names.get(d.plaid_account_id)
        out.append(r)
    return jsonify({'deposits': out, 'count': len(out)})


@app.route('/api/finance/deposits/<int:did>/attribute', methods=['PUT'])
@require_api_auth
def finance_attribute_deposit(did):
    """Tie a deposit to the income source it came from, or clear that."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    row = PlaidDeposit.query.filter_by(id=did, user_id=uid).first()
    if not row:
        return jsonify({'error': 'Not found'}), 404
    sid = (request.get_json() or {}).get('income_source_id')
    if sid in (None, ''):
        row.income_source_id = None
    else:
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            return jsonify({'error': 'income_source_id must be a number'}), 400
        if not IncomeSource.query.filter(IncomeSource.id == sid,
                                         _visible(IncomeSource, uid)).first():
            return jsonify({'error': 'Income source not found'}), 404
        _named_as_income(row, sid)
        row.income_source_id = sid
    db.session.commit()
    return jsonify({'success': True, 'deposit': row.to_dict()})


@app.route('/api/plaid/items/<int:iid>/backfill', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_backfill(iid):
    """Replay an institution's whole history from a null cursor.

    Needed because /transactions/sync only ever moves forward: anything the app declined to
    store at the time — every deposit, before they were kept — is behind the cursor and an
    ordinary sync will never offer it again.

    Safe to run repeatedly. Dedupe is by external_id, and a backfill skips rows that already
    exist rather than rewriting them, so the worst case is that it finds nothing new.
    """
    import plaid_client as pc
    uid = _get_current_user_id()
    item = _plaid_item_or_404(uid, iid)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    try:
        return jsonify(_plaid_sync_item(item, backfill=True))
    except pc.PlaidError as e:
        db.session.rollback()
        _record_item_error(item, e)
        db.session.commit()
        return jsonify({'error': str(e), 'code': e.code, 'status': item.status}), 502


@app.route('/api/plaid/backfill', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_backfill_all():
    """Backfill every connection. One failing institution must not abort the others."""
    import plaid_client as pc
    uid = _get_current_user_id()
    results = []
    totals = {'added': 0, 'skipped_income': 0, 'unchanged': 0}
    for item in PlaidItem.query.filter_by(user_id=uid).all():
        try:
            r = _plaid_sync_item(item, backfill=True)
            for k in totals:
                totals[k] += r.get(k, 0)
            results.append({'institution': item.institution_name, **r})
        except pc.PlaidError as e:
            db.session.rollback()
            _record_item_error(item, e)
            db.session.commit()
            results.append({'institution': item.institution_name, 'error': str(e),
                            'code': e.code})
    return jsonify({'totals': totals, 'results': results})


@app.route('/api/plaid/accounts', methods=['GET'])
@require_api_auth
@require_perm('plaid_link')
def plaid_accounts():
    """Every account inside every connection, with a suggested link for the unlinked ones.

    This is what turns "1 connection: Chase" into the three accounts that connection
    actually brought back.
    """
    uid = _get_current_user_id()
    items = {i.id: i for i in PlaidItem.query.filter_by(user_id=uid).all()}
    debts = Debt.query.filter_by(user_id=uid).all()
    accounts = FinanceAccount.query.filter_by(user_id=uid).all()
    portfolios = PortfolioAccount.query.filter_by(user_id=uid).all()
    out = []
    for pa in PlaidAccount.query.filter_by(user_id=uid).order_by(PlaidAccount.item_id,
                                                                PlaidAccount.type).all():
        d = pa.to_dict()
        item = items.get(pa.item_id)
        d['institution_name'] = item.institution_name if item else None
        if pa.linked_portfolio_id:
            pf = next((x for x in portfolios if x.id == pa.linked_portfolio_id), None)
            if pf:
                d['portfolio_value'] = _portfolio_value(pf)
                d['portfolio_variance'] = (round(float(pa.current_balance or 0)
                                                 - d['portfolio_value'], 2)
                                           if pa.current_balance is not None else None)
        if not (pa.linked_debt_id or pa.linked_account_id or pa.linked_portfolio_id):
            sid, score = _suggest_link(pa, debts, accounts)
            d['suggested_link_id'] = sid
            d['suggested_link_kind'] = 'debt' if pa.is_debt() else 'account'
            d['suggested_confidence'] = score
            # Whether "add it as a new record" can be offered. Not for an investment
            # account: its record is a portfolio of holdings, which one balance cannot start.
            d['can_start_record'] = _new_record_kind(pa) is not None
        # The book this account's new transactions are filed to, and the record it lives
        # on. That record is the only place it can be set, and the debt and account forms
        # are not where anyone looks for "where do my Amex charges go".
        rec = None
        if pa.linked_debt_id:
            x = next((x for x in debts if x.id == pa.linked_debt_id), None)
            rec = ('debt', x) if x else None
        elif pa.linked_account_id:
            x = next((x for x in accounts if x.id == pa.linked_account_id), None)
            rec = ('account', x) if x else None
        d['book_record'] = ({'kind': rec[0], 'id': rec[1].id, 'name': rec[1].name}
                            if rec else None)
        d['book_id'] = rec[1].entity_id if rec else None
        # How much of the ledger came from this account, so an unlinked one with hundreds of
        # transactions is obviously worth linking.
        d['transaction_count'] = SpendTransaction.query.filter_by(
            user_id=uid, plaid_account_id=pa.account_id).count()
        out.append(d)
    # Collisions that already exist. Rejecting new ones does not undo the ones made before
    # the rule, and a record quietly reporting another account's balance is worth saying.
    seen = {}
    for a in out:
        for f in ('linked_account_id', 'linked_debt_id', 'linked_portfolio_id'):
            if a.get(f):
                seen.setdefault((f, a[f]), []).append(a['display_name'])
    rollups = [{'field': f, 'id': i, 'accounts': names}
               for (f, i), names in seen.items() if len(names) > 1]

    return jsonify({'accounts': out,
                    'rollups': rollups,
                    'books': [{'id': e.id, 'name': e.name}
                              for e in _visible_entities(uid).order_by(Entity.name).all()],
                    'linkable': {
                        'debts': [{'id': x.id, 'name': x.name, 'balance': float(x.balance or 0)}
                                  for x in debts],
                        'accounts': [{'id': x.id, 'name': x.name, 'type': x.type,
                                      'balance': float(x.balance or 0)} for x in accounts],
                        # A brokerage or IRA is tracked in the portfolio module, not as a
                        # FinanceAccount, so offering only the latter left the account the
                        # user actually manages missing from the list entirely.
                        'portfolios': [{'id': x.id, 'name': x.name,
                                        'value': _portfolio_value(x)} for x in portfolios],
                    }})


@app.route('/api/plaid/accounts/<int:aid>/link', methods=['PUT'])
@require_api_auth
@require_perm('plaid_link')
def plaid_link_account(aid):
    """Point a bank account at the Debt or FinanceAccount it corresponds to.

    Linking immediately refreshes that record's balance from the bank, which is the whole
    reason to do it — and is also why this is never applied automatically from a name guess:
    linking the wrong card silently overwrites a real balance.
    """
    uid = _get_current_user_id()
    pa = PlaidAccount.query.filter_by(id=aid, user_id=uid).first()
    if not pa:
        return jsonify({'error': 'Not found'}), 404
    d = request.get_json() or {}
    kind = (d.get('kind') or '').lower()
    rid = d.get('id')

    # "Add it as a new record": for an account the sync left unlinked because something
    # hand-entered MIGHT already be it, once the person has said nothing is.
    if kind == 'new':
        if pa.linked_debt_id or pa.linked_account_id or pa.linked_portfolio_id:
            return jsonify({'error': 'This account is already linked. Unlink it first.'}), 409
        if _new_record_kind(pa) is None:
            return jsonify({'error': 'An investment account is tracked as a portfolio. '
                                     'Link it to one instead.'}), 400
        item = PlaidItem.query.filter_by(id=pa.item_id, user_id=uid).first()
        made = _start_record_for(pa, item.institution_name if item else None)
        moved = _attribute_linked_transactions(uid, only_account=pa.id)
        db.session.commit()
        return jsonify({'success': True, 'account': pa.to_dict(), 'created': made,
                        'transactions_attributed': moved})

    if kind in ('', 'none') or rid in (None, ''):
        pa.linked_debt_id = pa.linked_account_id = pa.linked_portfolio_id = None
        moved = _attribute_linked_transactions(uid, only_account=pa.id)
        db.session.commit()
        return jsonify({'success': True, 'account': pa.to_dict(),
                        'transactions_attributed': moved})
    try:
        rid = int(rid)
    except (TypeError, ValueError):
        return jsonify({'error': 'id must be a number'}), 400

    if kind == 'debt':
        if not Debt.query.filter_by(id=rid, user_id=uid).first():
            return jsonify({'error': 'Debt not found'}), 404
        pa.linked_debt_id, pa.linked_account_id = rid, None
        pa.linked_portfolio_id = None
    elif kind == 'account':
        if not FinanceAccount.query.filter_by(id=rid, user_id=uid).first():
            return jsonify({'error': 'Account not found'}), 404
        pa.linked_account_id, pa.linked_debt_id = rid, None
        pa.linked_portfolio_id = None
    elif kind == 'portfolio':
        if not PortfolioAccount.query.filter_by(id=rid, user_id=uid).first():
            return jsonify({'error': 'Portfolio account not found'}), 404
        pa.linked_portfolio_id = rid
        pa.linked_account_id = pa.linked_debt_id = None
    else:
        return jsonify({'error': "kind must be 'debt', 'account', 'portfolio', 'new', or "
                                 "empty to unlink"}), 400

    _apply_plaid_balance(pa)
    # The transactions from this account follow the link, including when it is cleared.
    moved = _attribute_linked_transactions(uid, only_account=pa.id)
    db.session.commit()
    return jsonify({'success': True, 'account': pa.to_dict(),
                    'transactions_attributed': moved})


@app.route('/api/plaid/accounts/attribute', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_attribute_transactions():
    """Point every imported transaction at the account or card it came from.

    Needed as a one-off because the links were made before anything resolved them onto the
    transactions; after this it happens on every sync and whenever a link changes.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    moved = _attribute_linked_transactions(uid)
    db.session.commit()
    unattributed = SpendTransaction.query.filter(
        SpendTransaction.user_id == uid,
        SpendTransaction.account_id.is_(None),
        SpendTransaction.debt_id.is_(None)).count()
    return jsonify({'attributed': moved, 'still_unattributed': unattributed})


@app.route('/api/plaid/accounts/refresh', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_refresh_accounts():
    """Re-fetch balances for every connection without pulling transactions.

    Cheap next to a full sync, and it is the call worth making often: a linked balance that
    is a week stale makes utilization and runway quietly wrong.
    """
    import plaid_client as pc
    uid = _get_current_user_id()
    seen, errors, started = 0, [], []
    for item in PlaidItem.query.filter_by(user_id=uid).all():
        try:
            seen += _sync_plaid_accounts(item, created=started)
        except pc.PlaidError as e:
            _record_item_error(item, e)
            errors.append({'institution': item.institution_name, 'error': str(e)})
        except Exception as e:
            errors.append({'institution': item.institution_name, 'error': str(e)})
    db.session.commit()
    return jsonify({'success': not errors, 'accounts_refreshed': seen, 'errors': errors,
                    'records_started': started})


def _classify_deposit(txn, account_type):
    """What an incoming amount actually is.

    The account it landed in settles most of it: money arriving on a CREDIT card is a
    payment to that card, whatever Plaid calls it. Only after that does the category matter.
    """
    pfc = (txn.get('personal_finance_category') or {})
    primary = (pfc.get('primary') or '').upper()
    if (account_type or '') == 'credit':
        return 'card_payment'
    if primary == 'INCOME':
        return 'income'
    if primary == 'TRANSFER_IN':
        return 'transfer_in'
    return 'unknown'


def _is_payment_to_own_card(txn, card_names):
    """A payment a card received, reported as though the card had spent it.

    PayPal sends its Mastercard's payments with the sign of a purchase and the card itself
    as the payee: "PayPal Cashback Mastercard", $150.00. Read literally that is $150 of
    shopping on top of whatever the card bought, and the checking half it belongs to never
    finds a match. No shop is named after the card it was paid with, so the whole name
    matching is enough -- and only on that card's own account, because the same words
    leaving checking are the other half of the payment.
    """
    name = ' '.join((txn.get('name') or '').split()).casefold()
    return (bool(name) and float(txn.get('amount') or 0) > 0
            and name in card_names.get(txn.get('account_id'), ()))


def _record_deposit(item, txn, acct_types):
    """Store an incoming amount. Never touches SpendTransaction: this is not spending."""
    ext = 'plaid:%s' % txn.get('transaction_id')
    posted = _parse_csv_date(txn.get('date'))
    if not posted:
        return
    row = PlaidDeposit.query.filter_by(user_id=item.user_id, external_id=ext).first()
    if row is None:
        row = PlaidDeposit(user_id=item.user_id, external_id=ext)
        db.session.add(row)
    pfc = (txn.get('personal_finance_category') or {})
    aid = txn.get('account_id')
    row.plaid_account_id = aid
    row.posted_at = posted
    row.description = (txn.get('name') or 'Deposit')[:200]
    row.merchant = (txn.get('merchant_name') or None)
    # Plaid is positive when money LEAVES; an inbound amount is therefore negative. Store it
    # positive, because "a deposit of -2400" reads as a mistake in every report it appears in.
    row.amount = round(abs(float(txn.get('amount') or 0)), 2)
    row.pfc_primary = (pfc.get('primary') or None)
    row.pfc_detailed = (pfc.get('detailed') or None)
    # A kind a person chose outranks the classifier, the way category_locked does for
    # spending. Without this a `modified` or a backfill silently re-labelled a Blue Cross
    # settlement or a brokerage sale back to transfer_in.
    if not row.kind_locked:
        row.kind = _classify_deposit(txn, acct_types.get(aid))


# A transfer and its landing are usually a day apart and sometimes a long weekend.
TRANSFER_PAIR_DAYS = 4


def _pair_transfers(user_id, since=None):
    """Recognise money moving between the user's own accounts by finding both halves.

    Name rules catch "To Checking" and "AMEX EPAYMENT" but not "JPMORGAN CHASE BANK, NA" --
    and a $9,000 move to a Chase account read as $9,000 of spending. The reliable signal is
    the other half: an outflow on one connected account and an inbound transfer of exactly
    the same amount on ANOTHER connected account within a few days.

    Deliberately narrow, because a wrong match hides real spending:
      - both halves must come from the bank (a hand-entered row is never paired),
      - the amounts must match to the cent and the accounts must differ,
      - the inbound half must be a transfer or a card payment, never income,
      - each deposit pairs with one outflow, the nearest in date,
      - a row that was paired once and put back to spending is left alone for good.
    Returns the number of pairs made.
    """
    q = SpendTransaction.query.filter(
        SpendTransaction.user_id == user_id,
        SpendTransaction.plaid_account_id.isnot(None),
        SpendTransaction.paired_deposit_id.is_(None),
        SpendTransaction.repeat_of_id.is_(None),    # a purchase, not money moving
        SpendTransaction.amount > 0)
    dq = PlaidDeposit.query.filter(PlaidDeposit.user_id == user_id,
                                   PlaidDeposit.kind.in_(('transfer_in', 'card_payment')))
    if since:
        q = q.filter(SpendTransaction.posted_at >= since - timedelta(days=TRANSFER_PAIR_DAYS))
        dq = dq.filter(PlaidDeposit.posted_at >= since)
    # Outflows ALREADY filed as transfers are candidates too. Pairing is not only how a
    # move gets reclassified -- it is the only thing that claims the INBOUND half. Skip
    # the outflows a name rule already got right and their deposits are never claimed:
    # "From Savings" $612.39 and a $1,500 move from Chase sat in the arrivals queue as
    # money from outside, with their other halves right there, same cents, same day.
    # Setting `transfer` on a row that is already `transfer` changes nothing.
    outflows = q.all()
    claimed = {pid for (pid,) in db.session.query(SpendTransaction.paired_deposit_id).filter(
        SpendTransaction.user_id == user_id, SpendTransaction.paired_deposit_id.isnot(None)).all()}
    links = {a.account_id: a for a in PlaidAccount.query.filter_by(user_id=user_id).all()}
    used, pairs = set(), 0
    for dep in sorted(dq.all(), key=lambda d: (d.posted_at, d.id)):
        if dep.id in claimed:
            continue
        amt = round(float(dep.amount or 0), 2)
        cands = [t for t in outflows
                 if t.id not in used and t.plaid_account_id != dep.plaid_account_id
                 and round(float(t.amount or 0), 2) == amt
                 and abs((t.posted_at - dep.posted_at).days) <= TRANSFER_PAIR_DAYS]
        if not cands:
            continue
        out = min(cands, key=lambda t: (abs((t.posted_at - dep.posted_at).days), t.id))
        used.add(out.id)
        out.category = 'transfer'
        out.paired_deposit_id = dep.id
        dest = links.get(dep.plaid_account_id)
        if dest is not None:
            if dest.linked_debt_id and dest.linked_debt_id != out.debt_id:
                out.to_debt_id, out.to_account_id = dest.linked_debt_id, None
            elif dest.linked_account_id and dest.linked_account_id != out.account_id:
                out.to_account_id, out.to_debt_id = dest.linked_account_id, None
        pairs += 1
    return pairs


# PayPal dates a purchase when it is made; the card that paid posts it up to a long
# weekend later. The day of slack the other way is for time zones.
WALLET_REPEAT_EARLY_DAYS, WALLET_REPEAT_LATE_DAYS = 1, 4
# A charge for part of the price has no matching amount to vouch for it, so it gets less.
WALLET_SPLIT_LATE_DAYS = 2
_WALLET_PAYEE = re.compile(r'^\s*payment to\s+', re.I)


def _shop_names(t):
    """What a row calls the shop, in the forms two banks are likely to agree on."""
    names = {recurring_detector.merchant_key(_WALLET_PAYEE.sub('', x or ''))
             for x in (t.merchant, t.description)}
    # "PAYPAL" alone names the go-between, not a shop, and would match anything.
    return {n for n in names if n and n.split()[0] != 'PAYPAL'}


def _file_wallet_repeats(user_id, since=None):
    """Count a purchase once when PayPal and the card behind it both report it.

    Netflix paid through PayPal with the Amex is one charge of $26.99 that arrives twice:
    from PayPal, and a day later from Amex. The card's row is the one that counts, because
    the card is what paid. PayPal's is filed with the transfers, which every spend total
    already leaves out, and points at the row that replaced it.

    PayPal also spends its own balance first and charges only the rest. Then it reports
    the whole $15.99 while the card reports $9.99, and the card's part counts twice. That
    row keeps its category and counts the $6.00 the balance paid.

    Narrow, because a wrong match hides real spending:
      - only a row on a PayPal balance account is ever changed, never the card's,
      - same shop, and the card's row a few days later at most,
      - for a repeat, the same amount to the cent,
      - for a split, exactly one smaller card charge it could be, and a balance share no
        bigger than what had reached PayPal. A split empties the balance, so that is
        counted from the one before. It is what tells $9.99 of a $15.99 purchase from an
        unrelated $25 order at the same shop as a $318 one,
      - one card row answers for one PayPal row, the nearest in date,
      - a row a person has filed, spread or attached a receipt to is not picked up.
    A purchase only PayPal reports -- paid from its balance, or on a card with no feed --
    has no second row, so it goes on counting.

    Every link is checked again each time. A pending charge is replaced by its posted one
    under a new id, and sometimes never posts at all; when the card's row is gone and
    nothing takes its place, the PayPal row goes back to what it was. A link already made
    is not asked to prove the shop or the balance again, so one set by hand holds where
    the two banks spell a name differently. Returns the number of rows newly linked.
    """
    wallets = {a.account_id for a in PlaidAccount.query.filter_by(
        user_id=user_id, type='depository', subtype='paypal').all()}
    if not wallets:
        return 0
    q = SpendTransaction.query.filter(SpendTransaction.user_id == user_id,
                                      SpendTransaction.plaid_account_id.isnot(None),
                                      SpendTransaction.amount > 0)
    mine = q.filter(SpendTransaction.plaid_account_id.in_(wallets))
    if since:
        mine = mine.filter(db.or_(SpendTransaction.posted_at >= since,
                                  SpendTransaction.repeat_of_id.isnot(None)))
    mine = mine.order_by(SpendTransaction.posted_at, SpendTransaction.id).all()
    if not mine:
        return 0
    cards = [t for t in q.filter(
        SpendTransaction.plaid_account_id.notin_(wallets),
        SpendTransaction.posted_at >= mine[0].posted_at
        - timedelta(days=WALLET_REPEAT_EARLY_DAYS)).all()
        if (t.category or 'other') not in NON_SPEND_CATEGORIES]
    arrivals = [(d.posted_at, float(d.amount or 0)) for d in PlaidDeposit.query.filter(
        PlaidDeposit.user_id == user_id, PlaidDeposit.plaid_account_id.in_(wallets)).all()]

    def price(w):
        return round(float(w.amount if w.full_amount is None else w.full_amount), 2)

    def charge(c):
        return round(float(c.amount), 2)

    def near(w, c, early, late):
        return (-early <= (c.posted_at - w.posted_at).days <= late
                and (w.repeat_of_id == c.id or bool(_shop_names(w) & _shop_names(c))))

    open_rows = [w for w in mine if w.repeat_of_id is not None or not (
        w.category_locked or w.paired_deposit_id or w.tax_document_id
        or (w.spread_months or 1) > 1 or w.category in NON_SPEND_CATEGORIES)]
    match, taken = {}, set()
    same = [(w.repeat_of_id != c.id, abs((c.posted_at - w.posted_at).days), n, c.id, w, c)
            for n, w in enumerate(open_rows) for c in cards if charge(c) == price(w)
            and near(w, c, WALLET_REPEAT_EARLY_DAYS, WALLET_REPEAT_LATE_DAYS)]
    for *_rank, w, c in sorted(same, key=lambda x: x[:4]):
        if w.id not in match and c.id not in taken:
            match[w.id] = c
            taken.add(c.id)
    emptied = None
    for w in open_rows:                 # oldest first: each split starts from the last one
        if w.id in match:
            continue
        part = [c for c in cards if c.id not in taken and charge(c) < price(w)
                and near(w, c, 0, WALLET_SPLIT_LATE_DAYS)]
        held = [c for c in part if c.id == w.repeat_of_id]
        if not held and len(part) != 1:
            continue
        c = (held or part)[0]
        reached = sum(amt for day, amt in arrivals
                      if day <= w.posted_at and (emptied is None or day >= emptied))
        if held or round(price(w) - charge(c), 2) <= round(reached, 2):
            match[w.id] = c
            taken.add(c.id)
            emptied = w.posted_at

    found = 0
    for w in open_rows:
        c, linked = match.get(w.id), w.repeat_of_id is not None
        if c is None and not linked:
            continue
        found += not linked
        full = price(w)
        split = c is not None and charge(c) < full
        w.amount = round(full - charge(c), 2) if split else full
        w.full_amount = full if split else None
        if not w.category_locked:
            moved = w.category in NON_SPEND_CATEGORIES
            if c is not None and not split:
                if not moved:           # also when a bank update has just refiled it
                    w.repeat_category, w.category = w.category, 'transfer'
            elif moved:
                w.category = w.repeat_category or 'other'
        if c is None or split:
            w.repeat_category = None
        w.repeat_of_id = c.id if c is not None else None
    return found


# How far from its due day a card payment may post and still be taken as that payment.
CARD_PAYMENT_EARLY_DAYS, CARD_PAYMENT_LATE_DAYS = 3, 7


def _link_unfed_card_payments(user_id, since=None):
    """Recognise payments to a card no bank feed covers, from the bill that declares them.

    _pair_transfers needs both halves of a move, and a card that was never connected only
    ever shows one. Its payment therefore counted as everyday spending every month --
    "PAYPAL" $150.00 -- on top of whatever the card had bought. The bill stands in for the
    missing half.

    Narrow, for the same reason the pairing is. The payment's name is also the name on real
    purchases, and a wrong match hides spending:
      - the whole name must be the card's, its lender's or the bill's. "PAYPAL" is the card;
        "PAYPAL PURCHASE" and "PAYPAL *STEAM" are shops,
      - it must leave the account the bill is paid from, near the due day, and not be far
        below the usual payment,
      - one payment per due date, the nearest; two cards that could both claim it, neither,
      - a row whose category a person chose is left alone.
    A row linked earlier and since refiled by a bank update is put back. The card's balance
    is not touched: only one side of it is visible from here. Returns the number filed.
    """
    cards = []
    for b in RecurringBill.query.filter_by(user_id=user_id, active=True, frequency='monthly').all():
        d = Debt.query.filter_by(id=b.linked_debt_id, user_id=user_id,
                                 type='credit_card').first() if b.linked_debt_id else None
        day = b.due_day or (b.next_due_date.day if b.next_due_date else None)
        if not d or not day or _debt_is_bank_reported(user_id, d.id):
            continue
        usual = [float(v) for v in (b.amount, d.min_payment) if v and float(v) > 0]
        cards.append((d.id, day, b.from_account_id,
                      min(usual or [0.0]) * household_budget.BILL_AMOUNT_LOW,
                      {recurring_detector.merchant_key(x)
                       for x in (b.payee, b.name, d.name, d.lender)} - {''}))
    if not cards:
        return 0

    def _due_near(posted, day):
        for n in (-1, 0, 1):
            first = _add_month(date(posted.year, posted.month, 1), n)
            due = first.replace(day=min(day, (_add_month(first, 1) - timedelta(days=1)).day))
            if -CARD_PAYMENT_EARLY_DAYS <= (posted - due).days <= CARD_PAYMENT_LATE_DAYS:
                return due
        return None

    paid = {(did, _due_near(t.posted_at, day)) for did, day, _a, _f, _n in cards
            for t in SpendTransaction.query.filter_by(user_id=user_id, to_debt_id=did,
                                                      category='transfer').all()}
    q = SpendTransaction.query.filter(
        SpendTransaction.user_id == user_id,
        SpendTransaction.plaid_account_id.isnot(None),
        SpendTransaction.paired_deposit_id.is_(None),
        SpendTransaction.to_account_id.is_(None),
        SpendTransaction.debt_id.is_(None),
        SpendTransaction.category_locked.isnot(True),
        SpendTransaction.amount > 0)
    if since:
        q = q.filter(SpendTransaction.posted_at >= since)
    best = {}
    for t in q.all():
        key = recurring_detector.merchant_key(t.merchant or t.description or '')
        hits = []
        for did, day, from_account, floor, names in cards:
            due = _due_near(t.posted_at, day)
            if (key in names and due and float(t.amount) >= floor
                    and t.to_debt_id in (None, did)
                    and from_account in (None, t.account_id)):
                hits.append((did, due))
        if len(hits) != 1 or hits[0] in paid:
            continue
        rank = (abs((t.posted_at - hits[0][1]).days), t.id)
        if hits[0] not in best or rank < best[hits[0]][0]:
            best[hits[0]] = (rank, t)
    for (did, _due), (_rank, t) in best.items():
        _apply_transfer_to(t, 'debt:%d' % did)
    return len(best)


# Kinds that count toward neither income nor spending. A deposit sitting in one of these
# is money the books are treating as though it never arrived.
UNCOUNTED_DEPOSIT_KINDS = ('transfer_in', 'unknown')


# How far apart a hand entry and the bank's record of the same money may be dated and still
# be offered as a match without being asked. A cheque clears days after it is written down.
ARRIVAL_MATCH_DAYS = 7
_PAYER = re.compile(r'\bpayment from\s+(.+)', re.I)
_PAYER_NOISE = {'payment', 'from', 'deposit', 'online', 'transfer', 'mobile', 'check', 'chk',
                'sav', 'transaction', 'the', 'and', 'zelle', 'venmo', 'paypal'}


def _name_words(*texts):
    words = re.findall(r'[^\W\d_]{3,}', ' '.join(t or '' for t in texts).lower())
    return set(words) - _PAYER_NOISE


def _recorded_income(user_id, keep=None):
    """Income written down by hand that no bank deposit has been matched to.

    Hand-entered deposits and logged payments are two tables and one question: is this
    money already on the books? `keep` is a deposit whose own match stays in the list, so
    it can be shown as the one chosen.
    """
    tied = PlaidDeposit.query.filter(
        PlaidDeposit.user_id == user_id,
        db.or_(PlaidDeposit.settles_deposit_id.isnot(None),
               PlaidDeposit.income_event_id.isnot(None)))
    if keep is not None:
        tied = tied.filter(PlaidDeposit.id != keep.id)
    tied = tied.all()
    taken, paid = {d.settles_deposit_id for d in tied}, {d.income_event_id for d in tied}
    sources = {s.id: s.name for s in IncomeSource.query.filter(
        _visible(IncomeSource, user_id)).all()}
    hand = PlaidDeposit.query.filter(
        PlaidDeposit.user_id == user_id, PlaidDeposit.kind == 'income',
        db.or_(PlaidDeposit.source == 'manual', PlaidDeposit.external_id.startswith(
            PlaidDeposit.MANUAL_DEPOSIT_PREFIX))).all()
    out = [{'tie': 'deposit:%d' % m.id, 'date': m.posted_at,
            'amount': round(float(m.amount or 0), 2), 'description': m.description,
            'who': m.merchant, 'source': sources.get(m.income_source_id)}
           for m in hand if m.id not in taken]
    return out + [{'tie': 'event:%d' % e.id, 'date': e.date,
                   'amount': round(float(e.gross_amount or 0), 2), 'description': e.description,
                   'who': None, 'source': sources.get(e.income_source_id)}
                  for e in IncomeEvent.query.filter_by(user_id=user_id).all() if e.id not in paid]


def _match_out(r):
    return {**r, 'date': r['date'].isoformat()}


def _suggest_matches(deposits, recorded):
    """{deposit id: the hand entry it almost certainly is}. Suggestions, never applied here.

    The same amount to the cent within a week, one entry per deposit. A name in common
    comes first and then the nearest date, because a regular customer pays the same $4.50
    every time. Where the bank names the payer and the entry names somebody else it is not
    offered: two people buying a dozen eggs the same week are two sales. Nor is it when two
    entries fit equally well and belong to different income.
    """
    ranked = {}
    for d in deposits:
        told = _PAYER.search(d.description or '')
        payer = _name_words(told.group(1) if told else d.merchant)
        words = _name_words(d.description, d.merchant)
        for r in recorded:
            days = abs((r['date'] - d.posted_at).days)
            if days > ARRIVAL_MATCH_DAYS or r['amount'] != round(float(d.amount or 0), 2):
                continue
            named = bool(words & _name_words(r['who'], r['description']))
            if payer and _name_words(r['who']) and not named:
                continue
            ranked.setdefault(d.id, []).append(((not named, days), r))
    out, taken, unsure = {}, set(), set()
    for rank, _day, did, _tie, r in sorted(
            ((rank, r['date'], did, r['tie'], r) for did, rs in ranked.items()
             for rank, r in rs), key=lambda x: x[:4]):
        if did in out or did in unsure or r['tie'] in taken:
            continue
        if len({o['source'] for k, o in ranked[did]
                if k == rank and o['tie'] not in taken}) > 1:
            unsure.add(did)
            continue
        out[did] = r
        taken.add(r['tie'])
    return out


def _unpaired_arrivals(user_id, start=None, end=None, limit=50):
    """Money that arrived from outside and is being counted as nothing.

    A transfer_in whose other half was never found is not a transfer between the owner's
    own accounts -- there is no other half to find. It is income, a drawdown from a
    brokerage, a reimbursement or a gift, and nothing in the data says which. On real data
    nine of these totalled $11,997.68: a brokerage withdrawal, two mobile cheque deposits.
    Left classified as transfers they count toward neither income nor spending, which is
    the exact mirror of the bug that counted internal moves as spending -- one side of a
    movement recorded, the other side not.

    So they are surfaced for a decision instead of guessed at. By the time a deposit
    appears here _pair_transfers has already looked for its other half and failed, and
    attributing it to an income source (or recording the matching outflow) resolves it.
    Deposits already tied to an income source are not listed: that decision is made.
    """
    q = PlaidDeposit.query.filter(
        PlaidDeposit.user_id == user_id,
        PlaidDeposit.kind.in_(UNCOUNTED_DEPOSIT_KINDS),
        PlaidDeposit.income_source_id.is_(None),
        PlaidDeposit.income_event_id.is_(None),
        PlaidDeposit.settles_deposit_id.is_(None))
    if start is not None:
        q = q.filter(PlaidDeposit.posted_at >= start)
    if end is not None:
        q = q.filter(PlaidDeposit.posted_at <= end)
    claimed = {pid for (pid,) in db.session.query(SpendTransaction.paired_deposit_id).filter(
        SpendTransaction.user_id == user_id,
        SpendTransaction.paired_deposit_id.isnot(None)).all()}
    rows = [d for d in q.order_by(PlaidDeposit.posted_at.desc()).all()
            if d.id not in claimed]
    names = {a.account_id: a.display_name()
             for a in PlaidAccount.query.filter_by(user_id=user_id).all()}
    likely = _suggest_matches(rows, _recorded_income(user_id)) if rows else {}
    out = []
    for d in rows[:limit]:
        r = d.to_dict()
        r['account_name'] = names.get(d.plaid_account_id)
        # Most of these are money already entered by hand. See _suggest_matches.
        r['match'] = _match_out(likely[d.id]) if d.id in likely else None
        out.append(r)
    return {
        'arrivals': out,
        # The count and total cover every row, not just the ones listed, so a truncated
        # list never understates what is waiting.
        'count': len(rows),
        'total': round(sum(float(d.amount or 0) for d in rows), 2),
        'truncated': len(rows) > len(out),
    }


def _attribute_linked_transactions(user_id, only_account=None):
    """Point imported transactions at the record their bank account is linked to.

    Every Plaid transaction already carries the account it came from, and every PlaidAccount
    already knows what the user linked it to. Nothing joined the two, so the ledger showed a
    blank "from" on 243 of 244 rows — and for the 165 on credit cards there was no field
    that could have held the answer, since account_id points at bank accounts and a card is
    a Debt.

    Idempotent, and safe to run after any link change: unlinking clears the attribution
    rather than leaving rows pointing at a record that no longer claims them.
    """
    q = PlaidAccount.query.filter_by(user_id=user_id)
    if only_account is not None:
        q = q.filter(PlaidAccount.id == only_account)
    touched = 0
    for pa in q.all():
        rows = SpendTransaction.query.filter_by(user_id=user_id,
                                                plaid_account_id=pa.account_id)
        acct = pa.linked_account_id
        debt = pa.linked_debt_id
        for row in rows:
            if row.account_id != acct or row.debt_id != debt:
                row.account_id = acct
                row.debt_id = debt
                touched += 1
    return touched


def _account_books(user_id):
    """Plaid account_id -> the book of the record that account is linked to.

    The book on a card or bank account is where the user says whose money it is, and the
    sync never read it. Every row arrived unfiled, shown as "Personal (default)" and
    counted in no book's figures, so the household filed every new row by hand, week after
    week, into the book its own card already named.

    Only a linked Debt or FinanceAccount has a book. A portfolio does not, and an unlinked
    account has nothing to inherit, so those rows still arrive unfiled -- which is honest,
    since nobody has said where they go.
    """
    visible = {e.id for e in _visible_entities(user_id).all()}
    debts = {d.id: d.entity_id for d in Debt.query.filter(_visible(Debt, user_id)).all()}
    accts = {a.id: a.entity_id for a in
             FinanceAccount.query.filter(_visible(FinanceAccount, user_id)).all()}
    out = {}
    for pa in PlaidAccount.query.filter_by(user_id=user_id).all():
        bid = (debts.get(pa.linked_debt_id) if pa.linked_debt_id
               else accts.get(pa.linked_account_id) if pa.linked_account_id else None)
        if bid and bid in visible:
            out[pa.account_id] = bid
    return out


def _arrival_book(user_id, txn, acct_books):
    """The book a NEW spend row from Plaid starts in.

    A pending charge's own book wins over the account's. Plaid posts a pending
    transaction under a NEW transaction_id and retires the pending one, so a row the
    user had moved to the farm came back as a fresh row in the card's book and the
    filing was silently undone. Plaid names the row it replaces in
    pending_transaction_id, and the retirement is processed after this, so the
    pending row is still there to read.
    """
    pid = txn.get('pending_transaction_id')
    if pid:
        twin = SpendTransaction.query.filter_by(user_id=user_id,
                                                external_id='plaid:%s' % pid).first()
        if twin and twin.entity_id:
            return twin.entity_id
    return acct_books.get(txn.get('account_id'))


def _sync_plaid_accounts(item, client=None, token=None, track_new=True, created=None):
    """Fetch the accounts inside a connected institution and upsert them.

    /accounts/get was already on the client and had never been called, so a connection knew
    its institution and nothing about what was in it. Balances come back on the same call,
    which is what makes a linked record self-updating instead of a figure typed in once.

    An account seen for the FIRST time is given a record of its own when nothing could
    already be it (_track_new_plaid_account); anything started is appended to `created`.
    `track_new=False` is for adoption, which syncs the replacement's accounts and only THEN
    carries the old links across -- starting records in between would duplicate every one.
    """
    import plaid_client as pc
    client = client or _plaid()
    token = token or pc.decrypt_token(item.access_token_enc)
    seen = 0
    for acct in (client.accounts_get(token) or {}).get('accounts', []):
        aid = acct.get('account_id')
        if not aid:
            continue
        row = PlaidAccount.query.filter_by(user_id=item.user_id, account_id=aid).first()
        is_new = row is None
        if is_new:
            row = PlaidAccount(user_id=item.user_id, item_id=item.id, account_id=aid)
            db.session.add(row)
        bal = acct.get('balances') or {}
        row.item_id = item.id
        row.name = (acct.get('name') or None)
        row.official_name = (acct.get('official_name') or None)
        row.mask = (acct.get('mask') or None)
        row.type = (acct.get('type') or None)
        row.subtype = (acct.get('subtype') or None)
        row.current_balance = bal.get('current')
        row.available_balance = bal.get('available')
        row.credit_limit = bal.get('limit')
        row.currency = (bal.get('iso_currency_code') or None)
        row.last_refreshed_at = datetime.utcnow()
        _apply_plaid_balance(row)
        if is_new and track_new:
            db.session.flush()
            made = _track_new_plaid_account(row, item.institution_name)
            if made and created is not None:
                created.append(made)
        seen += 1
    return seen


def _portfolio_value(acct):
    """Cash plus holdings at the best price available.

    Mirrors the outlook's own calculation, including its fallback to cost basis: a holding
    with no live quote (a 401k tracked as one lump) would otherwise be valued at zero and
    make the account look far smaller than it is.
    """
    total = float(acct.cash_balance or 0)
    for h in Portfolio.query.filter_by(user_id=acct.user_id, account_id=acct.id).all():
        px = float(h.current_price) if h.current_price else float(h.average_cost or 0)
        total += float(h.quantity or 0) * px
    return round(total, 2)


def _plaid_link_health(user_id):
    """Two things about linked accounts that are only visible by looking across them.

    Returns (collisions, portfolio gaps). A collision is two bank accounts writing to one
    record; a gap is the difference between what a broker says an account is worth and what
    the tracked positions add up to. Neither shows up on any single account's own row.
    """
    rows = PlaidAccount.query.filter_by(user_id=user_id).all()
    seen, gaps = {}, []
    for pa in rows:
        for f in ('linked_account_id', 'linked_debt_id', 'linked_portfolio_id'):
            rid = getattr(pa, f)
            if rid:
                seen.setdefault((f, rid), []).append(pa.display_name())
        if pa.linked_portfolio_id and pa.current_balance is not None:
            acct = PortfolioAccount.query.filter_by(id=pa.linked_portfolio_id,
                                                    user_id=user_id).first()
            if acct:
                tracked = _portfolio_value(acct)
                var = round(float(pa.current_balance) - tracked, 2)
                # Cents of drift are quotes moving, not a missing holding.
                if abs(var) >= 25:
                    gaps.append({'id': acct.id, 'name': acct.name, 'tracked': tracked,
                                 'bank': round(float(pa.current_balance), 2),
                                 'variance': var})
    # Several accounts on one record is a ROLL-UP, not a conflict: vaults, sub-accounts and
    # an authorised user's card all legitimately land in one place. Reported so the total is
    # explicable, not warned about.
    rollups = [{'field': f, 'id': i, 'accounts': names}
               for (f, i), names in seen.items() if len(names) > 1]
    return rollups, gaps


def _apply_plaid_balance(pa):
    """Push the bank's figures onto whatever record this account is linked to.

    The balance written is the SUM of every connected account pointing at that record, not
    this one's alone. Several bank accounts legitimately roll up into one: SoFi "Vaults" are
    separate accounts to Plaid — distinct numbers, distinct balances — but one savings pot to
    the person holding them, and a credit card with an authorised user works the same way.

    This was last-write-wins for a while, which is strictly wrong for that case: three vaults
    linked to one record left it holding whichever balance synced last ($14.67 of a real
    $151.49) and silently discarded the other two.

    Only the figures the bank is authoritative for. Name, category and APR stay the user's —
    Plaid does not know what they call it and is often wrong about the rate.

    A portfolio account is deliberately absent: its value is holdings times price, and
    writing one balance over that would destroy the position detail the module exists for.
    It is compared instead — see _plaid_link_health.
    """
    if pa.linked_debt_id:
        d = Debt.query.filter_by(id=pa.linked_debt_id, user_id=pa.user_id).first()
        if not d:
            return
        siblings = PlaidAccount.query.filter_by(user_id=pa.user_id,
                                                linked_debt_id=pa.linked_debt_id).all()
        total = _sum_balances(siblings)
        if total is not None:
            d.balance = total
        limit = sum(float(x.credit_limit) for x in siblings if x.credit_limit is not None)
        if limit > 0:
            d.credit_limit = round(limit, 2)
    elif pa.linked_account_id:
        a = FinanceAccount.query.filter_by(id=pa.linked_account_id,
                                           user_id=pa.user_id).first()
        if not a:
            return
        total = _sum_balances(PlaidAccount.query.filter_by(
            user_id=pa.user_id, linked_account_id=pa.linked_account_id).all())
        if total is not None:
            a.balance = total


def _sum_balances(accounts):
    """Total of the accounts that actually reported one, or None if none did.

    None rather than 0.0 on purpose: a bank that returned no balance must not be allowed to
    zero a record that holds real money.
    """
    known = [float(x.current_balance) for x in accounts if x.current_balance is not None]
    return round(sum(known), 2) if known else None


def _suggest_link(pa, debts, accounts):
    """Best guess at the record this account already corresponds to, or nothing.

    Deliberately conservative, because the first version was not and it showed: matching on
    any shared word longer than three characters made "CREDIT CARD ...8547" suggest a
    "Citi Card" that was a different card with a different balance, on the strength of the
    word "card" alone. Linking that would have silently overwritten a real figure.

    So a suggestion now needs either the last four digits (unambiguous when present) or a
    name that genuinely contains the other. A generic name Plaid often returns for cards --
    "CREDIT CARD" -- deliberately matches nothing, and a tie between equally good candidates
    is reported as no suggestion rather than an arbitrary winner: several accounts may
    legitimately be called "Sofi", and picking one of them is worse than picking none.
    """
    def norm(x):
        return ''.join(ch for ch in (x or '').lower() if ch.isalnum())

    pool = debts if pa.is_debt() else accounts
    if not pool:
        return None, 0

    # The mask is the only thing that distinguishes two cards from the same issuer, so it
    # outranks everything when the user put it in the record's name.
    if pa.mask:
        masked = [r for r in pool if pa.mask in (r.name or '')]
        if len(masked) == 1:
            return masked[0].id, 3

    names = [n for n in (norm(pa.name), norm(pa.official_name)) if n]
    # Names Plaid hands back for a generic card carry no information about WHICH card.
    if all(n in ('creditcard', 'card', 'checking', 'savings', 'account') for n in names):
        return None, 0

    scored = []
    for rec in pool:
        rn = norm(rec.name)
        if not rn or len(rn) < 3:
            continue
        best = 0
        for n in names:
            if rn == n:
                best = max(best, 3)
            elif len(rn) >= 4 and (rn in n or n in rn):
                best = max(best, 2)
        if best:
            scored.append((best, rec))
    if not scored:
        return None, 0
    top = max(s for s, _ in scored)
    tied = [r for s, r in scored if s == top]
    # Ambiguous is not a suggestion. Five SoFi accounts against one record named "Sofi" is
    # exactly this case, and offering any single one of them would be a coin flip.
    if len(tied) != 1:
        return None, 0
    return tied[0].id, top


# Plaid loan subtypes -> Debt.type. Anything unlisted is 'other': a wrong type (a car loan
# filed as a mortgage) misleads the payoff and secured-debt math, and 'other' does not.
_PLAID_LOAN_TYPES = {'mortgage': 'mortgage', 'home equity': 'home_equity', 'auto': 'auto',
                     'student': 'student', 'consumer': 'personal', 'personal': 'personal'}
_SECURED_DEBT_TYPES = ('mortgage', 'home_equity', 'heloc', 'auto')
# Plaid depository subtypes -> FinanceAccount.type.
_PLAID_CASH_TYPES = {'checking': 'checking', 'savings': 'savings', 'money market': 'savings',
                     'cd': 'savings', 'cash management': 'savings', 'hsa': 'savings'}


def _new_record_kind(pa):
    """'debt' or 'account' -- the record a bank account would feed -- or None.

    None for an investment account on purpose: its record is a portfolio of holdings, and a
    single balance cannot start one. Those are linked by hand, as before.
    """
    if pa.is_debt():
        return 'debt'
    if (pa.type or '') == 'depository':
        return 'account'
    return None


def _same_institution(a, b):
    """'Citibank' and 'Citibank Online' are one bank; 'Paypal' and 'Synchrony' are not."""
    def norm(x):
        return ''.join(ch for ch in (x or '').lower() if ch.isalnum())
    a, b = norm(a), norm(b)
    return bool(a and b and (a in b or b in a))


def _record_of(pa):
    if pa.linked_debt_id:
        return Debt.query.filter_by(id=pa.linked_debt_id, user_id=pa.user_id).first()
    if pa.linked_account_id:
        return FinanceAccount.query.filter_by(id=pa.linked_account_id, user_id=pa.user_id).first()
    return None


def _plausible_existing_record(pa, institution):
    """A record that may already BE this account, or None.

    This is why bank accounts were never turned into records automatically: people type
    their cards in before connecting the bank, and a second record for the same card counts
    its balance twice. _suggest_link catches a record whose NAME matches; this catches the
    one whose name gives no clue -- "Home Depot Card" for Citi's "The Home Depot Credit
    Card" -- by asking whether anything rules it out.

    Only hard evidence rules a record out: a different credit limit (two cards with
    different limits are two cards) or a lender naming a different institution. Lacking
    either, it might be this account, and one click to add a record costs far less than a
    duplicate quietly inflating the debt total.

    Two more cases, from siblings in the same connection:
      - one with the same name already linked is a reissued card or a re-reported account;
      - for cash, one of the same subtype already linked is the SoFi Vaults case, where
        separate bank accounts are one pot and roll up into a single record.
    """
    uid = pa.user_id
    kind = _new_record_kind(pa)
    siblings = PlaidAccount.query.filter(PlaidAccount.user_id == uid,
                                         PlaidAccount.item_id == pa.item_id,
                                         PlaidAccount.id != pa.id).all()
    me = {(pa.official_name or '').lower(), (pa.name or '').lower()} - {''}
    for s in siblings:
        rec = _record_of(s)
        if rec is None:
            continue
        if me & ({(s.official_name or '').lower(), (s.name or '').lower()} - {''}):
            return rec
        if kind == 'account' and isinstance(rec, FinanceAccount) and \
                (s.subtype or '').lower() == (pa.subtype or '').lower():
            return rec

    every = PlaidAccount.query.filter_by(user_id=uid).all()
    if kind == 'debt':
        taken = {x.linked_debt_id for x in every if x.linked_debt_id}
        for d in Debt.query.filter_by(user_id=uid).all():
            if d.id in taken or pa.is_credit() != ((d.type or '') == 'credit_card'):
                continue
            if pa.credit_limit is not None and d.credit_limit:
                if abs(float(d.credit_limit) - float(pa.credit_limit)) > 1:
                    continue
                return d            # the same limit is the strongest clue there is
            if d.lender and institution and not _same_institution(d.lender, institution):
                continue
            return d
    elif kind == 'account':
        taken = {x.linked_account_id for x in every if x.linked_account_id}
        # A FinanceAccount records no bank, so any unlinked cash account might be this one.
        for a in FinanceAccount.query.filter_by(user_id=uid).all():
            if a.id not in taken and (a.type or '') in ('checking', 'savings', 'cash'):
                return a
    return None


def _book_from_siblings(pa):
    """The book this connection's other records are in, when they agree on one.

    A new Citi card on a login whose other Citi card is in the household book belongs there
    too, far more often than not. Disagreement, or nothing linked yet, leaves it unfiled --
    which is honest, since nobody has said.
    """
    books = set()
    for s in PlaidAccount.query.filter(PlaidAccount.user_id == pa.user_id,
                                       PlaidAccount.item_id == pa.item_id,
                                       PlaidAccount.id != pa.id).all():
        rec = _record_of(s)
        if rec is not None:
            books.add(rec.entity_id)
    return books.pop() if len(books) == 1 else None


def _start_record_for(pa, institution=None):
    """Create the Debt or FinanceAccount this bank account feeds, link it, and fill it in.

    The figures come from the bank exactly as a hand link would set them -- balance, and
    for a card the limit -- through _apply_plaid_balance. The APR is not in the account data
    and starts at 0 with no as-of date, which marks it as never stated; the issuer's own
    rate arrives on the same sync where liabilities is enabled (_sync_plaid_liabilities).
    """
    kind = _new_record_kind(pa)
    if kind is None:
        return None
    base = re.sub(u'[®™℠]', '', pa.official_name or pa.name or 'Account')
    base = ' '.join(base.split()) or 'Account'
    # The last four is the only thing that tells two cards from one issuer apart, and it
    # also lets _suggest_link find this record again should the link ever be cleared.
    name = ('%s ...%s' % (base, pa.mask) if pa.mask and pa.mask not in base else base)[:120]
    note = ('Added automatically on %s, when %s first reported this account.'
            % (date.today().isoformat(), institution or 'the bank connection'))
    book = _book_from_siblings(pa)
    if kind == 'debt':
        dtype = ('credit_card' if pa.is_credit()
                 else _PLAID_LOAN_TYPES.get((pa.subtype or '').lower(), 'other'))
        rec = Debt(user_id=pa.user_id, entity_id=book, name=name, type=dtype,
                   lender=(institution or None), balance=0, apr=0, min_payment=0,
                   secured=dtype in _SECURED_DEBT_TYPES, notes=note)
        db.session.add(rec)
        db.session.flush()
        pa.linked_debt_id, pa.linked_account_id, pa.linked_portfolio_id = rec.id, None, None
    else:
        rec = FinanceAccount(user_id=pa.user_id, entity_id=book, name=name,
                             type=_PLAID_CASH_TYPES.get((pa.subtype or '').lower(), 'cash'),
                             balance=0, notes=note)
        db.session.add(rec)
        db.session.flush()
        pa.linked_account_id, pa.linked_debt_id, pa.linked_portfolio_id = rec.id, None, None
    _apply_plaid_balance(pa)
    logger.info('plaid: started %s %s (%s) for new account %s', kind, rec.id, rec.name,
                pa.display_name())
    return {'kind': kind, 'id': rec.id, 'name': rec.name, 'account': pa.display_name()}


def _track_new_plaid_account(pa, institution=None):
    """Give an account the bank has just reported for the first time a record of its own.

    Before this, a new card arrived as a row in "Accounts in these connections" and went no
    further: no debt, no utilization, no payoff, until someone noticed and typed the same
    card in a second time. A new account with nothing that could already be it is now
    started automatically. Anything that MIGHT already exist -- a matching name, a
    hand-entered card nothing rules out -- is left unlinked with its suggestion, because
    linking or duplicating on a guess is how a real balance gets overwritten or doubled.
    """
    if pa.linked_debt_id or pa.linked_account_id or pa.linked_portfolio_id:
        return None
    if _new_record_kind(pa) is None:
        return None
    uid = pa.user_id
    sid, _ = _suggest_link(pa, Debt.query.filter_by(user_id=uid).all(),
                           FinanceAccount.query.filter_by(user_id=uid).all())
    if sid:
        return None
    if _plausible_existing_record(pa, institution) is not None:
        return None
    return _start_record_for(pa, institution)


# The most rows one request may touch. Enrich is the only Plaid call billed per
# transaction, so the row count IS the bill: at $2.00/1000 this caps a single call at
# $1.00. A cap rather than a warning, because the failure mode is a loop over a ledger
# that quietly spends real money.
ENRICH_HARD_CAP = 500
ENRICH_DEFAULT_LIMIT = 100


def _enrich_account_type(txn, accounts):
    """Plaid wants 'depository' or 'credit' for the whole request.

    Everything this app imports by CSV or types in by hand comes off a bank account --
    card spending arrives through /transactions/sync and is excluded from enrichment
    anyway, because it already carries a category we have paid for once. So depository is
    the answer unless an account says otherwise, and the lookup exists so that stays true
    if it ever stops being true.
    """
    a = accounts.get(txn.account_id)
    return 'credit' if (a and (a.type or '').lower() in ('credit', 'credit_card')) else 'depository'


def _enrich_candidates(user_id, limit):
    """Rows worth paying to classify: unfiled, and not already carrying a Plaid category.

    source == 'plaid' is excluded on purpose. Those rows arrived with a
    personal_finance_category included in the per-item subscription, and enriching them
    would be buying the same answer a second time.

    Only 'other' and blank are candidates. A row filed anywhere else is somebody's
    decision -- possibly a hand correction -- and this is not the place to overrule it.
    """
    q = SpendTransaction.query.filter(
        SpendTransaction.user_id == user_id,
        db.or_(SpendTransaction.source.is_(None), SpendTransaction.source != 'plaid'),
        db.or_(SpendTransaction.category.is_(None),
               SpendTransaction.category == '',
               SpendTransaction.category == 'other'))
    return q.order_by(SpendTransaction.posted_at.desc()).limit(limit).all()


@app.route('/api/finance/spend/enrich', methods=['POST'])
@require_api_auth
def finance_enrich_spend():
    """Classify unfiled CSV / manual rows through Plaid's enrich endpoint.

    DRY RUN BY DEFAULT, and the dry run never calls Plaid, so asking what this would cost
    is free. `apply: true` is what spends money, and only when PLAID_ENRICH_ENABLED is
    set -- two separate gates, because this is the one endpoint in the app where a loop
    and a typo produce an invoice.

    The response always names the price before and after. Returns the per-row diff rather
    than a count: a bulk recategorisation nobody can inspect is how you lose track of
    which figures moved and why.
    """
    import plaid_client as pc
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json(silent=True) or {}
    # `or` would turn an explicit 0 into the default, which on an endpoint that spends
    # money means a caller asking for nothing gets charged for a hundred rows. A limit
    # the caller actually supplied is never raised -- only clamped down.
    raw = d.get('limit')
    if raw is None or raw == '':
        limit = ENRICH_DEFAULT_LIMIT
    else:
        try:
            limit = int(raw)
        except (TypeError, ValueError):
            return jsonify({'error': 'limit must be a number'}), 400
    limit = max(1, min(limit, ENRICH_HARD_CAP))
    rows = _enrich_candidates(uid, limit)
    cost = pc.enrich_cost(len(rows))

    if not d.get('apply'):
        return jsonify({
            'dry_run': True, 'candidates': len(rows), 'limit': limit,
            'hard_cap': ENRICH_HARD_CAP, 'estimated_cost': cost,
            'rate': '$%.2f per 1000 transactions' % (pc.ENRICH_COST_PER_TXN * 1000),
            'enabled': bool(getattr(Config, 'PLAID_ENRICH_ENABLED', False)),
            'sample': [{'id': t.id, 'posted_at': t.posted_at.isoformat() if t.posted_at else None,
                        'description': t.description, 'amount': float(t.amount or 0),
                        'category': t.category} for t in rows[:10]],
        })

    if not getattr(Config, 'PLAID_ENRICH_ENABLED', False):
        return jsonify({'error': 'Enrichment is billed per transaction and is turned off. '
                                 'Set PLAID_ENRICH_ENABLED=true to allow it.',
                        'candidates': len(rows), 'estimated_cost': cost}), 403
    if not rows:
        return jsonify({'applied': 0, 'spent': 0.0, 'changes': []})

    accounts = {a.id: a for a in FinanceAccount.query.filter_by(user_id=uid).all()}
    groups = {}
    for t in rows:
        groups.setdefault(_enrich_account_type(t, accounts), []).append(t)

    client = _plaid()
    changes, billed = [], 0
    for account_type, batch_rows in groups.items():
        for i in range(0, len(batch_rows), pc.ENRICH_BATCH):
            chunk = batch_rows[i:i + pc.ENRICH_BATCH]
            payload = pc.enrich_request(
                [{'id': t.id, 'description': t.description, 'amount': float(t.amount or 0)}
                 for t in chunk], account_type=account_type)
            try:
                got = pc.enrichment_rows(client.transactions_enrich(
                    payload['transactions'], account_type=account_type))
            except pc.PlaidError as e:
                # Stop rather than press on: every further chunk is more money for the
                # same failure, and what has already been applied is committed below.
                logger.warning('enrich: stopped after %d rows: %s', billed, e)
                db.session.commit()
                return jsonify({'applied': len(changes), 'spent': pc.enrich_cost(billed),
                                'changes': changes, 'error': str(e), 'code': e.code}), 502
            billed += len(chunk)
            for t in chunk:
                hit = got.get(str(t.id))
                if not hit or hit['category'] == t.category:
                    continue
                changes.append({'id': t.id, 'description': t.description,
                                'amount': float(t.amount or 0),
                                'from': t.category, 'to': hit['category'],
                                'merchant': hit['merchant'],
                                'pfc': hit['pfc_detailed'] or hit['pfc_primary']})
                t.category = hit['category']
                # Only when empty. A merchant the user typed is better than a guess.
                if hit['merchant'] and not (t.merchant or '').strip():
                    t.merchant = hit['merchant'][:120]
    db.session.commit()
    return jsonify({'applied': len(changes), 'billed_rows': billed,
                    'spent': pc.enrich_cost(billed), 'unresolved': billed - len(changes),
                    'changes': changes})


def _plaid_dupe_candidates(user_id, account_ids=None, tol_days=4):
    """Rows that look like the same transaction imported twice. READ ONLY.

    Needed because dedupe cannot see this class of duplicate at all: it keys on
    external_id = plaid:<transaction_id>, and **Plaid's transaction ids are per Item**, so
    the same purchase arriving on a replacement connection carries a different id. A
    relink therefore re-imports history that is already there, silently.

    Matching is on account + amount within a few days, NOT on date and description. Both
    of those shift between connections: the same payment posted a day apart, and the
    description differed only in the separator -- 'To Checking - 0852' against
    'To Checking • 0852'. A strict comparison called 9 of 48 rows unique when every one
    was a duplicate.

    Deliberately reports rather than deletes. The rule is good enough to point a human at
    a list and far too loose to act on alone: two genuinely separate charges of the same
    amount, on the same account, days apart, are perfectly ordinary.
    """
    q = SpendTransaction.query.filter(SpendTransaction.user_id == user_id,
                                      SpendTransaction.plaid_account_id.isnot(None))
    if account_ids:
        q = q.filter(SpendTransaction.plaid_account_id.in_(list(account_ids)))
    rows = q.order_by(SpendTransaction.posted_at, SpendTransaction.id).all()
    by_acct = {}
    for t in rows:
        by_acct.setdefault(t.plaid_account_id, []).append(t)
    pairs, taken = [], set()
    for group in by_acct.values():
        for i, a in enumerate(group):
            if a.id in taken:
                continue
            for b in group[i + 1:]:
                if b.id in taken or not a.posted_at or not b.posted_at:
                    continue
                if round(float(a.amount or 0), 2) != round(float(b.amount or 0), 2):
                    continue
                if abs((b.posted_at - a.posted_at).days) > tol_days:
                    continue
                taken.add(a.id)
                taken.add(b.id)
                # Oldest first: it is the one carrying any hand-categorisation.
                pairs.append({'keep': {'id': a.id, 'posted_at': a.posted_at.isoformat(),
                                       'description': a.description,
                                       'category': a.category},
                              'duplicate': {'id': b.id,
                                            'posted_at': b.posted_at.isoformat(),
                                            'description': b.description,
                                            'category': b.category},
                              'amount': round(float(a.amount or 0), 2)})
                break
    return pairs


def _adopt_plaid_item(new_item, old_item, client=None, token=None):
    """Move an institution's records from a replaced connection onto its replacement.

    A dead Item cannot be repaired in update mode, so the only way back is a new
    connection -- and a new connection knows nothing about which record each account feeds
    or which transactions came from it. Without this the user re-links seven accounts by
    hand, and until they do, balances are fed by nothing while the old rows point at
    accounts that no longer exist.

    Accounts are matched on mask AND subtype, not mask alone. A mask is four digits and
    collisions are entirely possible; subtype separates an IRA from a brokerage at the
    same institution. A mask that matches more than one candidate is left alone and
    reported rather than guessed at -- a wrong link makes one account report another's
    balance, which is worse than no link.

    Transactions follow their account. That part is deterministic: it is an id swap, not a
    judgement. Duplicate ROWS are a separate problem and are only counted here, never
    deleted -- see _plaid_dupe_candidates.
    """
    uid = new_item.user_id
    report = {'from_item': old_item.id, 'institution': old_item.institution_name,
              'accounts_matched': 0, 'links_carried': 0, 'rows_remapped': 0,
              'deposits_remapped': 0, 'unmatched': [], 'ambiguous': []}
    try:
        # track_new=False: the links are carried over below, so starting fresh records for
        # these accounts first would duplicate every one of them.
        _sync_plaid_accounts(new_item, client=client, token=token, track_new=False)
    except Exception as e:                          # noqa: BLE001
        logger.warning('plaid adopt: account fetch failed for item %s: %s', new_item.id, e)
        report['error'] = 'could not read the new connection\'s accounts'
        return report
    db.session.flush()

    def key(a):
        return ((a.mask or '').strip(), (a.subtype or '').strip().lower())

    old_by_key = {}
    for a in PlaidAccount.query.filter_by(user_id=uid, item_id=old_item.id).all():
        old_by_key.setdefault(key(a), []).append(a)

    for a in PlaidAccount.query.filter_by(user_id=uid, item_id=new_item.id).all():
        cands = old_by_key.get(key(a)) or []
        if len(cands) != 1:
            (report['ambiguous'] if cands else report['unmatched']).append(
                {'name': a.name, 'mask': a.mask, 'subtype': a.subtype})
            continue
        o = cands[0]
        report['accounts_matched'] += 1
        if not (a.linked_account_id or a.linked_debt_id or a.linked_portfolio_id):
            if o.linked_account_id or o.linked_debt_id or o.linked_portfolio_id:
                a.linked_account_id = o.linked_account_id
                a.linked_debt_id = o.linked_debt_id
                a.linked_portfolio_id = o.linked_portfolio_id
                report['links_carried'] += 1
        report['rows_remapped'] += SpendTransaction.query.filter_by(
            user_id=uid, plaid_account_id=o.account_id).update(
            {'plaid_account_id': a.account_id}, synchronize_session=False)
        report['deposits_remapped'] += PlaidDeposit.query.filter_by(
            user_id=uid, plaid_account_id=o.account_id).update(
            {'plaid_account_id': a.account_id}, synchronize_session=False)

    # Mark the replacement. Its first full replay will be handed this same history again
    # under fresh transaction ids, and only this flag lets the sync know that rows dated
    # before what the account already holds are not new -- see _plaid_sync_item.
    new_item.adopted_at = datetime.utcnow()
    # The replaced connection goes, with its accounts. Its token is already dead -- that
    # is why there is a replacement -- so /item/remove would only fail.
    db.session.delete(old_item)
    db.session.flush()
    # Recompute every record the carried links now feed, so no balance is left summing
    # accounts that no longer exist.
    for a in PlaidAccount.query.filter_by(user_id=uid, item_id=new_item.id).all():
        _apply_plaid_balance(a)
    db.session.commit()
    logger.info('plaid adopt: item %s took over %s from item %s '
                '(%s accounts, %s links, %s rows)', new_item.id, report['institution'],
                old_item.id, report['accounts_matched'], report['links_carried'],
                report['rows_remapped'])
    return report


@app.route('/api/plaid/duplicates', methods=['GET'])
@require_api_auth
def plaid_duplicates():
    """Transactions that look imported twice. Read only; deletes nothing.

    Exists because a relink re-imports history under fresh transaction ids, which
    external_id dedupe cannot see. Reporting is the whole feature: the matching rule is
    right for pointing a person at a list and much too loose to act on by itself.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        tol = max(0, min(int(request.args.get('days') or 4), 14))
    except (TypeError, ValueError):
        return jsonify({'error': 'days must be a number'}), 400
    pairs = _plaid_dupe_candidates(uid, tol_days=tol)
    return jsonify({'tolerance_days': tol, 'count': len(pairs),
                    'extra_value': round(sum(p['amount'] for p in pairs), 2),
                    'pairs': pairs})


def _plaid_product_enabled(name):
    """Whether PLAID_PRODUCTS asks for this product.

    Checked before the call rather than after the error, because every product is billed
    per item per month and an item linked without one answers with an error anyway. The
    config is the single place that decides what this install pays for.
    """
    return name in (getattr(Config, 'PLAID_CALLABLE_PRODUCTS', None)
                    or getattr(Config, 'PLAID_PRODUCTS', None) or [])


# Plaid's security.type -> this app's asset_type vocabulary ('stock' is the fallback,
# matching the rest of app.py).
_PLAID_SEC_TYPE = {
    'equity': 'stock', 'etf': 'etf', 'mutual fund': 'etf', 'fixed income': 'stock',
    'cryptocurrency': 'crypto', 'derivative': 'option',
}


def _sync_plaid_liabilities(item, client=None, token=None):
    """Pull issuer-reported APR, minimum payment and due date onto the linked debts.

    _apply_plaid_balance deliberately leaves APR alone, and that was right while
    /accounts/get was the only source: it returns balances and no rate at all, so any APR
    the app held was the user's and guessing at it would have been worse than nothing.
    /liabilities/get is a different kind of source -- the issuer's own number.

    Note what this does with an UNCHANGED rate. A bank confirming today that the rate is
    still 24.490% is a fresh reading, so apr_as_of advances even though apr does not. That
    is the opposite of the API rule, where re-sending the same value deliberately does NOT
    restamp -- a person re-saving a form has not checked anything, whereas the issuer has
    just told us. The roof loan is why the distinction earns its keep: 11.900% was correct
    when it was entered and silently wrong months later, and nothing could see the
    difference between a rate read yesterday and one read in March.

    Returns a count of debts touched. Raises PlaidError for the caller to classify.
    """
    import plaid_client as pc
    client = client or _plaid()
    token = token or pc.decrypt_token(item.access_token_enc)
    today = date.today()
    touched = 0
    for row in pc.liability_rows(client.liabilities_get(token)):
        pa = PlaidAccount.query.filter_by(user_id=item.user_id,
                                          account_id=row['account_id']).first()
        if not pa or not pa.linked_debt_id:
            continue
        d = Debt.query.filter_by(id=pa.linked_debt_id, user_id=item.user_id).first()
        if not d:
            continue
        changed = False
        if row['apr'] is not None:
            if round(float(d.apr or 0), 3) != round(row['apr'], 3):
                logger.info('plaid: %s APR %.3f -> %.3f (%s)', d.name,
                            float(d.apr or 0), row['apr'], row['apr_type'] or 'unspecified')
                d.apr = row['apr']
                changed = True
            # Confirmed as well as corrected: the date moves either way.
            d.apr_as_of = today
            changed = True
        # $0 due on a card that still owes money means this month's bill is already paid,
        # not that the card has stopped asking. Taking it literally dropped a $150 minimum
        # out of the payoff plan the day after the payment cleared.
        paid_for_now = row['min_payment'] == 0 and float(d.balance or 0) > 0
        if (row['min_payment'] is not None and not paid_for_now
                and float(d.min_payment or 0) != row['min_payment']):
            d.min_payment = row['min_payment']
            changed = True
        if changed:
            touched += 1
        # The issuer's due date beats the app's rolling guess. Only a future date is
        # taken: a past one is the LAST due date under another name, and writing it would
        # make RecurringBill._anchor roll it forward into the same date it already had.
        due = _parse_csv_date(row['next_due'] or '')
        if due and due >= today:
            for b in RecurringBill.query.filter_by(user_id=item.user_id,
                                                   linked_debt_id=d.id).all():
                b.next_due_date = due
    return touched


def _sync_plaid_holdings(item, client=None, token=None):
    """Pull positions onto the portfolio accounts the user has linked.

    UPSERT ONLY -- nothing is ever deleted here, and that is deliberate. A Portfolio row
    carries the user's own tags (intent, ipo_lock_until, take_profit_pct, stop_loss_pct)
    which Plaid knows nothing about, so a position Plaid stops reporting is reported as a
    discrepancy rather than removed. A partial response from a flaky institution must not
    be able to delete someone's trading plan.

    Only `account_id`-linked portfolios are touched. An unlinked portfolio (a 401k tracked
    by hand as one lump) is left entirely alone.

    Returns (positions_written, cash_accounts_written, unreported_symbols).
    """
    import plaid_client as pc
    client = client or _plaid()
    token = token or pc.decrypt_token(item.access_token_enc)
    rows, cash = pc.holdings_rows(client.investments_holdings_get(token))

    # Plaid account_id -> the portfolio the user linked it to.
    linked = {a.account_id: a.linked_portfolio_id for a in
              PlaidAccount.query.filter_by(user_id=item.user_id).all()
              if a.linked_portfolio_id}

    wrote = 0
    seen = {}
    for r in rows:
        pid = linked.get(r['account_id'])
        if not pid:
            continue
        seen.setdefault(pid, set()).add(r['symbol'])
        h = Portfolio.query.filter_by(user_id=item.user_id, account_id=pid,
                                      symbol=r['symbol']).first()
        if h is None:
            h = Portfolio(user_id=item.user_id, account_id=pid, symbol=r['symbol'],
                          asset_type=_PLAID_SEC_TYPE.get((r['security_type'] or '').lower(),
                                                         'stock'))
            db.session.add(h)
        h.quantity = r['quantity']
        if r['price'] is not None:
            h.current_price = r['price']
        # Cost basis only when the app has none. A holding bought across several lots has
        # a basis the user may have entered more precisely than the custodian reports it,
        # and overwriting that would quietly restate every gain figure on the page.
        if r['average_cost'] is not None and not h.average_cost:
            h.average_cost = r['average_cost']
        h.last_updated = datetime.utcnow()
        wrote += 1

    cash_wrote = 0
    for aid, amount in cash.items():
        pid = linked.get(aid)
        if not pid:
            continue
        acct = PortfolioAccount.query.filter_by(id=pid, user_id=item.user_id).first()
        if acct:
            acct.cash_balance = amount
            cash_wrote += 1

    # Positions the app holds that this sync did not report back.
    unreported = []
    for pid, symbols in seen.items():
        for h in Portfolio.query.filter_by(user_id=item.user_id, account_id=pid).all():
            if h.symbol not in symbols:
                unreported.append(h.symbol)
    return wrote, cash_wrote, unreported


# How stale a cached capability list may get before it is re-read. Institutions do gain
# products, and a cached False would otherwise keep the app from ever asking again.
INSTITUTION_PRODUCTS_TTL_DAYS = 30


def _refresh_institution_products(item, client=None, force=False):
    """Cache what the institution offers, from the directory.

    Unbilled: /institutions/get_by_id is metadata, creates no Item and fetches no
    transaction, and comes back in 338 bytes when the optional logo blob is left alone.
    Cheap enough to re-read monthly, which matters because institutions gain products and
    a capability cached as absent must not become permanent.

    Never raises. A directory lookup failing is not a reason to abandon a sync; the
    capability simply stays unknown, and unknown means "try the product anyway".
    """
    if not item.institution_id:
        return None
    fresh = (item.institution_products_at and not force and
             (datetime.utcnow() - item.institution_products_at).days
             < INSTITUTION_PRODUCTS_TTL_DAYS)
    if item.institution_products and fresh:
        return item.institution_products
    try:
        client = client or _plaid()
        inst = (client.institution_get(item.institution_id) or {}).get('institution') or {}
        prods = inst.get('products')
        if isinstance(prods, list):
            item.institution_products = prods
            item.institution_products_at = datetime.utcnow()
            if inst.get('name') and not item.institution_name:
                item.institution_name = inst['name'][:160]
    except Exception as e:                          # noqa: BLE001
        logger.info('plaid: institution lookup failed for item %s (%s): %s',
                    item.id, item.institution_id, e)
    return item.institution_products


def _pull_plaid_extras(item, client, token):
    """Liabilities and holdings: optional, and never allowed to break the sync.

    The whole point of this function is that a failure gets reported as the RIGHT kind of
    failure, because three quite different things arrive wearing one error code:

      unsupported  the institution does not offer it, or this Item holds no accounts of
                   that kind. Kraken offers investments and no liabilities. Nothing the
                   user does will change that, so saying "needs attention" every six
                   hours would train them to ignore the word -- and then they would
                   ignore it on the day it meant something.
      consent      the user has not authorised the scope. Theirs to fix, through update
                   mode, and the only one of the three worth surfacing.
      retry        Plaid is still preparing the data. The next run gets it.

    PRODUCTS_NOT_SUPPORTED covers the first two by itself, which is why the institution's
    capability list is consulted to separate them -- Plaid's own documented advice.

    A product the institution is KNOWN not to offer is never called at all. That is the
    difference between a clean skip and an error to be explained away.
    """
    import plaid_client as pc
    out = {'liabilities': 0, 'holdings': 0, 'holdings_cash': 0, 'unreported': [],
           'unsupported': [], 'consent': [], 'retry': [], 'extra_errors': [],
           # Kept so older callers and dashboards do not break; it now means strictly
           # "the user can fix this", which is what `relink` always claimed to mean.
           'relink': []}
    jobs = []
    if _plaid_product_enabled('liabilities'):
        jobs.append(('liabilities', _sync_plaid_liabilities))
    if _plaid_product_enabled('investments'):
        jobs.append(('investments', _sync_plaid_holdings))
    if not jobs:
        return out

    _refresh_institution_products(item, client=client)
    for name, fn in jobs:
        supports = item.supports(name)
        if supports is False:
            out['unsupported'].append({'product': name, 'code': None,
                                       'reason': 'the institution does not offer it'})
            logger.debug('plaid: item %s skipping %s -- institution does not offer it',
                         item.id, name)
            continue
        try:
            r = fn(item, client=client, token=token)
        except pc.PlaidError as e:
            kind = pc.classify_product_error(e.code, supports)
            entry = {'product': name, 'code': e.code}
            if kind == 'consent':
                entry['reason'] = 'the connection was authorised without this product'
                out['consent'].append(entry)
                out['relink'].append(entry)
                logger.info('plaid: item %s needs consent for %s (%s)',
                            item.id, name, e.code)
            elif kind == 'unsupported':
                entry['reason'] = 'not available on this connection'
                out['unsupported'].append(entry)
                logger.debug('plaid: item %s has no %s (%s)', item.id, name, e.code)
            elif kind == 'retry':
                out['retry'].append(entry)
                logger.info('plaid: item %s %s not ready yet (%s)', item.id, name, e.code)
            else:
                entry['error'] = str(e)[:200]
                out['extra_errors'].append(entry)
                logger.warning('plaid: %s failed for item %s: %s', name, item.id, e)
            continue
        except Exception as e:                      # noqa: BLE001
            out['extra_errors'].append({'product': name,
                                        'error': '%s: %s' % (type(e).__name__, e)})
            logger.error('plaid: %s failed unexpectedly for item %s', name, item.id,
                         exc_info=True)
            continue
        if name == 'liabilities':
            out['liabilities'] = r
        else:
            out['holdings'], out['holdings_cash'], out['unreported'] = r
    return out


def _plaid_sync_item(item, client=None, backfill=False):
    """Pull everything new for one item into the spending ledger.

    Plaid's amount sign already matches SpendTransaction's: positive when money leaves the
    account. Dedupe is by external_id 'plaid:<transaction_id>', which is also what makes
    `removed` and `modified` resolvable.

    `backfill` starts from a null cursor, which makes Plaid replay the item's whole history
    rather than only what changed. That is how deposits recorded before this app kept them
    get recovered — the cursor had already advanced past them, so an ordinary sync never
    sees them again.

    A backfill is deliberately ADDITIVE: rows that already exist are left exactly as they
    are. A replay would otherwise rewrite the category on every transaction ever imported,
    including any the user recategorized by hand, which is a silent way to destroy work the
    person did. The point of the replay is the rows that are MISSING.

    A connection that ADOPTED a dead one (PlaidItem.adopted_at) is the other case where a
    full replay must not re-import. Plaid's transaction ids are per Item, so external_id
    cannot recognise a single one of the adopted rows, and the first sync re-imported five
    months of history: 47 spend rows and 31 deposits, $99,516 of phantom activity. On a
    replay of an adopted item, anything dated before the newest row the account already
    holds is treated as held. That is a DATE watermark, deliberately not an amount match:
    it cannot collapse two genuine charges for the same sum, and a paycheck that landed
    after the old connection died is newer than the watermark and so still arrives. Only
    on the boundary day itself does an exact amount decide, which bounds any slip to one
    day in either direction and leaves it to /api/plaid/duplicates to report.
    """
    import plaid_client as pc
    client = client or _plaid()
    token = pc.decrypt_token(item.access_token_enc)
    added = updated = removed = skipped = 0
    # Accounts first: the transactions below reference them, and a balance refresh is worth
    # having even if the transaction sync later fails. A record started for a new account
    # here is also what the rows below are filed against.
    started = []
    try:
        accounts_seen = _sync_plaid_accounts(item, client=client, token=token, created=started)
    except Exception as e:
        logger.warning('plaid: account fetch failed for item %s: %s', item.id, e)
        accounts_seen = 0
    # Terms and positions, where the products are paid for. After the accounts, because
    # both key off PlaidAccount links that the refresh above may have just created.
    extras = _pull_plaid_extras(item, client, token)
    # account_id -> type, so a deposit can be told apart from a card payment as it arrives.
    plaid_accounts = PlaidAccount.query.filter_by(user_id=item.user_id).all()
    acct_types = {a.account_id: (a.type or '') for a in plaid_accounts}
    # account_id -> what the card calls itself, see _is_payment_to_own_card.
    card_names = {a.account_id: {' '.join(n.split()).casefold()
                                 for n in (a.name, a.official_name) if n and n.strip()}
                  for a in plaid_accounts if a.type == 'credit'}
    # account_id -> book, so a new row is filed where its card or account already says.
    acct_books = _account_books(item.user_id)
    unchanged = attributed = 0
    cursor = None if backfill else item.cursor
    # account_id -> (newest posted date already held, {abs amounts on that day}). Only on
    # a full replay of an adopted item; an incremental sync delivers nothing old.
    held, already_held = {}, 0
    if cursor is None and item.adopted_at:
        own = [a.account_id for a in PlaidAccount.query.filter_by(item_id=item.id).all()]
        for model in (SpendTransaction, PlaidDeposit):
            for r in model.query.filter(model.user_id == item.user_id,
                                        model.plaid_account_id.in_(own or ['-']),
                                        model.posted_at.isnot(None)).all():
                amt = round(abs(float(r.amount or 0)), 2)
                d, amts = held.get(r.plaid_account_id, (None, None))
                if d is None or r.posted_at > d:
                    held[r.plaid_account_id] = (r.posted_at, {amt})
                elif r.posted_at == d:
                    amts.add(amt)
    # A full replay reaches back much further than an incremental sync, so it needs a bigger
    # ceiling. Whether the ceiling was actually hit is reported, because silently stopping
    # half way through a backfill would look identical to one that finished.
    pages, max_pages = 0, (200 if backfill else 50)
    for _ in range(max_pages):
        out = client.transactions_sync(token, cursor=cursor)
        pages += 1
        for txn in out.get('added', []) + out.get('modified', []):
            ext = 'plaid:%s' % txn.get('transaction_id')
            text = '%s %s' % (txn.get('merchant_name') or '', txn.get('name') or '')
            if held:
                wm = held.get(txn.get('account_id'))
                tdate = _parse_csv_date(txn.get('date'))
                if wm and tdate and (tdate < wm[0] or (
                        tdate == wm[0]
                        and round(abs(float(txn.get('amount') or 0)), 2) in wm[1])):
                    already_held += 1
                    continue
            # A card payment is decided here, ahead of Plaid. Plaid calls it a
            # LOAN_PAYMENT, which this app maps to 'debt' -- so the payment counted as
            # spending AND the purchases it settled counted again when the card was used.
            # Only the card-payment wordings get this precedence; the general transfer
            # words stay in the ordinary rule order, where they cannot promote a payment
            # to a person into an internal transfer.
            if (_looks_like_card_payment(text) or _looks_like_account_transfer(text)
                    or _looks_like_balance_transfer(text)):
                cat = 'transfer'
            else:
                cat = _resolve_category(pc.category_for(txn), text)
            # Plaid's amount is positive when money LEAVES, so a negative one is a credit.
            amount = round(float(txn.get('amount') or 0), 2)
            # A credit is money in unless it is a merchant REFUND -- the one credit that
            # genuinely belongs against a purchase already counted, and the only one that
            # arrives carrying a real merchant category. A $9.48 Walmart return should
            # reduce 'personal'; everything else should not be in this ledger at all.
            #
            # Getting this wrong in either direction costs real money. Leaving a credit in
            # the ledger stores it still negative, which reads as an error in no report
            # anywhere -- it just subtracts from a category total. But a card payment's
            # inbound half is worse than useless here: _pair_transfers can only pair an
            # outflow against a DEPOSIT, so while that half sat in the spending ledger the
            # pairing never ran, and the outbound half stayed in 'debt'. Three
            # "DISCOVER CAP ONE" outflows totalling $2,873.51 counted as debt service
            # against purchases that were already counted when the card was used.
            refund = cat not in ('other', 'debt', 'transfer')
            if (pc.is_income(txn) or (amount < 0 and not refund)
                    or _is_payment_to_own_card(txn, card_names)):
                # Recorded, not discarded. See PlaidDeposit: on a credit card these are
                # card payments, not income, and throwing them away made that impossible
                # to tell and left the income estimate unverifiable.
                _record_deposit(item, txn, acct_types)
                # The `removed` branch below already knows a transaction can sit in both
                # tables and that leaving it there counts the same paycheck twice. This
                # branch did not. Plaid delivered Tricia's 2026-08-25 pay as spending,
                # re-sent it as INCOME in `modified`, and the deposit was duly created
                # while the original -$1,881.28 spend row stayed exactly where it was:
                # counted once as her income and once as $1,881.28 less spending.
                removed += SpendTransaction.query.filter_by(
                    user_id=item.user_id, external_id=ext).delete(synchronize_session=False)
                skipped += 1
                continue
            posted = _parse_csv_date(txn.get('date'))
            if not posted:
                skipped += 1
                continue
            row = SpendTransaction.query.filter_by(user_id=item.user_id, external_id=ext).first()
            if row is None:
                row = SpendTransaction(user_id=item.user_id, external_id=ext, source='plaid')
                # NEW rows only. An existing row's book is the user's -- including a row
                # they deliberately left unfiled -- and a `modified` must not overrule it.
                row.entity_id = _arrival_book(item.user_id, txn, acct_books)
                db.session.add(row)
                added += 1
            elif backfill:
                # Already have it, so leave what the user may have edited alone — see the
                # note above. One exception: a field that is EMPTY is a gap, not a choice.
                # plaid_account_id is bank-derived and never user-edited, and rows imported
                # before that column existed have none, so the account breakout would apply
                # to nothing but the newest transactions unless the replay fills it in.
                if not row.plaid_account_id and txn.get('account_id'):
                    row.plaid_account_id = txn.get('account_id')
                    attributed += 1
                unchanged += 1
                continue
            else:
                updated += 1
            row.posted_at = posted
            row.description = (txn.get('name') or 'Transaction')[:200]
            row.merchant = (txn.get('merchant_name') or None)
            # A category the user chose outranks anything Plaid or the rules infer. The
            # backfill path already refuses to touch existing rows; this is the ordinary
            # update path, which did not, so a hand-fix lasted until the next `modified`.
            if not row.category_locked:
                row.category = cat
            row.amount = amount
            row.full_amount = None      # the whole price again; _file_wallet_repeats re-splits it
            row.pending = bool(txn.get('pending'))
            # Which of the institution's accounts this came from. Plaid sends it on every
            # transaction; it was being discarded, so three Chase accounts pooled into one
            # undifferentiated list.
            row.plaid_account_id = txn.get('account_id')
        for txn in out.get('removed', []):
            ext = 'plaid:%s' % txn.get('transaction_id')
            n = SpendTransaction.query.filter_by(user_id=item.user_id, external_id=ext).delete(
                synchronize_session=False)
            # Deposits too. A pending paycheck arrives under one transaction id and posts under
            # another, and Plaid retires the pending one with a `removed`. Only spending was
            # being deleted, so every pending deposit that later posted stayed behind as a
            # duplicate -- and the income check counted that paycheck twice.
            n += PlaidDeposit.query.filter_by(user_id=item.user_id, external_id=ext).delete(
                synchronize_session=False)
            removed += n
        cursor = out.get('next_cursor') or cursor
        if not out.get('has_more'):
            break
    try:
        _attribute_linked_transactions(item.user_id)
    except Exception as e:
        logger.warning('plaid: attributing transactions failed for item %s: %s', item.id, e)
    # After attribution, so the destination of a pair can be read off the linked account.
    # Looks back far enough to catch a transfer whose other half synced on an earlier run.
    try:
        _pair_transfers(item.user_id, since=None if backfill else date.today() - timedelta(days=45))
    except Exception as e:
        logger.warning('plaid: pairing transfers failed for item %s: %s', item.id, e)
    # What pairing cannot reach: a card with no feed has no second half to find.
    try:
        _link_unfed_card_payments(item.user_id,
                                  since=None if backfill else date.today() - timedelta(days=45))
    except Exception as e:
        logger.warning('plaid: linking card payments failed for item %s: %s', item.id, e)
    # After both, so a row that turned out to be a payment is never taken for a purchase.
    # Runs whichever bank synced: the card's half usually arrives on another connection.
    try:
        _file_wallet_repeats(item.user_id,
                             since=None if backfill else date.today() - timedelta(days=45))
    except Exception as e:
        logger.warning('plaid: filing PayPal repeats failed for item %s: %s', item.id, e)
    # File new income against the source it came from, using what the user has already
    # taught us about each payer. Without this a paycheck arrives every fortnight with no
    # income source and therefore no book, and the whole income side reads as unassigned.
    try:
        _attribute_deposits(item.user_id)
    except Exception as e:
        logger.warning('plaid: attributing deposits failed for item %s: %s', item.id, e)
    # Hand-tracked debts have no feed of their own, so a payment only moves their balance
    # if something does this. Bounded to recent rows on an incremental sync; a backfill
    # walks the lot.
    try:
        _apply_debt_payments(item.user_id,
                             since=None if backfill else date.today() - timedelta(days=90))
    except Exception as e:
        logger.warning('plaid: applying debt payments failed for item %s: %s', item.id, e)
    # Roll any bill whose stored due date has passed on to its next occurrence. Nothing
    # else does it -- paying a bill on time leaves the field untouched -- so without this
    # the bills list drifts weeks behind the calendar it is meant to describe.
    try:
        _advance_stale_bills(item.user_id)
    except Exception as e:
        logger.warning('plaid: advancing stale bills failed for item %s: %s', item.id, e)
    item.cursor = cursor
    item.last_synced_at = datetime.utcnow()
    item.status = 'active'
    item.last_error = item.last_error_code = None
    db.session.commit()
    out = {'accounts': accounts_seen, 'added': added, 'updated': updated,
           'removed': removed, 'skipped_income': skipped}
    if started:
        out['records_started'] = started
    if already_held:
        # History the ledger already had under the replaced connection's ids. Reported
        # so a sync that says '3 new' after a relink is explicable, not alarming.
        out['already_held'] = already_held
    out.update(extras)
    if backfill:
        out['backfill'] = True
        out['unchanged'] = unchanged
        out['attributed'] = attributed
        out['pages'] = pages
        # Hitting the ceiling means history remains unread; running it again continues from
        # the cursor this run saved rather than starting over.
        out['truncated'] = pages >= max_pages
    return out


@app.route('/api/plaid/items/<int:iid>/sync', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_sync(iid):
    import plaid_client as pc
    uid = _get_current_user_id()
    item = _plaid_item_or_404(uid, iid)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    try:
        return jsonify(_plaid_sync_item(item))
    except pc.PlaidError as e:
        db.session.rollback()
        # ITEM_LOGIN_REQUIRED is not a failure to retry — the user must re-authenticate
        # through Link in update mode, so surface it as its own state.
        _record_item_error(item, e)
        db.session.commit()
        return jsonify({'error': str(e), 'code': e.code, 'status': item.status}), 502


@app.route('/api/plaid/sync', methods=['POST'])
@require_api_auth
@require_perm('plaid_link')
def plaid_sync_all():
    """Sync every connected item. One failing institution must not abort the others."""
    import plaid_client as pc
    uid = _get_current_user_id()
    results, totals = [], {'added': 0, 'updated': 0, 'removed': 0, 'skipped_income': 0,
                           'already_held': 0}
    for item in PlaidItem.query.filter_by(user_id=uid).all():
        try:
            r = _plaid_sync_item(item)
            for k in totals:
                # already_held is only present when non-zero, so .get, not [k].
                totals[k] += r.get(k, 0) or 0
            results.append({'item': item.to_dict(), **r})
        except pc.PlaidError as e:
            db.session.rollback()
            _record_item_error(item, e)
            db.session.commit()
            results.append({'item': item.to_dict(), 'error': str(e), 'code': e.code})
    return jsonify({'totals': totals, 'results': results})


@app.route('/api/plaid/items/<int:iid>', methods=['DELETE'])
@require_api_auth
@require_perm('plaid_link')
def plaid_disconnect(iid):
    """Disconnect an institution.

    /item/remove is called first so the credential is dead on Plaid's side too, not merely
    deleted on ours — the retention policy promises the token is destroyed on disconnect.
    If that call fails the local row is still removed: keeping a token we can no longer use
    would be worse than orphaning one at Plaid.

    Transactions already imported are deliberately kept. They are the user's spending
    history and deleting them would silently rewrite past budgets; ?purge=1 removes them,
    and removes only the ones that came from THIS connection.
    """
    import plaid_client as pc
    uid = _get_current_user_id()
    item = _plaid_item_or_404(uid, iid)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    remote = True
    try:
        _plaid().item_remove(pc.decrypt_token(item.access_token_enc))
    except Exception as e:
        remote = False
        logger.warning("Plaid item_remove failed for item %s: %s", item.id, e)
    purged = purged_deposits = 0
    if request.args.get('purge') == '1':
        # Scoped to THIS connection's accounts. It used to filter on user_id and
        # source='plaid' alone, so disconnecting one bank with purge set would have
        # deleted every imported row the user had, from every institution. That was
        # unreachable only because the missing delete cascade made the whole endpoint
        # fail first; fixing the cascade armed it, so it is fixed in the same breath.
        #
        # Read before the item goes: the cascade takes its accounts with it, and
        # plaid_account_id is the only thing tying a row to the connection it came from.
        keys = [a.account_id for a in
                PlaidAccount.query.filter_by(user_id=uid, item_id=item.id).all()]
        if keys:
            purged = SpendTransaction.query.filter(
                SpendTransaction.user_id == uid,
                SpendTransaction.source == 'plaid',
                SpendTransaction.plaid_account_id.in_(keys)).delete(
                synchronize_session=False)
            # Deposits are imported from the same feed, and leaving them behind after
            # "remove the history" leaves phantom income against a bank that is gone.
            purged_deposits = PlaidDeposit.query.filter(
                PlaidDeposit.user_id == uid,
                PlaidDeposit.plaid_account_id.in_(keys)).delete(synchronize_session=False)
    db.session.delete(item)
    db.session.commit()
    return jsonify({'success': True, 'revoked_at_plaid': remote,
                    'transactions_purged': purged, 'deposits_purged': purged_deposits})


def _budget_rollup(user_id, month=None):
    """Per-category: the monthly limit vs what the category actually consumes this month.
    `actual_monthly` is real spend (SpendTransaction rows), `committed_monthly` is the
    recurring-bill floor. A bill that has already been paid appears in BOTH, so adding them
    would double-count it — the honest single number is the larger of the two. That is
    `projected_monthly`, and it is what `remaining` and `over` are measured against: early in
    the month committed leads (bills not yet paid), and as real spend lands actual takes over."""
    start, end = _month_bounds(month)
    budgets = BudgetCategory.query.filter(_visible(BudgetCategory, user_id)).all()
    bills = RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                       RecurringBill.active.is_(True)).all()
    actual, spread = _spend_actuals(user_id, start, end, detail=True)
    committed = {}
    for b in bills:
        committed[b.category] = round(committed.get(b.category, 0) + b.monthly_amount(), 2)

    def _row(cat, limit, base):
        com, act = committed.get(cat, 0), actual.get(cat, 0)
        proj = round(max(com, act), 2)
        return {**base, 'committed_monthly': com, 'actual_monthly': act,
                'spread_monthly': spread.get(cat, 0),
                'projected_monthly': proj, 'remaining': round(limit - proj, 2),
                'over': proj > limit and limit > 0}

    out, seen = [], set()
    for cat in budgets:
        seen.add(cat.category)
        out.append(_row(cat.category, float(cat.monthly_limit or 0), cat.to_dict()))
    # categories that have bills or spend but no explicit budget row
    for cat in sorted(set(committed) | set(actual)):
        if cat not in seen:
            out.append(_row(cat, 0, {'id': None, 'category': cat, 'monthly_limit': 0,
                                     'kind': 'expense', 'notes': None}))
    out.sort(key=lambda r: -r['projected_monthly'])
    return out


@app.route('/api/finance/transactions', methods=['GET', 'POST'])
@require_api_auth
def finance_transactions():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'GET':
        start, end = _month_bounds(request.args.get('month'))
        q = SpendTransaction.query.filter(_visible(SpendTransaction, uid),
                                          SpendTransaction.posted_at >= start,
                                          SpendTransaction.posted_at <= end)
        cat = (request.args.get('category') or '').lower()
        if cat in BUDGET_CATEGORIES:
            q = q.filter(SpendTransaction.category == cat)
        src = (request.args.get('source') or '').lower()
        if src in SpendTransaction.SOURCES:
            q = q.filter(SpendTransaction.source == src)
        term = (request.args.get('q') or '').strip()
        if term:
            like = '%{}%'.format(term)
            q = q.filter(db.or_(SpendTransaction.description.ilike(like),
                                SpendTransaction.merchant.ilike(like)))
        try:
            limit = min(max(int(request.args.get('limit', 250)), 1), 1000)
        except (TypeError, ValueError):
            limit = 250
        rows = q.order_by(SpendTransaction.posted_at.desc(),
                          SpendTransaction.id.desc()).limit(limit).all()
        by_cat = {}
        for t in rows:
            c = t.category or 'other'
            if c in NON_SPEND_CATEGORIES:
                continue
            by_cat[c] = round(by_cat.get(c, 0) + float(t.amount or 0), 2)
        # Transfers are still LISTED -- they are real movements and hiding them would make
        # a statement impossible to reconcile -- but they are totalled separately, because
        # adding them to spending is what the category exists to prevent.
        spend_rows = [t for t in rows if (t.category or 'other') not in NON_SPEND_CATEGORIES]
        moved = [t for t in rows if (t.category or 'other') in NON_SPEND_CATEGORIES]
        return jsonify({
            'month': start.strftime('%Y-%m'),
            'transactions': [t.to_dict() for t in rows],
            'total': round(sum(float(t.amount or 0) for t in spend_rows), 2),
            'transfer_total': round(sum(float(t.amount or 0) for t in moved), 2),
            'transfer_count': len(moved),
            'count': len(rows),
            'by_category': sorted([{'category': c, 'amount': a} for c, a in by_cat.items()],
                                  key=lambda r: -r['amount']),
        })
    d = request.get_json() or {}
    if not (d.get('description') or '').strip():
        return jsonify({'error': 'description is required'}), 400
    t = SpendTransaction(user_id=uid, description='', posted_at=date.today(), source='manual')
    try:
        _apply_spend_fields(t, d)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if not (d.get('category') or '').strip():
        t.category = _guess_spend_category('{} {}'.format(d.get('merchant') or '',
                                                          d.get('description') or ''))
    db.session.add(t)
    db.session.commit()
    return jsonify(t.to_dict()), 201


@app.route('/api/finance/transactions/<int:tid>', methods=['PUT', 'DELETE'])
@require_api_auth
def finance_modify_transaction(tid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    t = _get_editable(SpendTransaction, tid, uid)
    if not t:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(t)
        db.session.commit()
        return jsonify({'success': True})
    try:
        _apply_spend_fields(t, request.get_json() or {})
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify(t.to_dict())


def _csv_text_from_request():
    """The CSV can arrive as an uploaded file or as a pasted `csv` string. Bank exports are
    routinely cp1252 (smart quotes in merchant names), so decoding falls back rather than 500s."""
    f = request.files.get('file')
    if f:
        raw = f.read(4 * 1024 * 1024)
        for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode('utf-8', errors='replace')
    if request.form.get('csv'):
        return request.form['csv']
    return ((request.get_json(silent=True) or {}).get('csv') or '')


@app.route('/api/finance/transactions/import-csv', methods=['POST'])
@require_api_auth
def finance_import_transactions_csv():
    """Two-step, so no bank's column names have to be known in advance. POST the file with no
    `mapping` and you get back the detected headers, sample rows, a guessed mapping and the
    sign the data implies; POST again with a confirmed `mapping` and the rows land.

    Re-importing an overlapping export is safe: each row gets external_id
    'csv:<sha1 of date|description|amount|account>', so a row already on file is skipped
    rather than counted twice."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    text_body = _csv_text_from_request()
    if not (text_body or '').strip():
        return jsonify({'error': 'No CSV supplied (send a `file` upload or a `csv` string)'}), 400

    try:
        dialect = csv.Sniffer().sniff(text_body[:8192], delimiters=',;\t|')
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text_body), dialect=dialect)
    headers = [h for h in (reader.fieldnames or []) if h and h.strip()]
    if not headers:
        return jsonify({'error': 'Could not read a header row from that CSV'}), 400
    rows = list(reader)
    if not rows:
        return jsonify({'error': 'That CSV has a header but no data rows'}), 400

    body = request.get_json(silent=True) or {}
    mapping = body.get('mapping')
    if not mapping and request.form.get('mapping'):
        try:
            mapping = json.loads(request.form['mapping'])
        except ValueError:
            return jsonify({'error': 'mapping is not valid JSON'}), 400

    def _pick(*cands):
        for h in headers:
            hl = h.strip().lower()
            for c in cands:
                if c in hl:
                    return h
        return None

    guessed = {'date': _pick('post date', 'posted', 'transaction date', 'date'),
               'description': _pick('description', 'name', 'memo', 'payee', 'merchant'),
               'amount': _pick('amount', 'debit'),
               'category': _pick('category')}

    if not mapping:
        # Which way does this file express a debit? Most exports write spend as negative, but
        # plenty write it positive. Decide from the data and let the user override.
        vals = [v for v in (_parse_csv_amount(r.get(guessed['amount'])) for r in rows[:200])
                if v is not None]
        negs = len([v for v in vals if v < 0])
        sign = 'debit_negative' if vals and negs >= len(vals) * 0.6 else 'debit_positive'
        return jsonify({
            'preview': True, 'headers': headers, 'row_count': len(rows),
            'guessed_mapping': guessed, 'guessed_sign': sign,
            'sample': [{h: r.get(h) for h in headers} for r in rows[:5]],
        })

    date_col, desc_col = mapping.get('date'), mapping.get('description')
    amt_col = mapping.get('amount')
    if not (date_col and desc_col and amt_col):
        return jsonify({'error': 'mapping needs at least date, description and amount'}), 400
    merch_col, cat_col = mapping.get('merchant'), mapping.get('category')
    date_format = mapping.get('date_format') or None
    flip = (mapping.get('sign') or 'debit_positive') == 'debit_negative'
    try:
        account_id = int(mapping['account_id']) if mapping.get('account_id') not in (None, '') else None
    except (TypeError, ValueError):
        account_id = None
    # A card export is the common case for CSV -- it is what you fall back to when an issuer
    # cannot be linked at all -- so the rows have to be able to land on a Debt, not just a
    # bank account. Without this every imported card row shows "no account" and reconciles
    # against nothing.
    debt_id = None
    kind, _, rid = (mapping.get('paid_from') or '').partition(':')
    try:
        rid = int(rid)
    except (TypeError, ValueError):
        rid = None
    if kind == 'debt' and rid and Debt.query.filter_by(id=rid, user_id=uid).first():
        debt_id, account_id = rid, None
    elif kind == 'account' and rid and FinanceAccount.query.filter_by(id=rid, user_id=uid).first():
        account_id, debt_id = rid, None
    skip_income = bool(mapping.get('skip_income', True))
    # Kept in the OLD shape when it is an account, so re-importing an export that was loaded
    # before this field existed still dedupes instead of doubling up.
    src_key = ('debt:%d' % debt_id) if debt_id else (str(account_id) if account_id else '')

    existing = {e for (e,) in db.session.query(SpendTransaction.external_id)
                .filter(SpendTransaction.user_id == uid,
                        SpendTransaction.external_id.isnot(None)).all()}
    imported, dupes, invalid, skipped_income, seen = 0, 0, 0, 0, set()
    for r in rows:
        posted = _parse_csv_date(r.get(date_col), date_format)
        amt = _parse_csv_amount(r.get(amt_col))
        desc = (r.get(desc_col) or '').strip()
        if not posted or amt is None or not desc:
            invalid += 1
            continue
        if flip:
            amt = -amt
        # After normalization a negative row is money IN (a deposit or a refund). Deposits are
        # income and belong to the income module, so by default they stay out of spend.
        if amt < 0 and skip_income:
            skipped_income += 1
            continue
        amt = round(amt, 2)
        key = 'csv:' + hashlib.sha1('{}|{}|{}|{}'.format(
            posted.isoformat(), desc.lower(), amt, src_key).encode('utf-8')).hexdigest()[:24]
        if key in existing or key in seen:
            dupes += 1
            continue
        seen.add(key)
        merchant = (r.get(merch_col) or '').strip()[:160] if merch_col else None
        cat = (r.get(cat_col) or '').strip().lower() if cat_col else ''
        if cat not in BUDGET_CATEGORIES:
            cat = _guess_spend_category('{} {}'.format(merchant or '', desc))
        db.session.add(SpendTransaction(
            user_id=uid, posted_at=posted, description=desc[:200], merchant=merchant or None,
            category=cat, amount=amt, account_id=account_id, debt_id=debt_id,
            source='csv', external_id=key))
        imported += 1
    db.session.commit()
    return jsonify({'imported': imported, 'duplicates_skipped': dupes,
                    'income_rows_skipped': skipped_income, 'unparseable_rows': invalid,
                    'total_rows': len(rows)})


# A card receipt and the bank's record of the same purchase agree to the cent, so the amount
# is matched exactly. The dates need slack: a card authorises on one day and posts on
# another, and a receipt may be photographed later still.
RECEIPT_MATCH_DAYS = 5


def _receipt_date(doc):
    """When the purchase happened, preferring what the receipt itself says."""
    if doc.purchase_date:
        return doc.purchase_date
    return doc.uploaded_at.date() if doc.uploaded_at else date.today()


def _match_receipt_to_bank(doc, uid, window_days=RECEIPT_MATCH_DAYS):
    """Find the imported bank transaction this receipt is evidence for.

    Returns (transaction, reason). A match means the receipt should be ATTACHED to the
    existing row rather than becoming a second transaction for the same money — that is the
    double-count the card digits are here to prevent, and the attachment is the paper trail.

    Ambiguity returns nothing. Two identical amounts on the same card within a few days is
    rare but real (two coffees, same price), and picking one at random would attach a
    receipt to the wrong purchase, which is worse for an audit than attaching it to none.
    """
    amt = round(float(doc.amount or 0), 2)
    if amt <= 0:
        return None, 'no amount on the receipt'
    when = _receipt_date(doc)

    q = SpendTransaction.query.filter(
        SpendTransaction.user_id == uid,
        # Anything but a row this importer created from a receipt, which would just be the
        # document matching its own copy. A hand-entered transaction is a legitimate target:
        # the receipt documents it, and attaching is better than adding a third row.
        SpendTransaction.source != 'receipt',
        # The receipt shows the whole price, also where the row now counts only a share.
        db.func.coalesce(SpendTransaction.full_amount, SpendTransaction.amount) == amt,
        SpendTransaction.posted_at >= when - timedelta(days=window_days),
        SpendTransaction.posted_at <= when + timedelta(days=window_days))

    if doc.card_last4:
        cards = [a for a in PlaidAccount.query.filter_by(user_id=uid).all()
                 if a.mask == doc.card_last4]
        if not cards:
            # The card on the receipt is not one of the connected accounts, so the bank feed
            # cannot contain this purchase. That is a definite answer, not a failure.
            return None, 'card ...%s is not a connected account' % doc.card_last4
        # Match on the RECORD the card is linked to as well as on the Plaid id. A manual
        # transaction entered against that card has no plaid_account_id at all, and it is
        # exactly the row a receipt is most likely to be duplicating.
        clauses = [SpendTransaction.plaid_account_id.in_([a.account_id for a in cards])]
        debts = [a.linked_debt_id for a in cards if a.linked_debt_id]
        accts = [a.linked_account_id for a in cards if a.linked_account_id]
        if debts:
            clauses.append(SpendTransaction.debt_id.in_(debts))
        if accts:
            clauses.append(SpendTransaction.account_id.in_(accts))
        q = q.filter(db.or_(*clauses))

    rows = q.all()
    if not rows:
        return None, 'no bank transaction for %s within %d days' % (_money(amt), window_days)
    if len(rows) > 1:
        # Closest by date wins, but only if it wins outright.
        rows.sort(key=lambda r: abs((r.posted_at - when).days))
        if abs((rows[0].posted_at - when).days) == abs((rows[1].posted_at - when).days):
            return None, '%d bank transactions match equally well' % len(rows)
    return rows[0], 'matched'


def _duplicate_spend_rows(uid, window_days=RECEIPT_MATCH_DAYS):
    """Pairs where the same purchase was entered by hand AND imported from the bank.

    Typing a purchase in and then having Plaid import it counts the money twice. The pair
    is only called a duplicate when it is on the SAME account or card: two $40 fuel stops on
    different cards within a few days is a normal week, not a mistake, and the account is
    what tells them apart. That attribution only became available once transactions started
    carrying the record they drew from.

    Returns [(manual_row, bank_row)] and never deletes anything itself — a wrong merge is
    unrecoverable, so the caller confirms.
    """
    manual = SpendTransaction.query.filter(
        SpendTransaction.user_id == uid,
        SpendTransaction.source != 'plaid',
        SpendTransaction.amount > 0).all()
    pairs = []
    for m in manual:
        if m.account_id is None and m.debt_id is None:
            continue          # nothing to match it against without knowing the account
        q = SpendTransaction.query.filter(
            SpendTransaction.user_id == uid,
            SpendTransaction.source == 'plaid',
            SpendTransaction.amount == m.amount,
            SpendTransaction.posted_at >= m.posted_at - timedelta(days=window_days),
            SpendTransaction.posted_at <= m.posted_at + timedelta(days=window_days))
        q = q.filter(SpendTransaction.debt_id == m.debt_id) if m.debt_id \
            else q.filter(SpendTransaction.account_id == m.account_id)
        hits = q.all()
        if len(hits) == 1:
            pairs.append((m, hits[0]))
    return pairs


@app.route('/api/finance/transactions/duplicates', methods=['GET'])
@require_api_auth
def finance_spend_duplicates():
    """Hand-entered transactions the bank feed has since imported as well."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    out = []
    for m, b in _duplicate_spend_rows(uid):
        out.append({'manual': m.to_dict(), 'bank': b.to_dict(),
                    'days_apart': abs((b.posted_at - m.posted_at).days)})
    return jsonify({'duplicates': out, 'count': len(out)})


@app.route('/api/finance/transactions/duplicates/merge', methods=['POST'])
@require_api_auth
def finance_merge_duplicates():
    """Drop the hand-entered copy, keeping the bank's and anything attached to it.

    The bank row is the one kept because it is the settled record: it carries the real
    posting date, the merchant as the card issuer saw it, and the account. Anything the
    manual row was carrying that the bank row is not — a receipt, a note, a category the
    user corrected — moves across first rather than being lost with it.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    only = (request.get_json(silent=True) or {}).get('manual_ids')
    merged = []
    for m, b in _duplicate_spend_rows(uid):
        if only and m.id not in only:
            continue
        if m.tax_document_id and not b.tax_document_id:
            b.tax_document_id = m.tax_document_id
        if m.notes and not b.notes:
            b.notes = m.notes
        if m.entity_id and not b.entity_id:
            b.entity_id = m.entity_id
        # A hand-set category is a judgement the import did not make; keep it.
        if m.category and m.category != 'other' and b.category in (None, 'other'):
            b.category = m.category
        merged.append({'removed': m.id, 'kept': b.id, 'amount': float(m.amount or 0),
                       'description': m.description})
        db.session.delete(m)
    db.session.commit()
    return jsonify({'merged': len(merged), 'details': merged})


@app.route('/api/finance/receipts/reconcile', methods=['POST'])
@require_api_auth
def finance_reconcile_receipts():
    """Attach receipts to the bank transactions they are evidence for, and undo doubles.

    Runs in both directions: a receipt imported as its own transaction before the bank feed
    caught up has that duplicate removed and the receipt attached to the real row instead.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    attached = merged = unmatched = 0
    details = []
    for doc in TaxDocument.query.filter_by(user_id=uid, doc_type='receipt').all():
        if float(doc.amount or 0) <= 0:
            continue
        # Already attached to a bank row? Nothing to do.
        if SpendTransaction.query.filter_by(user_id=uid, tax_document_id=doc.id,
                                            source='plaid').first():
            continue
        match, reason = _match_receipt_to_bank(doc, uid)
        if not match:
            unmatched += 1
            details.append({'document_id': doc.id, 'merchant': doc.merchant,
                            'amount': float(doc.amount or 0), 'result': reason})
            continue
        dup = SpendTransaction.query.filter_by(
            user_id=uid, external_id='receipt:%d' % doc.id).first()
        if dup:
            db.session.delete(dup)
            merged += 1
        else:
            attached += 1
        match.tax_document_id = doc.id
        if doc.deductible:
            match.notes = ((match.notes or '') + ' ').strip() + \
                ' Receipt #%d attached (deductible).' % doc.id
        details.append({'document_id': doc.id, 'merchant': doc.merchant,
                        'amount': float(doc.amount or 0),
                        'result': 'merged duplicate' if dup else 'attached',
                        'transaction_id': match.id})
    db.session.commit()
    return jsonify({'attached': attached, 'duplicates_removed': merged,
                    'unmatched': unmatched, 'details': details})


@app.route('/api/finance/transactions/import-receipts', methods=['POST'])
@require_api_auth
def finance_import_receipts():
    """Turn Phase 3's stored receipts into budget actuals. Only a receipt the AI (or the user)
    put an amount on can become a transaction; each is tied back to its TaxDocument by
    external_id 'receipt:<id>', so running this repeatedly only picks up what is new."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    docs = TaxDocument.query.filter_by(user_id=uid, doc_type='receipt').all()
    existing = {e for (e,) in db.session.query(SpendTransaction.external_id)
                .filter(SpendTransaction.user_id == uid,
                        SpendTransaction.external_id.like('receipt:%')).all()}
    imported, skipped, no_amount, matched_to_bank = 0, 0, 0, 0
    for doc in docs:
        amt = round(float(doc.amount or 0), 2)
        if amt <= 0:
            no_amount += 1
            continue
        key = 'receipt:{}'.format(doc.id)
        if key in existing:
            skipped += 1
            continue
        # If the bank already imported this purchase, attach the receipt to that row instead
        # of creating a second transaction for the same money.
        match, _reason = _match_receipt_to_bank(doc, uid)
        if match:
            match.tax_document_id = doc.id
            matched_to_bank += 1
            continue
        merchant = doc.merchant or doc.issuer
        cat = (doc.category or '').lower()
        if cat not in BUDGET_CATEGORIES:
            cat = _guess_spend_category('{} {}'.format(merchant or '', doc.filename or ''))
        db.session.add(SpendTransaction(
            user_id=uid, posted_at=_receipt_date(doc),
            description=(merchant or doc.filename or 'Receipt')[:200],
            merchant=(merchant or None), category=cat, amount=amt, source='receipt',
            external_id=key, tax_document_id=doc.id,
            notes='Imported from receipt #{}'.format(doc.id)))
        imported += 1
    db.session.commit()
    return jsonify({'imported': imported, 'already_imported': skipped,
                    'matched_to_bank': matched_to_bank,
                    'receipts_without_amount': no_amount, 'receipts_seen': len(docs)})


def _net_paycheck_estimates(user_id, srcs=None):
    """What each scheduled paycheck is actually worth after everything comes out of it.

    The cash-flow ledger projected GROSS pay landing in the account while bills left it at
    their real amounts, so the running balance was overstated by the entire tax and
    deduction wedge — about a quarter of pay. That is the dangerous direction for this
    particular number: the "balance goes negative" warning is the one thing the projection
    exists to produce, and an optimistic balance simply fails to raise it.

    Returns {source_id: {...}} with gross and net per check.
    """
    srcs = srcs if srcs is not None else IncomeSource.query.filter(
        _visible(IncomeSource, user_id), IncomeSource.active.is_(True)).all()
    try:
        est = _income_tax_estimate(user_id) or {}
    except Exception as e:
        logger.warning('cashflow: tax estimate unavailable, using gross: %s', e)
        est = {}
    filing = est.get('filing_status') or 'single'

    # Household income tax is computed on combined income, so a single job's share of it is
    # apportioned by its share of taxable wages. Crude, but far closer than ignoring it, and
    # a job that records its own withholding does not use this path at all.
    fed_state = float(est.get('federal_income_tax') or 0) + float(est.get('state_tax') or 0)
    w2_taxable_total = sum(max(0.0, x.gross_annual() - x.section125_annual()
                               - x.retirement_annual(x.gross_annual()))
                           for x in srcs if x.tax_form == 'W2')

    out = {}
    for x in srcs:
        periods = x.PAY_PERIODS.get(x.pay_frequency, 26)
        gross_annual = x.gross_annual()
        if x.irregular or gross_annual <= 0 or periods <= 0:
            continue
        gross_check = round(gross_annual / periods, 2)

        if x.tax_form != 'W2':
            # 1099: nothing is withheld, so the honest net is gross less the reserve the
            # income module already models for it.
            setaside = gross_annual * float(x.est_tax_rate or 0) / 100.0
            net = max(0.0, gross_annual - setaside) / periods
            out[x.id] = {'gross': gross_check, 'net': round(net, 2),
                         'net_annual': round(max(0.0, gross_annual - setaside), 2),
                         'basis': 'less %s%% tax set-aside' % (x.est_tax_rate or 0)}
            continue

        s125 = x.section125_annual()
        retire = x.retirement_annual(gross_annual) + x.roth_annual(gross_annual)
        posttax = x.posttax_annual()
        fica = _employee_fica(max(0.0, gross_annual - s125), filing)['total']

        # Prefer what is actually being withheld, when a paystub figure was entered: it is a
        # measurement rather than a model, and it already reflects this employer's W-4.
        basis = 'estimated'
        if x.ytd_federal_withheld and x.ytd_as_of:
            elapsed = (x.ytd_as_of - date(x.ytd_as_of.year, 1, 1)).days + 1
            if elapsed > 0:
                income_tax = ((float(x.ytd_federal_withheld or 0)
                               + float(x.ytd_state_withheld or 0)) * 365.0 / elapsed)
                basis = 'from your paystub'
            else:
                income_tax = 0.0
        elif w2_taxable_total > 0:
            share = max(0.0, gross_annual - s125 - x.retirement_annual(gross_annual))
            income_tax = fed_state * (share / w2_taxable_total)
        else:
            income_tax = 0.0

        net_annual = max(0.0, gross_annual - s125 - retire - posttax - fica - income_tax)
        out[x.id] = {
            'gross': gross_check,
            'net': round(net_annual / periods, 2),
            # The annual figure too, because a bank deposit is net pay: anything comparing
            # what landed against what was projected has to project on the same basis or it
            # reports the withholding wedge as a shortfall. See _income_view.
            'net_annual': round(net_annual, 2),
            'basis': basis,
            'fica': round(fica / periods, 2),
            'income_tax': round(income_tax / periods, 2),
            'deductions': round((s125 + posttax + retire) / periods, 2),
        }
    return out


# How far back to look when measuring everyday spending. Long enough to average over a
# lumpy month (a bulk feed run, a big grocery week), short enough to follow a real change
# in habits rather than one from last spring.
VARIABLE_SPEND_LOOKBACK_DAYS = 90
# Lower bound for the one-off cutoff, so a household that has not declared its bills yet
# gets a sane threshold instead of zero (which would exclude everything).
VARIABLE_SPEND_OUTLIER_FLOOR = 1500.0


def _occurrences_for(days, per_year):
    """How many occurrences of a `per_year` cadence it takes to cover `days`.

    Asking for a fixed 12 was a bug with teeth: twelve weekly bills cover 84 days and
    twelve biweekly paychecks cover 168, so a 180-day projection ran out of INCOME while
    expenses kept arriving, and the ending balance read thousands of dollars too low. The
    +2 is slack for an anchor date that has already passed and for the partial period at
    the far end.
    """
    if per_year <= 0:
        return 1                            # one-offs happen once; see upcoming_due_dates
    return max(3, int(days * per_year / 365.0) + 2)


def _variable_daily_burn(user_id, today=None):
    """Everyday spending the bill calendar does not model, as a per-day figure.

    OFF BY DEFAULT, and the reason is the data rather than the method. The ledger records
    a card payment twice -- the debit leaving checking and the matching credit arriving on
    the card -- and when neither side is categorised as a transfer they are simply a large
    positive and a large negative in the spending stream. They net out, so the TOTAL looks
    plausible while every subset of it is wrong. Measured against one real household this
    produced $57.99 of apparent everyday spending across ninety days, next to merchant
    subtotals in the thousands.

    No separation method survives that. Subtracting an average, matching merchants and
    filtering by category were each tried and each returned a confidently different wrong
    answer, because the input double-counts in both directions.

    The fix is upstream: pair card payments and mark them as transfers, which
    _pair_transfers already does for the ones it recognises. Once the spending stream only
    contains spending, turn this on with ?variable=1 and check the figure against a month
    you remember before trusting it.

    The projection used to be scheduled bills and paychecks only, which quietly made it a
    best case: groceries, fuel, feed and the long tail of card charges never appeared, so
    the running balance drifted further above reality the further out you looked.

    Measured rather than budgeted, because a budget says what should happen. The trailing
    actuals already exclude transfers and already spread bulk buys, so a propane prebuy
    counts as the months it covers instead of spiking the week it cleared.

    Bills are subtracted, not filtered. They sit in the trailing spend as transactions AND
    are projected ahead individually, so leaving them in would charge the projection twice
    for the same mortgage. Subtracting the monthly-equivalent of the active bills leaves
    the residual -- the part nothing else models -- which is what belongs here.
    """
    today = today or date.today()
    end = today - timedelta(days=1)         # yesterday: today is still accumulating
    start = end - timedelta(days=VARIABLE_SPEND_LOOKBACK_DAYS - 1)
    window_days = (end - start).days + 1
    if window_days <= 0:
        return 0.0, {}

    bills = RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                       RecurringBill.active.is_(True)).all()
    bills_monthly = sum(b.monthly_amount() for b in bills)

    # Bill charges are IDENTIFIED and skipped, not subtracted as an average.
    #
    # Subtracting the monthly-equivalent of every declared bill looked equivalent and was
    # not: an annual bill contributes to that average twelve months a year while its
    # transaction appears in the window at most once. On a real household carrying a
    # winter property tax and an insurance premium, the theoretical figure exceeded the
    # observed spending outright and the burn came out at exactly zero -- the feature
    # silently did nothing, which is the worst of the three possible answers.
    #
    # Matching on merchant has the opposite failure: a bill whose name does not resemble
    # its payee ("Electric" against "DTE Energy") goes unmatched and its charge stays in
    # the burn, where it is also projected as a bill -- counted twice. That errs high
    # rather than to zero, it is bounded by one bill, and the drift card surfaces exactly
    # those unmatched bills so the fix is a rename rather than a mystery.
    #
    # Bills that pay a card are left out: "Costco Visa" is the card, and its first word
    # would take every trip to Costco for a bill.
    cards = _card_debt_ids(user_id)
    named = [{'name': b.name, 'payee': b.payee} for b in bills if b.linked_debt_id not in cards]

    # A capital purchase is not everyday spending, and one of them destroys a mean. A
    # trailer bought for $18,750 inside the window put the measured burn at $172/day
    # against a real figure nearer $70 -- wrong in the alarming direction, which is its
    # own kind of useless: a projection nobody believes gets ignored exactly like one
    # that lies the other way.
    #
    # The cutoff is one month of this household's own declared bills rather than a
    # constant, so it scales with the size of their finances. It sits naturally above a
    # mortgage payment and below a vehicle purchase.
    outlier_at = max(bills_monthly, VARIABLE_SPEND_OUTLIER_FLOOR)
    spent = excluded = billed = 0.0
    excluded_n = 0
    for merchant, _cat, amount in _spend_items(user_id, start, end):
        if amount >= outlier_at:
            excluded += amount
            excluded_n += 1
            continue
        if recurring_detector.bills_named(recurring_detector.merchant_key(merchant), named)[0]:
            billed += amount            # already on the calendar as a bill
            continue
        spent += amount

    daily = spent / window_days
    return round(daily, 2), {
        'window_days': window_days,
        'observed_spend': round(spent, 2),
        'matched_to_bills': round(billed, 2),
        'monthly': round(daily * 365.0 / 12.0, 2),
        'outlier_threshold': round(outlier_at, 2),
        'excluded_oneoffs': round(excluded, 2),
        'excluded_count': excluded_n,
    }


def _advance_stale_bills(user_id=None, today=None):
    """Bring every bill's stored next_due_date up to its next real occurrence.

    The projection has always rolled a stale date forward in memory, so the forecast stayed
    roughly right while the stored field quietly fell behind -- by up to 56 days here, on
    all sixteen bills at once. That field is what the bills list displays and sorts by, so
    "due soon" had stopped meaning anything.

    One-offs are skipped: a past one-off is finished, not overdue. Returns what moved, so a
    caller can report it rather than guess.
    """
    today = today or date.today()
    q = RecurringBill.query.filter(RecurringBill.active.is_(True),
                                   RecurringBill.frequency != 'one_time',
                                   RecurringBill.next_due_date.isnot(None),
                                   RecurringBill.next_due_date < today)
    if user_id is not None:
        q = q.filter(RecurringBill.user_id == user_id)
    moved = []
    for b in q.all():
        nxt = b._anchor(today=today)
        if nxt and nxt != b.next_due_date:
            moved.append({'id': b.id, 'name': b.name,
                          'from': b.next_due_date.isoformat(), 'to': nxt.isoformat()})
            b.next_due_date = nxt
    if moved:
        db.session.commit()
    return moved


def _finance_cashflow(user_id, days=60, starting_balance=None, include_variable=False):
    """Project inflows (scheduled paychecks) and outflows (recurring bills and everyday
    spending) over the next `days`, with a running balance. Irregular income is excluded
    (no schedule to project)."""
    today = date.today()
    horizon = today + timedelta(days=days)
    events = []
    srcs = IncomeSource.query.filter(_visible(IncomeSource, user_id),
                                     IncomeSource.active.is_(True)).all()
    nets = _net_paycheck_estimates(user_id, srcs)
    for src in srcs:
        est = nets.get(src.id)
        # NET, not gross. What lands in the account is what the ledger has to project, or
        # the running balance is overstated by the whole tax and deduction wedge.
        amt = est['net'] if est else 0.0
        if src.irregular or amt <= 0:
            continue
        n = _occurrences_for(days, IncomeSource.PAY_PERIODS.get(src.pay_frequency, 26))
        for pd in src.upcoming_paydates(n):
            if today <= pd <= horizon:
                events.append({'date': pd.isoformat(), 'label': src.name,
                               'amount': round(amt, 2), 'type': 'income',
                               'gross': est['gross'], 'basis': est.get('basis')})
    card_charged = 0.0
    for b in RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                        RecurringBill.active.is_(True)).all():
        n = _occurrences_for(days, RecurringBill.FREQ_PER_YEAR.get(b.frequency, 12))
        for dd in b.upcoming_due_dates(n):
            if not (today <= dd <= horizon):
                continue
            amount = round(float(b.amount or 0), 2)
            if b.paid_by_debt_id:
                # Charged to a card, so no cash leaves the bank on this date -- the card's
                # balance goes up instead, and the money leaves later through that card's
                # own payment, which is modelled as its own bill. Counting both drained
                # the projection twice for the same money: roughly $612 a month on the
                # household this was found on, which made February look worse than it is.
                #
                # Reported rather than silently dropped. If a card-charged bill has no
                # corresponding payment bill, this total is where that shows up.
                card_charged += amount
                continue
            events.append({'date': dd.isoformat(), 'label': b.name,
                           'amount': -amount, 'type': 'bill'})

    burn, burn_detail = (_variable_daily_burn(user_id) if include_variable else (0.0, {}))
    if burn > 0:
        # Weekly buckets. Daily would bury the scheduled items the calendar exists to show;
        # monthly would drop four weeks of groceries on one date and move the low point to
        # the wrong day -- and the low point is the number people act on.
        cursor = today
        while cursor < horizon:
            chunk_end = min(cursor + timedelta(days=7), horizon)
            n_days = (chunk_end - cursor).days
            if n_days > 0:
                events.append({'date': chunk_end.isoformat(),
                               'label': 'Everyday spending (projected)',
                               'amount': -round(burn * n_days, 2), 'type': 'variable'})
            cursor = chunk_end
    events.sort(key=lambda e: e['date'])

    # Starting balance: caller-provided, else sum of liquid manual accounts (checking/savings/cash).
    if starting_balance is None:
        liquid = FinanceAccount.query.filter(_visible(FinanceAccount, user_id)).all()
        starting_balance = round(sum(float(a.balance or 0) for a in liquid
                                     if a.type in ('checking', 'savings', 'cash')), 2)
    bal = float(starting_balance)
    lowest = bal
    for e in events:
        bal = round(bal + e['amount'], 2)
        e['running_balance'] = bal
        lowest = min(lowest, bal)
    return {
        'days': days, 'starting_balance': round(float(starting_balance), 2),
        'ending_balance': round(bal, 2), 'lowest_balance': round(lowest, 2),
        'total_in': round(sum(e['amount'] for e in events if e['amount'] > 0), 2),
        'total_out': round(sum(-e['amount'] for e in events if e['amount'] < 0), 2),
        'variable_daily': burn, 'variable': burn_detail,
        # Bills charged to a card over this window. Not in the running balance -- see the
        # bill loop -- but surfaced so the figure is explicable rather than missing.
        'card_charged': round(card_charged, 2),
        'events': events,
    }


def _card_debt_ids(user_id):
    return {i for (i,) in db.session.query(Debt.id).filter(
        _visible(Debt, user_id), Debt.type == 'credit_card')}


# Long enough for an annual charge to repeat at least once, which is the whole reason the
# annual cadence is detectable at all. A shorter window silently makes yearly renewals
# invisible — exactly the charges people forget about.
RECURRING_LOOKBACK_DAYS = 400


def _detected_recurring(user_id, today=None):
    """Recurring charges found in the ledger, with the user's decisions applied.

    Computed live rather than stored. The arithmetic is cheap (one query, one pass), and a
    persisted detections table would be wrong the moment a transaction was edited.
    """
    today = today or date.today()
    since = today - timedelta(days=RECURRING_LOOKBACK_DAYS)
    rows = SpendTransaction.query.filter(
        _visible(SpendTransaction, user_id),
        SpendTransaction.posted_at >= since).all()
    # One charge per purchase, at its whole price. For a repeat the card's row stands for
    # both; for a split PayPal's does, because only PayPal saw what the thing costs.
    parts = {t.repeat_of_id for t in rows if t.full_amount is not None}
    rows = [t for t in rows if t.id not in parts
            and (t.repeat_of_id is None or t.full_amount is not None)]
    charges = recurring_detector.detect(
        [{'posted_at': t.posted_at,
          'amount': float((t.amount if t.full_amount is None else t.full_amount) or 0),
          'merchant': t.merchant, 'description': t.description, 'category': t.category,
          'months': t.spread_months}
         for t in rows], today=today)

    bills = RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                       RecurringBill.active.is_(True)).all()
    cards = _card_debt_ids(user_id)
    bill_rows = [{'id': b.id, 'name': b.name, 'payee': b.payee,
                  'pays_card': b.linked_debt_id in cards} for b in bills]
    recurring_detector.annotate_matches(charges, bill_rows)

    decided = {d.merchant_key: d for d in
               RecurringDecision.query.filter_by(user_id=user_id).all()}
    for ch in charges:
        d = decided.get(ch['merchant_key'])
        ch['decision'] = d.decision if d else None
        # A hand-linked bill wins over the fuzzy name match, which is the point of linking.
        if d and d.decision == 'linked' and d.bill_id:
            ch['matched_bill_id'] = d.bill_id

    found = recurring_detector.findings(
        charges, bill_rows, decisions=dict((k, v.decision) for k, v in decided.items()))
    active = [c for c in charges if c['status'] == 'active']
    # A dismissed charge is excluded alongside a linked one: the headline figure has to
    # agree with the findings list, and findings() already treats both as settled. A
    # summary that keeps counting what the user told it to drop reads as a broken dismiss.
    undeclared = [c for c in active
                  if not c.get('matched_bill_id') and not c.get('decision')]
    return {
        'charges': charges,
        'findings': found,
        'count': len(charges),
        'monthly_total': round(sum(c['monthly_equivalent'] for c in active), 2),
        'annual_total': round(sum(c['annual_equivalent'] for c in active), 2),
        'undeclared_annual': round(sum(c['annual_equivalent'] for c in undeclared), 2),
        'undeclared_count': len(undeclared),
        'lookback_days': RECURRING_LOOKBACK_DAYS,
    }


# What counts as drift worth surfacing. Under these a bill is doing its job -- a utility
# that swings a few dollars month to month is not a configuration error, and flagging it
# would only teach people to ignore the card.
BILL_DRIFT_MIN_DOLLARS = 5.00
BILL_DRIFT_MIN_PCT = 0.05
BILL_DRIFT_MIN_DAYS = 2
# One occurrence is an anecdote: it cannot distinguish a changed bill from a one-off
# adjustment, a partial payment or a refund landing on the same merchant.
BILL_DRIFT_MIN_OCCURRENCES = 2


def _day_of_month_gap(a, b):
    """Distance between two days of the month, the short way round.

    The 1st and the 30th are two days apart, not twenty-nine. Straight subtraction makes
    every bill that pays at a month boundary look wildly misconfigured.
    """
    d = abs(int(a) - int(b))
    return min(d, 31 - d)


def _bill_drift(user_id, today=None):
    """Active bills whose configured amount or due day disagrees with what actually posts.

    A bill is a PROJECTION, and a stale one is worse than a missing one. A mortgage
    configured for the 7th that really pays on the 1st puts a phantom payment in the
    middle of the window: the money has already gone, the calendar spends it again, and
    the projected low point drops by the full amount. That is a number someone could
    reasonably cancel a debt payoff over -- so the drift is worth finding before they act
    on it.

    Built on the recurring-charge detector rather than re-deriving any of this: it already
    groups the ledger by merchant, takes a median amount so one odd month cannot move the
    answer, infers the cadence, and matches a group to the bill that declares it.
    """
    today = today or date.today()
    det = _detected_recurring(user_id, today=today)
    bills = {b.id: b for b in RecurringBill.query.filter(
        _visible(RecurringBill, user_id), RecurringBill.active.is_(True)).all()}

    out = []
    for ch in det['charges']:
        b = bills.get(ch.get('matched_bill_id'))
        if (b is None or ch['status'] != 'active'
                or ch['occurrences'] < BILL_DRIFT_MIN_OCCURRENCES):
            continue

        issues, suggest = [], {}
        configured = round(float(b.amount or 0), 2)
        actual = ch['typical_amount']
        delta = round(actual - configured, 2)
        if abs(delta) >= max(BILL_DRIFT_MIN_DOLLARS, configured * BILL_DRIFT_MIN_PCT):
            issues.append({
                'kind': 'amount', 'configured': configured, 'actual': actual,
                'delta': delta,
                # Annualised so the list can rank a small monthly drift above a large
                # one-off: 40 dollars a month matters more than 200 dollars a year.
                'annual_impact': round(delta * 365.0 / max(ch['interval_days'], 1), 2),
            })
            suggest['amount'] = actual

        # Day-of-month only means anything for a monthly rhythm. A weekly bill has no
        # stable day, and an annual one is better judged on its date than its day.
        if b.frequency == 'monthly' and ch['cadence'] == 'monthly':
            anchor_date = b._anchor()
            cfg_day = b.due_day or (anchor_date.day if anchor_date else None)
            # The day it LAST posted, not the projected next one. next_expected is
            # last_seen plus a median gap, so a 30-day median against 31-day months walks
            # the day backwards and invents drift that is really just rounding.
            act_day = _parse_iso_date(ch['last_seen'])
            if cfg_day and act_day:
                gap = _day_of_month_gap(cfg_day, act_day.day)
                if gap >= BILL_DRIFT_MIN_DAYS:
                    issues.append({'kind': 'due_day', 'configured': int(cfg_day),
                                   'actual': act_day.day, 'delta': gap})
                    suggest['due_day'] = act_day.day
                    suggest['next_due_date'] = ch['next_expected']

        if ch['cadence'] != b.frequency and ch['cadence'] in RecurringBill.FREQ_PER_YEAR:
            issues.append({'kind': 'cadence', 'configured': b.frequency,
                           'actual': ch['cadence'], 'delta': None})
            suggest['frequency'] = ch['cadence']

        # Both the amount AND the cadence disagreeing is not two corrections -- it is
        # evidence the charge is not this bill at all. "Costco Visa" (a card payment, once
        # a month) matched the weekly grocery run at the Costco store because they share a
        # first word, and offered to rewrite the bill to weekly $95.59. A suggestion that
        # confident and that wrong is worse than no suggestion, so the pair is collapsed
        # into one finding that proposes nothing and asks a person to look.
        kinds = {i['kind'] for i in issues}
        if {'amount', 'cadence'} <= kinds:
            issues = [{'kind': 'mismatch',
                       'configured': '%s %s' % (b.frequency, _money(configured)),
                       'actual': '%s %s' % (ch['cadence'], _money(actual)),
                       'merchant': ch['label'], 'delta': None}]
            suggest = {}

        if issues:
            out.append({
                'bill_id': b.id, 'name': b.name, 'payee': b.payee,
                'merchant': ch['label'], 'occurrences': ch['occurrences'],
                'last_seen': ch['last_seen'], 'issues': issues, 'suggested': suggest,
            })

    # Worst first, by what the amount drift costs over a year; a date-only drift has no
    # dollar value but still outranks nothing.
    def _weight(row):
        return max([abs(i.get('annual_impact') or 0) for i in row['issues']] or [0])

    out.sort(key=lambda r: -_weight(r))
    return {'drifted': out, 'checked': len(bills)}


def _parse_iso_date(s):
    try:
        return date(*[int(x) for x in str(s)[:10].split('-')])
    except Exception:
        return None


@app.route('/api/finance/bills/drift', methods=['GET'])
@require_api_auth
def finance_bill_drift():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify(_bill_drift(uid))
    except Exception as e:
        logger.error('Error in bill drift: %s', e, exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/finance/recurring', methods=['GET'])
@require_api_auth
def finance_recurring():
    """Subscriptions and other repeating charges the ledger actually shows."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    return jsonify(_detected_recurring(uid))


@app.route('/api/finance/recurring/decision', methods=['POST'])
@require_api_auth
def finance_recurring_decision():
    """Record — or clear — a judgement about a detected charge.

    An empty decision deletes the row rather than storing a third state, so "undo" and
    "never decided" are the same thing and cannot drift apart.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    key = (d.get('merchant_key') or '').strip()[:120]
    if not key:
        return jsonify({'error': 'merchant_key is required'}), 400
    row = RecurringDecision.query.filter_by(user_id=uid, merchant_key=key).first()
    decision = (d.get('decision') or '').strip().lower()
    if decision in ('', 'none', 'reset'):
        if row:
            db.session.delete(row)
            db.session.commit()
        return jsonify({'success': True, 'decision': None})
    if decision not in RecurringDecision.DECISIONS:
        return jsonify({'error': 'decision must be one of %s, or empty to clear'
                                 % ', '.join(RecurringDecision.DECISIONS)}), 400
    bill_id = d.get('bill_id')
    if bill_id not in (None, ''):
        try:
            bill_id = int(bill_id)
        except (TypeError, ValueError):
            return jsonify({'error': 'bill_id must be a number'}), 400
        # Only a bill this user can actually see — otherwise a decision row becomes a way to
        # confirm that someone else's bill id exists.
        if not _get_viewable(RecurringBill, bill_id, uid):
            return jsonify({'error': 'Bill not found'}), 404
    else:
        bill_id = None
    if not row:
        row = RecurringDecision(user_id=uid, merchant_key=key, decision=decision)
        db.session.add(row)
    row.decision = decision
    row.bill_id = bill_id
    row.note = (d.get('note') or None)
    db.session.commit()
    return jsonify({'success': True, 'decision': row.to_dict()})


@app.route('/api/finance/recurring/adopt', methods=['POST'])
@require_api_auth
def finance_recurring_adopt():
    """Turn a detected charge into a declared RecurringBill.

    This is the payoff of detecting anything: the charge stops being a finding and starts
    counting in the budget floor and the cash-flow calendar. The bill is created from the
    observed figures and then linked, so it is never re-reported as undeclared.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    key = ((request.get_json() or {}).get('merchant_key') or '').strip()
    if not key:
        return jsonify({'error': 'merchant_key is required'}), 400
    match = next((c for c in _detected_recurring(uid)['charges']
                  if c['merchant_key'] == key), None)
    if not match:
        return jsonify({'error': 'No detected charge for that merchant'}), 404

    try:
        next_due = datetime.strptime(match['next_expected'], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        next_due = None
    cat = match.get('category') if match.get('category') in BUDGET_CATEGORIES else 'subscriptions'
    bill = RecurringBill(
        user_id=uid, name=match['label'][:120], payee=match['label'][:120],
        category=cat, amount=match['typical_amount'],
        frequency=(match['cadence'] if match['cadence'] in RecurringBill.FREQ_PER_YEAR
                   else 'monthly'),
        next_due_date=next_due, active=True,
        notes='Created from a detected recurring charge: %d occurrences since %s.'
              % (match['occurrences'], match['first_seen']))
    db.session.add(bill)
    db.session.flush()

    row = RecurringDecision.query.filter_by(user_id=uid, merchant_key=key).first()
    if not row:
        row = RecurringDecision(user_id=uid, merchant_key=key, decision='linked')
        db.session.add(row)
    row.decision = 'linked'
    row.bill_id = bill.id
    db.session.commit()
    return jsonify({'success': True, 'bill': bill.to_dict()}), 201


# Which debts count as revolving credit for utilization. Deliberately just cards: a HELOC
# is technically revolving, but scoring models generally treat it alongside mortgage debt
# rather than in the bankcard ratio, and folding one in would swamp the figure with a
# balance that does not behave like card debt.
REVOLVING_TYPES = ('credit_card',)


def _credit_picture(user_id, today=None):
    """Utilization and score trends, computed from debts and recorded readings."""
    today = today or date.today()
    cards = [d for d in Debt.query.filter(_visible(Debt, user_id)).all()
             if d.type in REVOLVING_TYPES]
    util = credit_lib.utilization(
        [{'id': d.id, 'name': d.name, 'balance': float(d.balance or 0),
          'credit_limit': float(d.credit_limit or 0)} for d in cards])
    rows = CreditScore.query.filter(_visible(CreditScore, user_id)).order_by(
        CreditScore.as_of).all()
    ser = credit_lib.series(
        [{'as_of': r.as_of, 'score': r.score, 'bureau': r.bureau, 'scale': r.scale}
         for r in rows])
    found = credit_lib.findings(util, ser, today=today, has_revolving=bool(cards))
    return {
        'utilization': util,
        'series': ser,
        'findings': found,
        'readings': [r.to_dict() for r in reversed(rows)],
        # The headline number, when there is an unambiguous one. With readings from two
        # bureaus there is no single "your score", so this stays None rather than picking
        # a winner — the series list is the honest answer.
        'headline': (ser[0]['latest'] if len(ser) == 1 else None),
        'headline_band': (ser[0]['band'] if len(ser) == 1 else None),
        'paydown_to_30': credit_lib.paydown_to(util),
        'bureaus': list(credit_lib.BUREAUS),
        'scales': [{'value': v, 'label': credit_lib.SCALE_LABEL[v]}
                   for v in credit_lib.SCALES],
    }


@app.route('/api/finance/credit', methods=['GET'])
@require_api_auth
def finance_credit():
    """Credit health: revolving utilization, score trends, and what to do about them."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    return jsonify(_credit_picture(uid))


@app.route('/api/finance/credit/scores', methods=['POST'])
@require_api_auth
def finance_add_credit_score():
    """Record a score reading.

    Re-posting the same bureau/scale for a date updates that reading rather than failing,
    because correcting a typo is the common case and a unique-constraint error is a poor
    way to tell someone about it.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    d = request.get_json() or {}
    try:
        score = int(d.get('score'))
    except (TypeError, ValueError):
        return jsonify({'error': 'score must be a number'}), 400
    if not (credit_lib.SCORE_MIN <= score <= credit_lib.SCORE_MAX):
        return jsonify({'error': 'score must be between %d and %d'
                                 % (credit_lib.SCORE_MIN, credit_lib.SCORE_MAX)}), 400
    raw = (d.get('as_of') or '').strip()
    try:
        as_of = datetime.strptime(raw, '%Y-%m-%d').date() if raw else date.today()
    except ValueError:
        return jsonify({'error': 'as_of must be YYYY-MM-DD'}), 400
    if as_of > date.today():
        return jsonify({'error': 'as_of cannot be in the future'}), 400
    bureau = (d.get('bureau') or 'other').lower()
    scale = (d.get('scale') or 'other').lower()
    row = CreditScore.query.filter_by(user_id=uid, as_of=as_of, bureau=bureau,
                                      scale=scale).first()
    if not row:
        row = CreditScore(user_id=uid, as_of=as_of, bureau=bureau, scale=scale, score=score)
        db.session.add(row)
    row.score = score
    row.bureau = bureau if bureau in credit_lib.BUREAUS else 'other'
    row.scale = scale if scale in credit_lib.SCALES else 'other'
    row.source = (d.get('source') or None)
    row.notes = (d.get('notes') or None)
    if d.get('share_level') in ('none', 'view', 'edit'):
        row.share_level = d['share_level']
    db.session.commit()
    return jsonify(row.to_dict()), 201


@app.route('/api/finance/credit/scores/<int:sid>', methods=['DELETE'])
@require_api_auth
def finance_delete_credit_score(sid):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    row = _get_editable(CreditScore, sid, uid)
    if not row:
        return jsonify({'error': 'Not found'}), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify({'success': True})


def _debt_plan_rows(user_id):
    """Every debt with a balance, shaped for debt_planner."""
    debts = []
    for d in Debt.query.filter(_visible(Debt, user_id)).all():
        if float(d.balance or 0) <= 0:
            continue
        row = d.to_dict()
        # Rank and cost by the EFFECTIVE rate, so a 0% tuition plan carrying $100/yr of
        # fees is not treated as free and left until last. Folding the fee into the rate
        # makes it compound, which it does not — the overstatement is pennies on a fee this
        # size, and it errs toward clearing fee-bearing debt sooner, which is the right bias.
        row['apr'] = row.get('effective_apr', row.get('apr'))
        # The after-promo rate carries the same fee premium, so the switch at the end
        # date moves the rate and nothing else. A promo already over is not passed on:
        # current_apr has switched to the after-rate, and there is nothing left to switch.
        if row.get('promo_active'):
            row['apr_after_promo'] = round(
                row['apr_after_promo'] + (row['apr'] - d.current_apr()), 3)
        elif row.get('promo_ends_on') and row.get('apr_after_promo') is not None:
            row['apr_after_promo'] = row['promo_ends_on'] = None
        debts.append(row)
    return debts


def _debt_plan(user_id, extra_monthly=None, start=None):
    """Payoff simulation for this user's debts, both strategies.

    `extra_monthly` defaults to whatever the user last chose, so the overview and the AI
    briefing describe the plan they are actually on rather than a hypothetical one.
    """
    debts = _debt_plan_rows(user_id)
    if extra_monthly is None:
        prof = TaxProfile.query.filter_by(user_id=user_id).first()
        extra_monthly = float(getattr(prof, 'debt_extra_monthly', 0) or 0) if prof else 0.0
    cmp_ = debt_planner.compare(debts, extra_monthly, start=start)
    return {
        'extra_monthly': round(float(extra_monthly or 0), 2),
        'debt_count': len(debts),
        'avalanche': cmp_['avalanche'],
        'snowball': cmp_['snowball'],
        'interest_saved_by_avalanche': cmp_['interest_saved_by_avalanche'],
        'months_saved_by_avalanche': cmp_['months_saved_by_avalanche'],
        'first_payoff_months': cmp_['first_payoff_months'],
        'findings': debt_planner.findings(cmp_, debts),
        'what_if': debt_planner.extra_payment_impact(
            debts, base_extra=extra_monthly, start=start)['options'],
    }


@app.route('/api/finance/debt-plan', methods=['GET'])
@require_api_auth
def finance_debt_plan():
    """Avalanche vs snowball, and what another $100 a month would buy."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    extra = request.args.get('extra')
    try:
        extra = max(float(extra), 0.0) if extra not in (None, '') else None
    except (TypeError, ValueError):
        return jsonify({'error': 'extra must be a number'}), 400
    return jsonify(_debt_plan(uid, extra_monthly=extra))


@app.route('/api/finance/debt-plan/extra', methods=['PUT'])
@require_api_auth
def finance_set_debt_extra():
    """Persist the extra-payment figure, so the plan survives a page reload."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        extra = max(float((request.get_json() or {}).get('extra_monthly') or 0), 0.0)
    except (TypeError, ValueError):
        return jsonify({'error': 'extra_monthly must be a number'}), 400
    prof = _tax_profile(uid)
    if not TaxProfile.query.filter_by(user_id=uid).first():
        db.session.add(prof)
    prof.debt_extra_monthly = extra
    db.session.commit()
    return jsonify({'success': True, 'extra_monthly': extra})


# ===================== MONTHLY BUDGET: is there any money for the payoff plan? ============
# Paychecks are averaged over this long. Three months holds six or seven of them, enough to
# absorb a short week without remembering last year's rate.
PAY_LOOKBACK_DAYS = 92
BUDGET_AVERAGE_MONTHS = 3


def _add_month(first, n):
    idx = first.year * 12 + first.month - 1 + n
    return date(idx // 12, idx % 12 + 1, 1)


def _take_home(user_id, today):
    """Monthly take-home per scheduled income, measured from deposits where possible.

    Irregular income is reported beside the total and never inside it. A commission that
    might arrive cannot pay a mortgage that will.
    """
    srcs = IncomeSource.query.filter(_visible(IncomeSource, user_id),
                                     IncomeSource.active.is_(True)).all()
    nets = _net_paycheck_estimates(user_id, srcs)
    since = today - timedelta(days=PAY_LOOKBACK_DAYS)
    rows, irregular = [], 0.0
    for x in srcs:
        if x.irregular:
            irregular += x.net_monthly()
            continue
        periods = IncomeSource.PAY_PERIODS.get(x.pay_frequency, 26)
        landed = [d.amount for d in PlaidDeposit.query.filter(
            PlaidDeposit.user_id == x.user_id, PlaidDeposit.income_source_id == x.id,
            PlaidDeposit.kind == 'income', PlaidDeposit.settles_deposit_id.is_(None),
            PlaidDeposit.posted_at > since, PlaidDeposit.posted_at <= today).all()]
        monthly = household_budget.measured_pay(landed, periods, PAY_LOOKBACK_DAYS)
        basis = 'average of the last %d paychecks' % len(landed)
        if monthly is None:
            monthly = round((nets.get(x.id) or {}).get('net', 0.0) * periods / 12.0, 2)
            basis = 'estimated'
        if monthly > 0:
            rows.append({'name': x.name, 'monthly': monthly, 'basis': basis})
    return rows, round(irregular, 2)


def _card_months(user_id, today, months=4):
    """How much each connected card's balance moved, month by month.

    Everything charged less everything credited, whatever either is filed as. Reading the
    categories instead would depend on every payment having been recognised as one, and the
    point of this figure is to be the check that does not. Interest counts, because the
    balance does not care why it went up.
    """
    cards = {d.id: d for d in Debt.query.filter(_visible(Debt, user_id),
                                                Debt.type == 'credit_card').all()}
    feeds = {}
    for pa in PlaidAccount.query.filter(
            PlaidAccount.user_id.in_(_visible_user_ids(user_id))).all():
        if pa.linked_debt_id in cards:
            feeds[pa.account_id] = pa.linked_debt_id
    first = date(today.year, today.month, 1)
    starts = [_add_month(first, -i) for i in range(months - 1, -1, -1)]
    moved = {m: {} for m in starts}
    if feeds:
        for model, sign in ((SpendTransaction, 1), (PlaidDeposit, -1)):
            for r in model.query.filter(model.plaid_account_id.in_(list(feeds)),
                                        model.posted_at >= starts[0],
                                        model.posted_at <= today).all():
                m = moved[date(r.posted_at.year, r.posted_at.month, 1)]
                did = feeds[r.plaid_account_id]
                m[did] = m.get(did, 0.0) + sign * float(r.amount or 0)
    out = [{'month': m.strftime('%Y-%m'), 'so_far': m == first,
            'change': round(sum(v.values()), 2),
            'cards': sorted(({'name': cards[i].name, 'change': round(a, 2)}
                             for i, a in v.items() if abs(a) >= 1),
                            key=lambda r: -r['change'])}
           for m, v in moved.items()] if feeds else []
    untracked = sorted(d.name for i, d in cards.items()
                       if i not in feeds.values() and float(d.balance or 0) > 0)
    return out, untracked


def _household_budget(user_id, month=None, adjust=0.0, today=None):
    """Take-home, bills, everyday spending against targets, and what is left for the cards."""
    today = today or date.today()
    start, end = _month_bounds(month)
    this_month = date(today.year, today.month, 1)
    current = start == this_month
    elapsed = today.day / float(end.day) if current else 1.0

    cards = _card_debt_ids(user_id)
    # A card's own payment bill is not a cost. The plan's whole output is the card payment,
    # and the purchases behind it are counted when they are made. One-time bills have no
    # monthly share, so matching them would drop the purchase from both sides of the plan.
    bills = [b for b in RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                                   RecurringBill.active.is_(True),
                                                   RecurringBill.frequency != 'one_time').all()
             if b.linked_debt_id not in cards]
    match = [{'name': b.name, 'payee': b.payee, 'amount': b.amount,
              'monthly': b.monthly_amount()} for b in bills]
    bill_rows = sorted(({'name': b.name, 'monthly': b.monthly_amount(),
                         'frequency': b.frequency, 'on_card': bool(b.paid_by_debt_id)}
                        for b in bills if b.monthly_amount() > 0),
                       key=lambda r: -r['monthly'])
    bills_monthly = round(sum(r['monthly'] for r in bill_rows), 2)

    def _shape(t, amount):
        return ((t.merchant or t.description or ''), t.category or 'other', amount,
                bool(t.to_debt_id))

    actual = household_budget.split_everyday(
        [_shape(t, a) for t, a, _m in _spend_rows(user_id, start, end)], match)

    # The average covers complete months only, and only ones the ledger was there for.
    opened = db.session.query(db.func.min(SpendTransaction.posted_at)).filter(
        _visible(SpendTransaction, user_id)).scalar()
    full = [m for m in (_add_month(this_month, -i) for i in range(1, BUDGET_AVERAGE_MONTHS + 1))
            if opened and m >= opened]
    recent = list(_spend_rows(user_id, _add_month(this_month, -BUDGET_AVERAGE_MONTHS), today))
    # One capital purchase destroys a mean; see _variable_daily_burn for the threshold.
    outlier_at = max(bills_monthly, VARIABLE_SPEND_OUTLIER_FLOOR)
    typical, oneoffs = [], 0.0
    for t, a, m in recent:
        if m not in full:
            continue
        row = _shape(t, a)
        if a >= outlier_at and household_budget.group_for(row[1]) and not row[3]:
            oneoffs += a
            continue
        typical.append(row)
    totals = household_budget.split_everyday(typical, match)
    average = {g: round(v / len(full), 2) for g, v in totals.items()} if full else dict(actual)

    undeclared = household_budget.undeclared_costs(
        [(m, *_shape(t, a)) for t, a, m in recent], match)
    undeclared_monthly = round(sum(r['monthly'] for r in undeclared), 2)

    targets = {r.group_key: float(r.monthly_target or 0)
               for r in EverydayTarget.query.filter_by(user_id=user_id).all()}
    groups = []
    for key, label in household_budget.EVERYDAY_GROUPS:
        tgt, avg, act = targets.get(key), average.get(key, 0.0), actual.get(key, 0.0)
        if tgt is None and not avg and not act:
            continue
        groups.append({'key': key, 'label': label, 'target': tgt, 'average': avg,
                       'actual': act, 'planned': tgt if tgt is not None else max(avg, 0.0),
                       'status': household_budget.group_status(tgt, act, elapsed)})
    planned = round(sum(g['planned'] for g in groups), 2)

    income_rows, irregular = _take_home(user_id, today)
    income = round(sum(r['monthly'] for r in income_rows), 2)
    card_rows = [r for r in _debt_plan_rows(user_id) if r['id'] in cards]
    interest = sum(d.monthly_interest() for d in Debt.query.filter(
        Debt.id.in_([r['id'] for r in card_rows])).all()) if card_rows else 0.0
    months, untracked = _card_months(user_id, today)
    return {
        'month': start.strftime('%Y-%m'), 'current': current, 'elapsed': round(elapsed, 3),
        'income': {'total': income, 'sources': income_rows, 'irregular_monthly': irregular},
        'bills': {'total': bills_monthly, 'rows': bill_rows,
                  'undeclared': undeclared, 'undeclared_total': undeclared_monthly},
        'everyday': {'groups': groups, 'has_targets': bool(targets), 'planned': planned,
                     'actual': round(sum(actual.values()), 2),
                     'average': round(sum(average.values()), 2),
                     'average_months': len(full), 'excluded_oneoffs': round(oneoffs, 2)},
        'cards': {'balance': round(sum(r['balance'] for r in card_rows), 2),
                  'months': months, 'untracked': untracked},
        'adjust': round(adjust, 2),
        **household_budget.build(income, bills_monthly, undeclared_monthly, planned,
                                 card_rows, interest, adjust, start=today),
    }


@app.route('/api/finance/household-budget', methods=['GET'])
@require_api_auth
def finance_household_budget():
    """The monthly budget. `adjust` tries out a change of so much a month, unsaved."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        adjust = float(request.args.get('adjust') or 0)
    except (TypeError, ValueError):
        adjust = float('nan')
    if not abs(adjust) <= 1e6:              # also refuses nan
        return jsonify({'error': 'adjust must be a number'}), 400
    return jsonify(_household_budget(uid, request.args.get('month'), adjust))


@app.route('/api/finance/household-budget/targets', methods=['PUT'])
@require_api_auth
def finance_set_everyday_targets():
    """Set everyday targets: {"targets": {"food": 150, "farm": null}}. null clears one.

    Validated in full before anything is written, so a bad line cannot leave half a plan.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    raw = (request.get_json(silent=True) or {}).get('targets')
    if not isinstance(raw, dict) or not raw:
        return jsonify({'error': 'targets must map a budget line to an amount'}), 400
    clean = {}
    for key, v in raw.items():
        if key not in household_budget.GROUP_KEYS:
            return jsonify({'error': 'unknown budget line: %s' % key}), 400
        if v in (None, ''):
            clean[key] = None
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            n = -1.0
        if not 0 <= n <= 1e6:
            return jsonify({'error': '%s must be zero or more' % key}), 400
        clean[key] = round(n, 2)
    have = {r.group_key: r for r in EverydayTarget.query.filter_by(user_id=uid).all()}
    for key, v in clean.items():
        row = have.get(key)
        if v is None:
            if row:
                db.session.delete(row)
        elif row:
            row.monthly_target = v
        else:
            db.session.add(EverydayTarget(user_id=uid, group_key=key, monthly_target=v))
    db.session.commit()
    return jsonify({'success': True, 'targets': {
        r.group_key: float(r.monthly_target or 0)
        for r in EverydayTarget.query.filter_by(user_id=uid).all()}})


@app.route('/api/finance/cashflow', methods=['GET'])
@require_api_auth
def finance_cashflow():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    days = request.args.get('days', type=int) or 60
    days = max(7, min(days, 180))
    sb = request.args.get('starting_balance', type=float)
    # OFF by default, deliberately -- see _variable_daily_burn. Opt in with ?variable=1.
    inc_var = (request.args.get('variable') or '0').lower() in ('1', 'true', 'yes')
    try:
        return jsonify(_finance_cashflow(uid, days=days, starting_balance=sb,
                                         include_variable=inc_var))
    except Exception as e:
        logger.error(f"Error in cashflow: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


def _finance_outlook(user_id):
    """Assemble the whole-picture outlook: assets (manual + investment accounts),
    debts, net worth, DTI, monthly debt service, blended APR, and interest drain."""
    user = User.query.get(user_id)
    manual = FinanceAccount.query.filter(_visible(FinanceAccount, user_id)).all()
    debts = _by_current_rate(Debt.query.filter(_visible(Debt, user_id)).all())

    manual_assets = sum(float(a.balance or 0) for a in manual)

    # Fold in tracked investment accounts (PortfolioAccount cash + holdings market value).
    inv_accounts = []
    inv_total = 0.0
    try:
        for acct in PortfolioAccount.query.filter_by(user_id=user_id).all():
            cash = float(acct.cash_balance or 0)
            hv = 0.0
            for h in Portfolio.query.filter_by(user_id=user_id, account_id=acct.id).all():
                # Prefer live price, but fall back to cost basis (matches the rest of
                # the app). Non-quotable holdings (e.g. a 401k tracked as one lump lot)
                # never get a current_price, so bare current_price folded them in at $0.
                px = float(h.current_price) if h.current_price else float(h.average_cost or 0)
                hv += float(h.quantity or 0) * px
            val = cash + hv
            inv_accounts.append({'id': acct.id, 'name': acct.name, 'value': round(val, 2), 'cash': round(cash, 2)})
            inv_total += val
    except Exception as e:
        logger.warning(f"finance outlook: investment fold-in failed: {e}")

    total_assets = manual_assets + inv_total
    total_debt = sum(float(x.balance or 0) for x in debts)
    net_worth = total_assets - total_debt
    monthly_debt_service = sum(float(x.min_payment or 0) for x in debts)
    monthly_interest = sum(x.monthly_interest() for x in debts)
    blended_apr = round(sum(float(x.balance or 0) * x.current_apr() for x in debts) / total_debt, 2) if total_debt else 0
    income = _finance_income(user)
    dti = round(monthly_debt_service / income * 100, 1) if income else None

    # Income sources + upcoming pay dates (merged across sources, soonest first).
    income_rows = IncomeSource.query.filter(_visible(IncomeSource, user_id),
                                            IncomeSource.active.is_(True)).all()
    paydates = []
    # `amount` is NET, because this list is read as "money arriving on these dates" and gross
    # is not what arrives. Gross is carried alongside rather than dropped — it is the figure
    # on the offer letter, and losing it would make the two impossible to reconcile.
    try:
        _nets = _net_paycheck_estimates(user_id, income_rows)
    except Exception as e:
        logger.warning('outlook: net paycheck estimate failed: %s', e)
        _nets = {}
    for r in income_rows:
        n = _nets.get(r.id) or {}
        for d in r.upcoming_paydates(4):
            paydates.append({'date': d.isoformat(), 'source': r.name,
                             'amount': n.get('net', r.paycheck_estimate()),
                             'gross': n.get('gross', r.paycheck_estimate()),
                             'basis': n.get('basis')})
    paydates.sort(key=lambda p: p['date'])

    # Un-withheld (1099) income needs a tax reserve — a big commission check isn't all spendable.
    tax_setaside_monthly = round(sum(r.tax_setaside_monthly() for r in income_rows), 2)
    net_monthly_income = round(sum(r.net_monthly() for r in income_rows), 2)
    has_irregular = any(r.irregular for r in income_rows)

    # Highlight the single most expensive debt (highest APR with a balance)
    worst = max((x for x in debts if float(x.balance or 0) > 0), key=lambda x: x.current_apr(), default=None)

    return {
        'net_worth': round(net_worth, 2),
        'total_assets': round(total_assets, 2),
        'manual_assets': round(manual_assets, 2),
        'investment_assets': round(inv_total, 2),
        'total_debt': round(total_debt, 2),
        'monthly_debt_service': round(monthly_debt_service, 2),
        'monthly_interest': round(monthly_interest, 2),
        'annual_interest': round(monthly_interest * 12, 2),
        'blended_apr': blended_apr,
        'monthly_gross_income': income,
        'annual_gross_income': round(income * 12, 2),
        'monthly_net_income': net_monthly_income,
        'monthly_tax_setaside': tax_setaside_monthly,
        'has_irregular_income': has_irregular,
        'dti': dti,
        'accounts': [a.to_dict() for a in manual],
        'investment_accounts': inv_accounts,
        'debts': [x.to_dict() for x in debts],
        'worst_debt': (worst.to_dict() if worst else None),
        'income_sources': [r.to_dict(include_events=True) for r in income_rows],
        'upcoming_paydates': paydates[:8],
    }


@app.route('/api/finance/outlook', methods=['GET'])
@require_api_auth
def finance_outlook():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify(_finance_outlook(uid))
    except Exception as e:
        logger.error(f"Error in finance outlook: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/finance/ai-read', methods=['POST'])
@require_api_auth
@require_ai_permission
def finance_ai_read():
    """AI financial advisor — reads the outlook (+ optional question) and gives plain,
    prioritized guidance. Claude → Gemini fallback. Informational, not licensed advice."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        o = _finance_outlook(uid)
        question = (request.get_json() or {}).get('question') or ''
        debt_lines = "; ".join(
            f"{d['name']} ${d['balance']:,.0f} @ {d['apr']}%{_promo_note(d)}{' (secured)' if d['secured'] else ''}, min ${d['min_payment']:,.0f}/mo"
            for d in o['debts']
        ) or "none"
        irregular_note = ""
        if o.get('has_irregular_income'):
            irregular_note = (
                f"NOTE: some income is irregular 1099/commission (e.g. real-estate) — not withheld and lumpy. "
                f"Est. monthly tax set-aside: ${o.get('monthly_tax_setaside', 0):,.0f}; net after set-aside: "
                f"${o.get('monthly_net_income', 0):,.0f}/mo. Treat commission checks as partly owed to taxes "
                f"(income + ~15.3% self-employment tax) and remind about quarterly estimated payments.\n"
            )
        facts = (
            f"Net worth: ${o['net_worth']:,.0f} (assets ${o['total_assets']:,.0f} incl. ${o['investment_assets']:,.0f} investments; debt ${o['total_debt']:,.0f}).\n"
            f"Monthly gross income: ${o['monthly_gross_income']:,.0f}. DTI: {o['dti']}%.\n"
            + irregular_note
            + f"Monthly debt service: ${o['monthly_debt_service']:,.0f}. Debt interest drain: ${o['annual_interest']:,.0f}/yr (blended APR {o['blended_apr']}%).\n"
            f"Debts (highest-rate first): {debt_lines}.\n"
            + (f"Highest-rate debt: {o['worst_debt']['name']} at {o['worst_debt']['apr']}%.\n" if o['worst_debt'] else "")
            + (f"\nUser's question: {question}\n" if question else "")
        )
        system = (
            "You are a sharp, plain-spoken personal-finance advisor. Given the person's net worth, income, DTI, "
            "and their debts (with balances and APRs), give prioritized, specific guidance: name the single highest-cost "
            "problem (usually the highest-APR balance), quantify the interest drain, and lay out a concrete payoff/order "
            "plan (avalanche by APR, 0% balance-transfer or consolidation where it helps, using liquidity vs. borrowing). "
            "If they asked a specific question (e.g. how to finance a purchase), answer it directly and honestly — including "
            "'wait' or 'don't borrow against the house for a depreciating asset' when that's the right call. Be concrete with "
            "numbers. 6-10 sentences. End with one line: this is general education, not licensed financial advice — verify "
            "actual loan APRs and consider a fee-only advisor for big moves."
        )
        refresh = request.args.get('refresh') == '1' or bool((request.get_json(silent=True) or {}).get('refresh'))
        out = cached_ai_read(uid, 'finance_outlook', system, facts,
                             ttl_minutes=360, max_tokens=750, refresh=refresh)
        if out.get('empty'):
            return jsonify({'empty': True, 'message': 'AI advisor is unavailable right now.'}), 200
        return jsonify(out), 200
    except Exception as e:
        logger.error(f"Error in finance ai-read: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'AI advisor temporarily unavailable'}), 200


# ============ PHASE 6: whole-picture financial overview + active AI integration ============
# The AI advisor previously saw net worth, income, DTI and a debt list — nothing from the
# bills, budget, spending, cash-flow or tax modules. It could not tell you that you are over
# budget on food or that your projected balance goes negative in twelve days, because it was
# never shown either fact. _finance_full_picture is the fix: one assembler over every module.
#
# The observations engine below is deliberately NOT the model's job. Detecting "this category
# is over its limit" or "the balance goes negative on the 14th" is arithmetic — doing it in
# code makes it exact, free, and available on every page load, and it turns the AI call from
# "find the problems in this pile of numbers" into "here are the problems, now advise."


def _months_of_runway(liquid, monthly_outflow):
    if monthly_outflow <= 0:
        return None
    return round(liquid / monthly_outflow, 1)


def _finance_full_picture(user_id, month=None, days=60):
    """Every financial fact the app knows about one person, in one structure.

    Each module is wrapped: a failure in the tax estimate must not blank out the whole
    overview, since a partial picture is still worth far more than an error page.
    """
    start, end = _month_bounds(month)
    picture = {
        'generated_at': datetime.utcnow().isoformat(),
        'month': start.strftime('%Y-%m'),
    }

    picture['outlook'] = _finance_outlook(user_id)

    accounts = FinanceAccount.query.filter(_visible(FinanceAccount, user_id)).all()
    LIQUID = ('checking', 'savings', 'cash')
    picture['accounts'] = [a.to_dict() for a in accounts]
    picture['liquid_total'] = round(sum(float(a.balance or 0) for a in accounts
                                        if a.type in LIQUID), 2)

    bills = RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                       RecurringBill.active.is_(True)).all()
    picture['bills'] = {
        'rows': [b.to_dict() for b in bills],
        'total_monthly': round(sum(b.monthly_amount() for b in bills), 2),
        'count': len(bills),
    }

    try:
        picture['budgets'] = _budget_rollup(user_id, month)
    except Exception as e:
        logger.warning('overview: budget rollup failed: %s', e)
        picture['budgets'] = []

    txns = SpendTransaction.query.filter(
        _visible(SpendTransaction, user_id),
        SpendTransaction.posted_at >= start,
        SpendTransaction.posted_at <= end).all()
    by_cat, by_merchant = {}, {}
    for t in txns:
        c = t.category or 'other'
        by_cat[c] = round(by_cat.get(c, 0) + float(t.amount or 0), 2)
        m = (t.merchant or t.description or '').strip()[:60]
        if m:
            by_merchant[m] = round(by_merchant.get(m, 0) + float(t.amount or 0), 2)
    picture['spending'] = {
        'month_total': round(sum(float(t.amount or 0) for t in txns), 2),
        'count': len(txns),
        'by_category': sorted(({'category': c, 'amount': a} for c, a in by_cat.items()),
                              key=lambda r: -r['amount']),
        'top_merchants': sorted(({'merchant': m, 'amount': a} for m, a in by_merchant.items()),
                                key=lambda r: -r['amount'])[:8],
        'sources': sorted({t.source for t in txns}),
    }

    try:
        picture['plaid_rollups'], picture['portfolio_gaps'] = _plaid_link_health(user_id)
    except Exception as e:
        logger.warning('overview: plaid link health failed: %s', e)
        picture['plaid_rollups'], picture['portfolio_gaps'] = [], []

    try:
        picture['income_recon'] = _income_reconciliation(user_id)
    except Exception as e:
        logger.warning('overview: income reconciliation failed: %s', e)
        picture['income_recon'] = None

    try:
        picture['credit'] = _credit_picture(user_id)
    except Exception as e:
        logger.warning('overview: credit picture failed: %s', e)
        picture['credit'] = None

    try:
        picture['recurring'] = _detected_recurring(user_id)
    except Exception as e:
        logger.warning('overview: recurring detection failed: %s', e)
        picture['recurring'] = None

    try:
        picture['cashflow'] = _finance_cashflow(user_id, days=days)
    except Exception as e:
        logger.warning('overview: cashflow failed: %s', e)
        picture['cashflow'] = None

    try:
        picture['tax'] = _income_tax_estimate(user_id)
        picture['tax_profile'] = _tax_profile(user_id).to_dict()
        picture['tax_profile_saved'] = TaxProfile.query.filter_by(user_id=user_id).first() is not None
    except Exception as e:
        logger.warning('overview: tax estimate failed: %s', e)
        picture['tax'] = None
        picture['tax_profile'] = None
        picture['tax_profile_saved'] = False

    try:
        picture['connections'] = [i.to_dict() for i in
                                  PlaidItem.query.filter_by(user_id=user_id).all()]
    except Exception:
        picture['connections'] = []

    try:
        picture['debt_plan'] = _debt_plan(user_id)
    except Exception as e:
        logger.warning('overview: debt plan failed: %s', e)
        picture['debt_plan'] = None

    # A debt paid by a RecurringBill is ALREADY inside bills.total_monthly. Adding its
    # min_payment on top counted a single obligation twice: a $400 car payment recorded both
    # ways read as $800/mo of outflow and halved the runway. linked_debt_id has existed on
    # RecurringBill since the budgeting module shipped and nothing had ever read it, so the
    # app held the information needed to avoid this and did not use it.
    #
    # monthly_debt_service is deliberately NOT changed: it is the DTI numerator, and a lender
    # counts the scheduled minimum on a debt regardless of which envelope pays it. Only the
    # cash-outflow view needs the deduplicated figure.
    billed_debt_ids = {b.linked_debt_id for b in bills if b.linked_debt_id}
    debt_rows = picture['outlook'].get('debts') or []
    picture['billed_debt_service'] = round(
        sum(float(d.get('min_payment') or 0) for d in debt_rows
            if d.get('id') in billed_debt_ids), 2)
    picture['unbilled_debt_service'] = round(
        sum(float(d.get('min_payment') or 0) for d in debt_rows
            if d.get('id') not in billed_debt_ids), 2)
    # Debts with no bill covering them are invisible to the cash-flow calendar, which only
    # walks RecurringBills. Named here so the gap can be reported rather than guessed at.
    picture['debts_without_bill'] = [
        {'id': d.get('id'), 'name': d.get('name'), 'min_payment': d.get('min_payment')}
        for d in debt_rows
        if d.get('id') not in billed_debt_ids and float(d.get('min_payment') or 0) > 0]

    monthly_outflow = picture['bills']['total_monthly'] + picture['unbilled_debt_service']
    picture['runway_months'] = _months_of_runway(picture['liquid_total'], monthly_outflow)
    picture['monthly_outflow'] = round(monthly_outflow, 2)

    # The outlook's `dti` counts only Debt.min_payment, so rent — a RecurringBill, not a
    # Debt — is excluded, and someone paying $1,750/mo in rent can show a comfortable-looking
    # 14% DTI. Lenders measure the front-end ratio including housing. Compute that separately
    # rather than redefining `dti`, which existing screens already display.
    gross = picture['outlook'].get('monthly_gross_income') or 0
    housing = round(sum(b.monthly_amount() for b in bills if b.category == 'housing'), 2)
    picture['housing_monthly'] = housing
    # Housing + debt service only, matching the lender definition the 36%/43% thresholds
    # come from. Utilities, groceries and subscriptions are real outflow but are NOT in a
    # back-end DTI, so folding them in here would overstate the ratio against its own
    # benchmark. Total outflow is tracked separately as monthly_outflow for runway.
    picture['obligations_ratio'] = (
        round((housing + (picture['outlook'].get('monthly_debt_service') or 0)) / gross * 100, 1)
        if gross else None)
    return picture


def _obs(out, severity, key, title, detail, amount=None):
    out.append({'severity': severity, 'key': key, 'title': title,
                'detail': detail, 'amount': amount})


def _finance_observations(p):
    """Deterministic findings across the whole picture. No AI, no cost, always current.

    Ordered by severity so the caller can render (and the model can read) the worst first.
    Every rule states a number, because "you are spending too much" is not actionable and
    "food is $182 over a $400 limit with 9 days left" is.
    """
    out = []
    o = p.get('outlook') or {}
    cash = p.get('cashflow') or {}
    tax = p.get('tax') or {}
    spend = p.get('spending') or {}

    # --- cash flow: the most urgent thing that can be wrong ---
    low = cash.get('lowest_balance')
    if low is not None and low < 0:
        _obs(out, 'critical', 'cashflow_negative',
             'Projected balance goes negative',
             'Over the next %d days the running balance bottoms out at %s. A bill lands '
             'before enough pay arrives.' % (cash.get('days', 60), _money(low)), low)
    elif low is not None and p.get('monthly_outflow') and low < p['monthly_outflow'] / 4.0:
        _obs(out, 'warning', 'cashflow_thin',
             'Cash buffer is thin',
             'Lowest projected balance is %s — under a week of outflow. Any surprise '
             'expense goes negative.' % _money(low), low)

    # --- budget vs actual (this is what Phase 4 made knowable) ---
    for b in (p.get('budgets') or []):
        if b.get('over') and b.get('monthly_limit'):
            overage = round(b['projected_monthly'] - b['monthly_limit'], 2)
            _obs(out, 'warning', 'budget_over:%s' % b['category'],
                 '%s is over budget' % b['category'].title(),
                 '%s against a %s limit — %s over.' % (
                     _money(b['projected_monthly']), _money(b['monthly_limit']), _money(overage)),
                 overage)
    unbudgeted = [b for b in (p.get('budgets') or [])
                  if not b.get('monthly_limit') and (b.get('actual_monthly') or 0) > 0]
    if unbudgeted:
        worst = max(unbudgeted, key=lambda b: b['actual_monthly'])
        _obs(out, 'note', 'unbudgeted',
             'Spending in categories with no limit',
             '%d categor%s have spend but no budget — biggest is %s at %s.' % (
                 len(unbudgeted), 'y' if len(unbudgeted) == 1 else 'ies',
                 worst['category'], _money(worst['actual_monthly'])))

    # --- spending vs income ---
    net_income = o.get('monthly_net_income') or o.get('monthly_gross_income') or 0
    if spend.get('month_total', 0) > 0 and net_income and spend['month_total'] > net_income:
        _obs(out, 'warning', 'spend_over_income',
             'Spending exceeds income this month',
             '%s spent against %s of monthly net income.' % (
                 _money(spend['month_total']), _money(net_income)),
             round(spend['month_total'] - net_income, 2))

    # --- debt ---
    worst_debt = o.get('worst_debt')
    if worst_debt and float(worst_debt.get('apr') or 0) >= 15:
        _obs(out, 'warning', 'high_apr_debt',
             'High-rate debt is the most expensive balance',
             '%s at %s%% APR. Every dollar sent here beats almost any other use.' % (
                 worst_debt.get('name'), worst_debt.get('apr')),
             float(worst_debt.get('balance') or 0))
    gross_annual = (o.get('monthly_gross_income') or 0) * 12
    annual_interest = o.get('annual_interest') or 0
    if gross_annual and annual_interest > gross_annual * 0.05:
        _obs(out, 'warning', 'interest_drain',
             'Interest is eating a large share of income',
             '%s a year in interest — %.0f%% of gross income, before any principal.' % (
                 _money(annual_interest), annual_interest / gross_annual * 100),
             annual_interest)
    # Measured on total obligations (housing + debt service), not the outlook's debt-only
    # DTI — the debt-only figure omits rent and can read as healthy while half of gross
    # income is already committed.
    ratio = p.get('obligations_ratio')
    if ratio is not None:
        detail_tail = ('%s/mo of housing plus %s/mo of debt service against %s/mo gross.' % (
            _money(p.get('housing_monthly')), _money(o.get('monthly_debt_service')),
            _money(o.get('monthly_gross_income'))))
        if ratio > 43:
            _obs(out, 'critical', 'obligations_critical',
                 'Committed obligations are above lending limits',
                 '%.1f%% of gross income is already spoken for. Above ~43%% most lenders '
                 'decline and refinancing options narrow sharply. %s' % (ratio, detail_tail),
                 ratio)
        elif ratio > 36:
            _obs(out, 'warning', 'obligations_high',
                 'Committed obligations are elevated',
                 '%.1f%% of gross income is committed before any spending. Above ~36%% '
                 'starts limiting borrowing terms. %s' % (ratio, detail_tail), ratio)

    # --- taxes ---
    if tax:
        # A balance is only meaningful once withholding is known. Mid-year there is no W-2,
        # so without a paystub figure the "balance due" is really the whole year's tax and
        # alarming about it is just wrong.
        if not tax.get('withholding_known'):
            _obs(out, 'note', 'withholding_unknown',
                 'Tax estimate has no withholding figure',
                 'Nothing on file shows what has been withheld this year, so what you still '
                 'owe cannot be computed — the estimate shows total tax for the year, not a '
                 'balance. Enter federal tax withheld year-to-date from a recent paystub.')
        else:
            due = tax.get('balance_due') or 0
            if due > 1000:
                _obs(out, 'warning', 'tax_due',
                     'Estimated tax owed at filing',
                     'Roughly %s owed beyond the %s withheld (%s). Over $1,000 is where '
                     'underpayment penalties start.%s' % (
                         _money(due), _money(tax.get('withheld')),
                         tax.get('withholding_source'), _capital_clause(tax)), due)
    if tax and (tax.get('unclaimed_match') or 0) > 0:
        _obs(out, 'warning', 'unclaimed_match',
             'Leaving employer 401(k) match on the table',
             'Contributing %s%% of pay. Deferring %s%% would fill every match band and '
             'collect the full %s%% of pay the plan offers — roughly %s a year of employer '
             'money currently left behind, which is the highest guaranteed return anywhere '
             'in this picture.' % (
                 tax.get('total_deferral_pct'), tax.get('deferral_for_full_match'),
                 tax.get('full_match_pct'), _money(tax.get('unclaimed_match'))),
             tax.get('unclaimed_match'))
    if tax and tax.get('retirement_capped'):
        _obs(out, 'note', 'deferral_capped',
             'Retirement deferral exceeds the IRS limit',
             'Traditional plus Roth contributions are capped at %s a year combined; the '
             'estimate uses the capped figure.' % _money(tax.get('elective_deferral_limit')))
    if not p.get('tax_profile_saved'):
        _obs(out, 'note', 'no_tax_profile',
             'No household profile set',
             'Filing status, dependents and pre-tax contributions are unset, so the tax '
             'estimate assumes a single filer with no children and no 401(k). Setting them '
             'can move the number by thousands.')
        if o.get('has_irregular_income') and not (o.get('monthly_tax_setaside') or 0):
            _obs(out, 'warning', 'no_tax_setaside',
                 'Irregular income with no tax set-aside',
                 '1099/commission income is not withheld. Without a reserve, quarterly '
                 'estimates come out of spending money.')

    # --- liquidity ---
    runway = p.get('runway_months')
    if runway is not None and runway < 3:
        _obs(out, 'warning', 'thin_runway',
             'Emergency fund is under three months',
             'Liquid savings cover %.1f months of bills and debt payments.' % runway, runway)

    # --- estimated income vs what actually arrived ---
    ir = p.get('income_recon') or {}
    if ir.get('has_data') and ir.get('has_estimate') and ir.get('variance') is not None:
        pct = ir.get('variance_pct') or 0
        # A payroll month lands 2 or 3 paychecks depending on the calendar, so a band this
        # wide is normal variation rather than a finding worth raising.
        # Deposits ABOVE the estimate are unambiguous — you cannot take home more than
        # gross less tax, so the income record is wrong or something else is arriving.
        # Below is much softer: payroll also deducts health insurance, HSA and the rest,
        # which this app never sees, so a gap of a few hundred is expected and only a large
        # one is worth raising.
        if pct >= 12 or pct <= -25:
            short = ir['variance'] < 0
            _obs(out, 'note' if short else 'warning', 'income_variance',
                 'Deposits are %s%% %s than expected' % (
                     abs(round(pct)), 'lower' if short else 'higher'),
                 'Over the last %d months %s/mo actually landed, against %s/mo expected '
                 '(%s of %s/mo gross). %s Card payments are excluded, so this is money in, '
                 'not transfers between your own accounts.' % (
                     ir['months'], _money(ir['observed_monthly_net']),
                     _money(ir['expected_monthly_net']), ir.get('expected_basis', 'estimate'),
                     _money(ir.get('gross_monthly')),
                     'Anything not recorded against the job -- a deduction left blank -- '
                     'explain some of a shortfall, but a gap this size is worth checking '
                     'against a payslip.' if short else
                     'Taking home more than gross less tax is not possible, so the recorded '
                     'income is probably understated or another source is not recorded.'),
                 abs(ir['variance']))
    elif ir.get('has_data') and not ir.get('has_estimate'):
        _obs(out, 'note', 'no_income_estimate',
             'Deposits are arriving with no income source recorded',
             '%d deposits landed in the last %d months but no regular income is set up, so '
             'there is nothing to check them against and cash-flow cannot project pay.' % (
                 (ir.get('by_kind', {}).get('income', {}) or {}).get('count', 0),
                 ir.get('months', 3)))

    # --- debt payoff ---
    for f in ((p.get('debt_plan') or {}).get('findings') or []):
        _obs(out, f['severity'], f['key'], f['title'], f['detail'], f.get('amount'))
    missing = p.get('debts_without_bill') or []
    if missing:
        _obs(out, 'note', 'debt_not_in_cashflow',
             '%d debt payment%s missing from the cash-flow calendar' % (
                 len(missing), '' if len(missing) == 1 else 's'),
             '%s of monthly payments on %s are not recorded as bills, so the 60-day '
             'projection does not show them leaving the account. Linking a bill to the debt '
             'fixes the calendar without counting the payment twice.' % (
                 _money(sum(float(m.get('min_payment') or 0) for m in missing)),
                 ', '.join(m.get('name') or '?' for m in missing[:3])),
             round(sum(float(m.get('min_payment') or 0) for m in missing), 2))

    # --- connected accounts: linking writes, so a shared or drifting link matters ---
    for c in (p.get('plaid_rollups') or []):
        _obs(out, 'note', 'link_rollup:%s%s' % (c['field'], c['id']),
             '%d connected accounts roll up into one record' % len(c['accounts']),
             'The balance is the sum of %s. That is the right answer for sub-accounts like '
             'SoFi Vaults, which the bank reports separately but which are one pot; it '
             'would be wrong if any of them were already counted inside another.'
             % ', '.join(c['accounts']))
    for g in (p.get('portfolio_gaps') or []):
        # Severity by size. At a flat 'note' a $2,660 divergence sat at the bottom of the
        # list next to a renamed subscription, and went unread for weeks while the
        # positions it describes were used to answer "can I afford this?".
        gap_sev = 'warning' if abs(g['variance']) >= 1000 else 'note'
        _obs(out, gap_sev, 'portfolio_gap:%s' % g['id'],
             '%s is %s adrift from the broker' % (g['name'], _money(abs(g['variance']))),
             'The broker reports %s and the tracked positions add up to %s. A gap that way '
             'is usually cash or a holding that is not recorded — the positions are never '
             'overwritten from the bank, because a single balance cannot say what is in '
             'them.' % (_money(g['bank']), _money(g['tracked'])),
             abs(g['variance']))

    # --- credit: utilization moves faster than anything else here ---
    for f in ((p.get('credit') or {}).get('findings') or []):
        # credit.findings already carries a severity and a stable key, so it is passed
        # through rather than re-derived — one place decides what counts as a warning.
        _obs(out, f['severity'], f['key'], f['title'], f['detail'], f.get('amount'))

    # --- what the ledger shows repeating, as opposed to what was declared as a bill ---
    fnd = (p.get('recurring') or {}).get('findings') or []
    undeclared = [f for f in fnd if f['kind'] == 'undeclared']
    if undeclared:
        # Grouped rather than one observation per charge: five separate notes about $6
        # subscriptions would bury the things that actually matter.
        _obs(out, 'note', 'undeclared_subscriptions',
             '%d recurring charge%s not recorded as a bill' % (
                 len(undeclared), '' if len(undeclared) == 1 else 's'),
             '%s a year repeats on the ledger but is missing from bills, so the budget floor '
             'and the cash-flow projection both understate committed spend. Largest: %s.' % (
                 _money(sum(f.get('amount') or 0 for f in undeclared)),
                 ', '.join(f['merchant_key'].title() for f in undeclared[:3])),
             round(sum(f.get('amount') or 0 for f in undeclared), 2))
    # These are named individually because the merchant IS the finding — "something went up"
    # is not actionable, "Spotify went up $2" is.
    for f in [x for x in fnd if x['kind'] == 'price_increase'][:3]:
        _obs(out, 'warning', 'price_increase:%s' % f['merchant_key'],
             f['title'], f['detail'], f.get('amount'))
    for f in [x for x in fnd if x['kind'] == 'renewal_due'][:3]:
        _obs(out, 'warning', 'renewal_due:%s' % f['merchant_key'],
             f['title'], f['detail'], f.get('amount'))
    stopped = [f for f in fnd if f['kind'] == 'stopped']
    if stopped:
        _obs(out, 'note', 'stopped_charges',
             '%d recurring charge%s stopped unexpectedly' % (
                 len(stopped), '' if len(stopped) == 1 else 's'),
             'Nothing has posted from %s when one was due. Either it was cancelled, or a '
             'card expired and the service is about to lapse.' % (
                 ', '.join(f['merchant_key'].title() for f in stopped[:3])))

    # --- data quality: advice on stale or missing data is worse than no advice ---
    for c in (p.get('connections') or []):
        if c.get('status') == 'login_required':
            _obs(out, 'warning', 'connection_broken',
                 '%s needs re-authentication' % c.get('institution_name'),
                 'Transactions are not syncing, so spending figures are stale.')
    if spend.get('count', 0) == 0:
        _obs(out, 'note', 'no_spend_data',
             'No spending recorded this month',
             'Budget is measured against recurring bills only. Import a CSV, connect a '
             'bank, or add transactions to compare against real spend.')

    rank = {'critical': 0, 'warning': 1, 'note': 2}
    out.sort(key=lambda r: rank.get(r['severity'], 3))
    return out


def _money(n):
    """Format for the briefing the model reads. None becomes $0 rather than the string
    'None', which would otherwise appear verbatim in the facts and get reasoned about."""
    if n is None:
        return '$0'
    try:
        n = float(n)
    except (TypeError, ValueError):
        return str(n)
    return ('-$%s' if n < 0 else '$%s') % format(abs(n), ',.0f')


@app.route('/api/finance/overview', methods=['GET'])
@require_api_auth
def finance_overview():
    """The whole picture plus deterministic findings. Costs nothing and is always current —
    no AI call is involved, which is why it can render on every page load."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        days = min(max(int(request.args.get('days', 60)), 7), 365)
    except (TypeError, ValueError):
        days = 60
    picture = _finance_full_picture(uid, month=request.args.get('month'), days=days)
    obs = _finance_observations(picture)
    return jsonify({
        'picture': picture,
        'observations': obs,
        'counts': {
            'critical': len([o for o in obs if o['severity'] == 'critical']),
            'warning': len([o for o in obs if o['severity'] == 'warning']),
            'note': len([o for o in obs if o['severity'] == 'note']),
        },
    })


def _overview_facts(p, obs):
    """Render the picture as the text the model reads.

    Written as a briefing rather than a JSON dump: models reason better over prose with
    concrete figures than over nested objects, and it keeps the token count honest.
    """
    o = p.get('outlook') or {}
    cash = p.get('cashflow') or {}
    tax = p.get('tax') or {}
    spend = p.get('spending') or {}
    L = []

    L.append("== NET WORTH ==")
    L.append("Net worth %s: assets %s (liquid %s, investments %s) minus debt %s." % (
        _money(o.get('net_worth')), _money(o.get('total_assets')),
        _money(p.get('liquid_total')), _money(o.get('investment_assets')),
        _money(o.get('total_debt'))))
    if p.get('runway_months') is not None:
        L.append("Liquid savings cover %.1f months of bills + debt payments (%s/mo outflow; "
                 "%s of debt service is already inside the bills figure and is not added "
                 "twice)." % (p['runway_months'], _money(p.get('monthly_outflow')),
                              _money(p.get('billed_debt_service'))))

    L.append("\n== INCOME ==")
    L.append("Gross %s/mo. Debt-only DTI %s; total committed obligations %s of gross "
             "(housing %s/mo + debt service %s/mo) — the second figure is the one lenders "
             "use, and the one to reason from." % (
                 _money(o.get('monthly_gross_income')),
                 ('%s%%' % o['dti']) if o.get('dti') is not None else 'n/a',
                 ('%.1f%%' % p['obligations_ratio']) if p.get('obligations_ratio') is not None else 'n/a',
                 _money(p.get('housing_monthly')), _money(o.get('monthly_debt_service'))))
    if o.get('has_irregular_income'):
        L.append("Some income is irregular 1099/commission — not withheld and lumpy. "
                 "Tax set-aside %s/mo, net after set-aside %s/mo." % (
                     _money(o.get('monthly_tax_setaside')), _money(o.get('monthly_net_income'))))
    for pd in (o.get('upcoming_paydates') or [])[:4]:
        L.append("  paycheck %s: %s (%s)" % (pd.get('date'), _money(pd.get('amount')), pd.get('source')))

    L.append("\n== DEBTS (highest rate first) ==")
    # Capped: this list is already ordered by rate, so the ones past the first dozen are the
    # cheapest debts in the picture and are the least likely to change any advice.
    _debts = o.get('debts') or []
    for d in _debts[:12]:
        L.append("  %s: %s @ %s%%%s%s, min %s/mo" % (
            d.get('name'), _money(d.get('balance')), d.get('apr'), _promo_note(d),
            ' (secured)' if d.get('secured') else '', _money(d.get('min_payment'))))
    if len(_debts) > 12:
        L.append("  (+%d smaller/cheaper debts)" % (len(_debts) - 12))
    L.append("Debt service %s/mo; interest drain %s/yr at a blended %s%% APR." % (
        _money(o.get('monthly_debt_service')), _money(o.get('annual_interest')),
        o.get('blended_apr')))

    L.append("\n== RECURRING BILLS ==")
    L.append("%d active bills totalling %s/mo." % (
        p['bills']['count'], _money(p['bills']['total_monthly'])))
    for b in p['bills']['rows'][:12]:
        L.append("  %s (%s): %s/mo, next due %s" % (
            b.get('name'), b.get('category'), _money(b.get('monthly_amount')),
            (b.get('upcoming_due_dates') or ['n/a'])[0]))

    L.append("\n== BUDGET vs ACTUAL (%s) ==" % p.get('month'))
    if p.get('budgets'):
        for b in p['budgets'][:14]:
            L.append("  %s: spent %s, bills committed %s, limit %s%s" % (
                b.get('category'), _money(b.get('actual_monthly')),
                _money(b.get('committed_monthly')),
                _money(b.get('monthly_limit')) if b.get('monthly_limit') else 'none',
                '  <-- OVER' if b.get('over') else ''))
    else:
        L.append("  no budget categories set")

    L.append("\n== SPENDING THIS MONTH ==")
    L.append("%s across %d transactions (sources: %s)." % (
        _money(spend.get('month_total')), spend.get('count', 0),
        ', '.join(spend.get('sources') or []) or 'none recorded'))
    for m in (spend.get('top_merchants') or [])[:6]:
        L.append("  %s: %s" % (m['merchant'], _money(m['amount'])))

    dp = p.get('debt_plan') or {}
    if dp.get('debt_count'):
        av, sn = dp.get('avalanche') or {}, dp.get('snowball') or {}
        L.append("\n== DEBT PAYOFF PLAN ==")
        L.append("Paying %s/mo total (%s of it above the minimums)." % (
            _money(av.get('monthly_outlay')), _money(dp.get('extra_monthly'))))
        if av.get('months'):
            L.append("Highest-rate-first: debt free in %d months (%s), %s total interest. "
                     "Smallest-balance-first: %s months, %s interest — a %s difference." % (
                         av['months'], av.get('debt_free_on'), _money(av.get('total_interest')),
                         sn.get('months'), _money(sn.get('total_interest')),
                         _money(dp.get('interest_saved_by_avalanche'))))
            # One line, not one per debt. The DEBTS section above already carries every
            # balance, rate and minimum; repeating them here spent a third of this section's
            # tokens restating the inventory instead of the plan.
            if len(av.get('order') or []) > 1:
                L.append("Payoff order: %s." % ' -> '.join(
                    '%s (month %d)' % (x['name'], x['months']) for x in av['order'][:6]))
        for d in (av.get('never_pays_off') or []):
            L.append("  %s NEVER pays off at this payment — the minimum is below the "
                     "interest it accrues, so the balance grows." % d['name'])
        # The largest option only: the relationship is monotonic and the model can
        # interpolate, so three rows of it bought nothing.
        w = (dp.get('what_if') or [])[-1:]
        if w:
            L.append("An extra %s/mo would finish %d months sooner and save %s of interest."
                     % (_money(w[0]['extra']), w[0]['months_sooner'],
                        _money(w[0]['interest_saved'])))

    cr = p.get('credit') or {}
    if cr.get('series') or (cr.get('utilization') or {}).get('cards'):
        L.append("\n== CREDIT ==")
        u = cr.get('utilization') or {}
        if u.get('pct') is not None:
            L.append("Revolving utilization %.0f%% (%s of %s across %d cards). %s to reach "
                     "30%%. Utilization is about a third of a score and re-reports each "
                     "statement, so it is the fastest lever available." % (
                         u['pct'], _money(u['total_balance']), _money(u['total_limit']),
                         len(u['cards']), _money(cr.get('paydown_to_30'))))
            for c in u['cards'][:5]:
                L.append("  %s: %s of %s (%.0f%%)" % (c['name'], _money(c['balance']),
                                                      _money(c['credit_limit']), c['pct']))
        for c in (u.get('cards_without_limit') or []):
            L.append("  %s: %s, credit limit NOT recorded so it is outside the ratio above"
                     % (c['name'], _money(c['balance'])))
        # Series are listed separately on purpose: they are not comparable to each other,
        # and a model given one merged number would reason about a trend that is an artefact.
        for sr in (cr.get('series') or []):
            L.append("  %s %s: %d (%s) on %s%s, %d readings since %s" % (
                sr['bureau'], sr['scale_label'], sr['latest'], sr['band'], sr['latest_on'],
                (', %+d since %s' % (sr['change'], sr['previous_on'])) if sr['change'] is not None else '',
                sr['readings'], sr['first_on']))
        if len(cr.get('series') or []) > 1:
            L.append("  (scores from different bureaus/models are not comparable to each "
                     "other — compare each series only against itself)")

    rec = p.get('recurring') or {}
    if rec.get('count'):
        L.append("\n== RECURRING CHARGES DETECTED IN THE LEDGER ==")
        L.append("%d repeating charges, %s/mo (%s/yr). %d of them are NOT declared as "
                 "bills, worth %s/yr — those are missing from the budget floor above." % (
                     rec['count'], _money(rec.get('monthly_total')),
                     _money(rec.get('annual_total')), rec.get('undeclared_count', 0),
                     _money(rec.get('undeclared_annual'))))
        for c in (rec.get('charges') or [])[:10]:
            L.append("  %s: %s %s, %d times since %s%s%s%s" % (
                c['label'], _money(c['typical_amount']), c['cadence'], c['occurrences'],
                c['first_seen'],
                '' if c.get('matched_bill_id') else ' [NOT a declared bill]',
                ' [PRICE UP %s]' % _money(c['price_change']) if c.get('price_increased') else '',
                ' [STOPPED, last %s]' % c['last_seen'] if c['status'] == 'stopped' else ''))

    if cash:
        L.append("\n== CASH FLOW (next %d days) ==" % cash.get('days', 60))
        L.append("Start %s -> end %s. Lowest point %s. In %s, out %s." % (
            _money(cash.get('starting_balance')), _money(cash.get('ending_balance')),
            _money(cash.get('lowest_balance')), _money(cash.get('total_in')),
            _money(cash.get('total_out'))))

    if tax:
        prof = p.get('tax_profile') or {}
        L.append("\n== HOUSEHOLD ==")
        L.append("Filing %s, household of %s: %s dependent(s) under 17, %s other. "
                 "Deduction used: %s (%s). State %s at %s%%." % (
                     tax.get('filing_status'), tax.get('household_size'),
                     tax.get('dependents_under_17'), tax.get('dependents_other'),
                     _money(tax.get('deduction_used')), tax.get('deduction_basis'),
                     tax.get('state'), tax.get('state_tax_rate')))
        L.append("Retirement: %s/yr traditional (pre-tax, reduces taxable wages) + %s/yr "
                 "Roth (post-tax, does NOT reduce taxable wages) — %s. Other pre-tax %s/yr." % (
                     _money(tax.get('pretax_retirement')), _money(tax.get('roth_retirement')),
                     tax.get('retirement_basis'), _money(prof.get('pretax_other_annual'))))
        if tax.get('match_tiers'):
            sched = ', '.join('%g%% of pay matched at %g%%' % (t['employee_pct'], t['match_pct'])
                              for t in tax['match_tiers'])
            L.append("Employer match schedule (tiered, applied in order): %s. Filling every "
                     "band needs a %s%% deferral and pays %s%% of pay. Currently deferring "
                     "%s%%, collecting %s/yr. %s This is employer money: it has no effect on "
                     "the tax owed, but it is real compensation." % (
                         sched, tax.get('deferral_for_full_match'), tax.get('full_match_pct'),
                         tax.get('total_deferral_pct'), _money(tax.get('employer_match')),
                         ('%s/yr is being left unclaimed.' % _money(tax.get('unclaimed_match')))
                         if tax.get('unclaimed_match') else 'The full match is being captured.'))
        if not p.get('tax_profile_saved'):
            L.append("NOTE: no household profile has been saved — the figures below assume a "
                     "single filer with no dependents and no pre-tax contributions. Say so "
                     "rather than treating them as settled.")
        L.append("\n== TAX ESTIMATE (%s, %s; %s brackets) ==" % (
            tax.get('year'), tax.get('filing_status'), tax.get('constants_vintage')))
        biz = tax.get('business')
        item = tax.get('itemized') or {}
        L.append("W2 wages %s, 1099 income %s%s. AGI %s. %s deduction %s%s. Schedule 1-A %s. "
                 "Taxable income %s. Federal tax %s before credits, less %s of credits = "
                 "%s income tax, plus %s self-employment tax = %s total." % (
                     _money(tax.get('w2_wages')), _money(tax.get('se_income')),
                     (', farm/business net %s (%s)' % (_money(biz['net']), biz['source'])) if biz else '',
                     _money(tax.get('agi')),
                     (tax.get('deduction_basis_return') or 'standard').capitalize(),
                     _money(tax.get('deduction_used_return')),
                     (' (mortgage interest %s, state and local taxes %s, charity %s)' % (
                         _money(item.get('mortgage_interest_personal')), _money(item.get('salt')),
                         _money(item.get('charitable_allowed'))))
                     if tax.get('deduction_basis_return') == 'itemized' else '',
                     _money((tax.get('schedule_1a') or {}).get('total')),
                     _money(tax.get('taxable_income_return')),
                     _money(tax.get('federal_income_tax_before_credits_return')),
                     _money(tax.get('credits')),
                     _money(tax.get('federal_income_tax_return')),
                     _money(tax.get('self_employment_tax_return')),
                     _money(tax.get('total_federal_tax'))))
        cg = tax.get('capital_gains')
        if cg:
            L.append("Realized capital gains this year: short-term %s, long-term %s, net %s. "
                     "%s Tax effect %s, already in the total above." % (
                         _money(cg['short_term']), _money(cg['long_term']), _money(cg['net']),
                         ('%s deducted against income (limit %s); %s carries forward.' % (
                             _money(cg['loss_deducted']), _money(cg['loss_limit']),
                             _money(cg['loss_carryforward'])))
                         if cg.get('loss_deducted') else 'Taxed as a gain.',
                         _money(tax.get('capital_gains_tax_effect'))))
        if tax.get('withholding_known'):
            bd = tax.get('balance_due') or 0
            L.append("Withheld %s (%s). %s %s." % (
                _money(tax.get('withheld')), tax.get('withholding_source'),
                'Balance due' if bd > 0 else 'Refund expected', _money(abs(bd))))
        else:
            L.append("Withholding: %s Do NOT present the total tax as a balance owed — the "
                     "amount already withheld is simply unknown." % tax.get('withholding_source'))
        if tax.get('state_tax'):
            L.append("Estimated %s state tax %s (flat %s%% approximation)." % (
                tax.get('state'), _money(tax.get('state_tax')), tax.get('state_tax_rate')))

    if obs:
        L.append("\n== FLAGGED BY THE SYSTEM (already computed — do not re-derive) ==")
        # Titles only, except for criticals. This section's job is to say WHICH facts the
        # deterministic layer already judged significant — the judgement is the part the
        # model cannot re-derive. The supporting numbers are duplication: "Food is over
        # budget, $555 against a $400 limit" restates a BUDGET vs ACTUAL line word for word,
        # and "liquid savings cover 0.3 months" appears verbatim under NET WORTH. Carrying
        # both cost a third of the briefing on every AI call and taught nothing extra.
        # Criticals keep their detail because acting on one should not require the model to
        # go looking for the number first.
        for x in obs[:14]:
            if x['severity'] == 'critical':
                L.append("  [CRITICAL] %s — %s" % (x['title'], x['detail']))
            else:
                L.append("  [%s] %s" % (x['severity'].upper(), x['title']))
        if len(obs) > 14:
            L.append("  (+%d further notes, omitted)" % (len(obs) - 14))

    return '\n'.join(L)


OVERVIEW_SYSTEM = (
    "You are a sharp, plain-spoken personal finance advisor reading someone's complete "
    "financial picture: net worth, income, debts, recurring bills, budget-vs-actual "
    "spending, a cash-flow projection and a federal tax estimate.\n\n"
    "The briefing ends with findings the system already computed deterministically. Trust "
    "them — do not recompute or contradict the arithmetic. Your job is judgment: what "
    "matters most, what it will cost to ignore, and precisely what to do next.\n\n"
    "Write for someone who wants the truth, not reassurance:\n"
    "- Lead with the single most consequential problem and say why it beats the others.\n"
    "- Use their actual numbers in every claim. Never say 'consider reducing spending' "
    "without naming the category and the dollar amount.\n"
    "- Connect modules the person may not have connected themselves: a thin cash buffer "
    "against a bill due before the next paycheck, an over-budget category against the "
    "interest that money could have killed, irregular income against an unfunded tax bill.\n"
    "- Rank actions by dollars saved, and be explicit about order and timing.\n"
    "- Say when something is FINE. If the picture is healthy, say so plainly rather than "
    "manufacturing a concern.\n"
    "- If the data is thin (no spending recorded, no budget set), say what to add and why "
    "it would change the answer, rather than guessing.\n\n"
    "8-14 sentences, no headers, no bullet lists, no preamble. End with exactly one line: "
    "this is general education, not licensed financial advice."
)


@app.route('/api/finance/ai-overview', methods=['POST'])
@require_api_auth
@require_ai_permission
def finance_ai_overview():
    """Deep AI read across the entire financial picture.

    Distinct from /api/finance/ai-read, which sees debts and net worth only. This one is
    handed everything, plus the deterministic findings, so its advice can span modules.
    Cached like every other read (Phase 0 cost controls); `deep` opts into the high-tier
    model for a genuinely consequential question.
    """
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        d = request.get_json(silent=True) or {}
        picture = _finance_full_picture(uid, month=d.get('month'))
        obs = _finance_observations(picture)
        facts = _overview_facts(picture, obs)
        question = (d.get('question') or '').strip()
        if question:
            facts += "\n\n== THE PERSON'S QUESTION ==\n%s\nAnswer it directly, in the " \
                     "context of everything above." % question
        out = cached_ai_read(uid, 'finance_overview', OVERVIEW_SYSTEM, facts,
                             ttl_minutes=180, max_tokens=900,
                             tier='high' if d.get('deep') else 'default',
                             refresh=bool(d.get('refresh')))
        if out.get('empty'):
            return jsonify({'empty': True, 'observations': obs,
                            'message': 'AI advisor is unavailable right now — the findings '
                                       'below are computed locally and still accurate.'}), 200
        out['observations'] = obs
        out['month'] = picture.get('month')
        return jsonify(out), 200
    except Exception as e:
        logger.error('finance ai-overview failed: %s', e, exc_info=True)
        return jsonify({'error': str(e), 'empty': True,
                        'message': 'Overview temporarily unavailable'}), 200


# ===================== TRADING SOP (Standard Operating Procedure) =====================

# Canonical, engine-readable SOP knobs. Phase 1 stores/edits/displays these; a later
# phase wires them into the recommendation + alerts engine. Every field is optional —
# a blank means "no rule". Keep keys stable; the UI and AI-generate both reference them.
SOP_RULE_FIELDS = {
    'risk_tolerance': "conservative | moderate | aggressive",
    'max_position_pct': "max % of portfolio in a single position",
    'min_price': "minimum share price ($) to consider",
    'min_market_cap_b': "minimum market cap ($ billions)",
    'max_chase_pct': "skip if already up more than this % from signal/entry",
    'earnings_blackout_days': "no new entry within this many trading days of earnings",
    'stop_loss_pct': "default stop-loss (% below entry)",
    'take_profit_pct': "default take-profit (% above entry)",
    'allowed_assets': "list: equity, option, crypto",
    'allowed_directions': "list: long, short",
    'sectors_avoid': "list of sectors to avoid",
    'max_positions': "max number of concurrent open positions",
}


def _sop_defaults():
    return {
        'risk_tolerance': 'moderate',
        'max_position_pct': None, 'min_price': None, 'min_market_cap_b': None,
        'max_chase_pct': None, 'earnings_blackout_days': None,
        'stop_loss_pct': None, 'take_profit_pct': None,
        'allowed_assets': ['equity'], 'allowed_directions': ['long'],
        'sectors_avoid': [], 'max_positions': None,
    }


def _clean_sop_rules(raw):
    """Coerce an incoming rules dict to the known schema; drop unknown keys."""
    raw = raw or {}
    out = {}
    for k in SOP_RULE_FIELDS:
        if k not in raw:
            continue
        v = raw[k]
        if v in ('', None):
            out[k] = None
        elif k in ('allowed_assets', 'allowed_directions', 'sectors_avoid'):
            out[k] = [str(x).strip().lower() for x in v] if isinstance(v, list) else [s.strip().lower() for s in str(v).split(',') if s.strip()]
        elif k == 'risk_tolerance':
            out[k] = str(v).strip().lower()
        elif k in ('earnings_blackout_days', 'max_positions'):
            try:
                out[k] = int(float(v))
            except (TypeError, ValueError):
                out[k] = None
        else:
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                out[k] = None
    return out


def _next_sop_version(user_id):
    latest = db.session.query(db.func.max(TradingSOP.version)).filter_by(user_id=user_id).scalar()
    return (latest or 0) + 1


@app.route('/api/sop', methods=['GET'])
@require_api_auth
def get_sop():
    """Return the user's active SOP plus their latest draft (if any) and the rule schema."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        active = TradingSOP.query.filter_by(user_id=user_id, status='active').order_by(TradingSOP.version.desc()).first()
        draft = TradingSOP.query.filter_by(user_id=user_id, status='draft').order_by(TradingSOP.updated_at.desc()).first()
        return jsonify({
            'active': active.to_dict() if active else None,
            'draft': draft.to_dict() if draft else None,
            'schema': SOP_RULE_FIELDS,
            'defaults': _sop_defaults(),
        })
    except Exception as e:
        logger.error(f"Error getting SOP: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/sop/history', methods=['GET'])
@require_api_auth
def get_sop_history():
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        rows = TradingSOP.query.filter_by(user_id=user_id).order_by(TradingSOP.version.desc()).all()
        return jsonify({'versions': [r.to_dict() for r in rows]})
    except Exception as e:
        logger.error(f"Error getting SOP history: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/sop', methods=['POST'])
@require_api_auth
def create_sop_draft():
    """Save a new SOP draft (from the editor or an accepted AI generation). Not applied until approved."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json() or {}
        draft = TradingSOP(
            user_id=user_id,
            version=_next_sop_version(user_id),
            status='draft',
            name=(data.get('name') or 'My Trading SOP').strip()[:120],
            rules=_clean_sop_rules(data.get('rules')),
            style=data.get('style') or {},
            doc=(data.get('doc') or '').strip() or None,
            source=data.get('source') if data.get('source') in ('manual', 'ai_generated') else 'manual',
        )
        db.session.add(draft)
        db.session.commit()
        return jsonify(draft.to_dict()), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error creating SOP draft: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/sop/<int:sid>', methods=['PUT'])
@require_api_auth
def update_sop_draft(sid):
    """Edit a draft in place. Active/archived versions are immutable — edit produces a new draft via POST."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        sop = TradingSOP.query.filter_by(id=sid, user_id=user_id).first()
        if not sop:
            return jsonify({'error': 'Not found'}), 404
        if sop.status != 'draft':
            return jsonify({'error': 'Only drafts can be edited; approve creates an immutable version'}), 400
        data = request.get_json() or {}
        if 'name' in data:
            sop.name = (data.get('name') or 'My Trading SOP').strip()[:120]
        if 'rules' in data:
            sop.rules = _clean_sop_rules(data.get('rules'))
        if 'doc' in data:
            sop.doc = (data.get('doc') or '').strip() or None
        if 'style' in data:
            sop.style = data.get('style') or {}
        db.session.commit()
        return jsonify(sop.to_dict())
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error updating SOP draft: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/sop/<int:sid>', methods=['DELETE'])
@require_api_auth
def delete_sop(sid):
    """Delete a draft or an archived version. The active SOP cannot be deleted (approve another first)."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        sop = TradingSOP.query.filter_by(id=sid, user_id=user_id).first()
        if not sop:
            return jsonify({'error': 'Not found'}), 404
        if sop.status == 'active':
            return jsonify({'error': 'Cannot delete the active SOP'}), 400
        db.session.delete(sop)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting SOP: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/sop/<int:sid>/approve', methods=['POST'])
@require_api_auth
def approve_sop(sid):
    """Activate a draft or re-activate an archived version. Archives the prior active one."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        sop = TradingSOP.query.filter_by(id=sid, user_id=user_id).first()
        if not sop:
            return jsonify({'error': 'Not found'}), 404
        if sop.status == 'active':
            return jsonify(sop.to_dict())  # already active, no-op
        # Archive any currently-active SOP for this user.
        TradingSOP.query.filter_by(user_id=user_id, status='active').update({'status': 'archived'})
        sop.status = 'active'
        sop.activated_at = datetime.utcnow()
        db.session.commit()
        return jsonify(sop.to_dict())
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error approving SOP: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


def _format_sop_for_ai(sop_dict):
    """Render an SOP dict as compact facts for an AI prompt."""
    r = sop_dict.get('rules') or {}
    lines = [f"Name: {sop_dict.get('name')}"]
    label = {
        'risk_tolerance': 'Risk tolerance', 'max_position_pct': 'Max position %',
        'min_price': 'Min share price $', 'min_market_cap_b': 'Min market cap $B',
        'max_chase_pct': 'Max chase %', 'earnings_blackout_days': 'Earnings blackout (td)',
        'stop_loss_pct': 'Default stop-loss %', 'take_profit_pct': 'Default take-profit %',
        'allowed_assets': 'Allowed assets', 'allowed_directions': 'Allowed directions',
        'sectors_avoid': 'Sectors avoided', 'max_positions': 'Max concurrent positions',
    }
    for k in SOP_RULE_FIELDS:
        v = r.get(k)
        if v in (None, '', [], {}):
            continue
        lines.append(f"{label.get(k, k)}: {', '.join(map(str, v)) if isinstance(v, list) else v}")
    if sop_dict.get('doc'):
        lines.append(f"Notes/free-form policy:\n{sop_dict['doc']}")
    return "\n".join(lines)


@app.route('/api/sop/ai-review', methods=['POST'])
@require_api_auth
@require_ai_permission
def sop_ai_review():
    """AI critique of an SOP (the active one, or a posted draft). Returns recommendations; no mutation."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json() or {}
        if data.get('rules') is not None or data.get('doc') is not None:
            sop_dict = {'name': data.get('name') or 'My Trading SOP',
                        'rules': _clean_sop_rules(data.get('rules')), 'doc': data.get('doc') or ''}
        else:
            active = TradingSOP.query.filter_by(user_id=user_id, status='active').order_by(TradingSOP.version.desc()).first()
            if not active:
                return jsonify({'empty': True, 'message': 'No active SOP to review yet.'}), 200
            sop_dict = active.to_dict()
        facts = _format_sop_for_ai(sop_dict)
        system = (
            "You are a seasoned trading coach and risk manager reviewing a trader's written Standard Operating "
            "Procedure (SOP) — their personal rulebook. Give a candid, specific 5-8 sentence review: what's solid, "
            "what's missing or risky (e.g. no position-size cap, no stop discipline, no earnings-blackout, vague "
            "entry/exit criteria, over-concentration), and 2-3 concrete improvements phrased as rules they could add. "
            "Respect their stated risk tolerance and style — don't push them toward more risk. If the SOP is strong, "
            "say so plainly rather than inventing problems. End with one sentence: this is process feedback, not "
            "individualized investment advice."
        )
        read = claude_analyzer.read(system, facts, max_tokens=650)
        engine = 'claude' if read else None
        if not read:
            read = gemini_analyzer.read(system, facts)
            engine = 'gemini' if read else None
        if not read:
            return jsonify({'empty': True, 'message': 'AI review is unavailable right now.'}), 200
        return jsonify({'review': read.strip(), 'engine': engine}), 200
    except Exception as e:
        logger.error(f"Error in SOP ai-review: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'AI review temporarily unavailable'}), 200


@app.route('/api/sop/generate', methods=['POST'])
@require_api_auth
@require_ai_permission
def generate_sop():
    """AI-generate an SOP DRAFT from a short questionnaire. Returns the draft — NOT applied until approved."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        answers = (request.get_json() or {}).get('answers') or {}
        # Render the questionnaire answers as facts.
        q_facts = "\n".join(f"- {k.replace('_', ' ')}: {v}" for k, v in answers.items() if v not in ('', None, []))
        schema_desc = "\n".join(f"  {k}: {desc}" for k, desc in SOP_RULE_FIELDS.items())
        system = (
            "You are a trading coach turning a trader's answers into a concrete Standard Operating Procedure (SOP). "
            "Return ONLY a JSON object (no prose, no markdown fences) with exactly two top-level keys: \"rules\" and "
            "\"doc\". \"rules\" is an object using ONLY these keys (omit any you can't infer; use null for unknown "
            "numeric fields, and lists for the list fields):\n" + schema_desc + "\n"
            "\"doc\" is a clear, human-readable SOP in markdown (3-7 short sections: objective, universe/filters, "
            "entry criteria, position sizing, risk management/stops, exit rules, and what to avoid) that is consistent "
            "with the rules and the trader's stated style and risk tolerance. Be specific and disciplined; prefer "
            "conservative defaults when the trader is unsure. Do not recommend specific securities."
        )
        facts = f"Trader's answers:\n{q_facts}\n\nProduce the SOP now as JSON."
        raw = claude_analyzer.read(system, facts, max_tokens=1400)
        engine = 'claude' if raw else None
        if not raw:
            raw = gemini_analyzer.read(system, facts)
            engine = 'gemini' if raw else None
        if not raw:
            return jsonify({'empty': True, 'message': 'AI SOP generation is unavailable right now.'}), 200

        rules, doc = {}, None
        try:
            txt = raw.strip()
            if txt.startswith('```'):
                txt = txt.split('```', 2)[1]
                if txt.lstrip().lower().startswith('json'):
                    txt = txt.lstrip()[4:]
            start, end = txt.find('{'), txt.rfind('}')
            parsed = json.loads(txt[start:end + 1]) if start != -1 and end != -1 else {}
            rules = _clean_sop_rules(parsed.get('rules'))
            doc = (parsed.get('doc') or '').strip() or None
        except Exception as pe:
            logger.warning(f"SOP generate: JSON parse failed ({pe}); returning raw as doc")
            doc = raw.strip()

        # Persist as a draft so the user can review, tweak, then approve.
        draft = TradingSOP(
            user_id=user_id, version=_next_sop_version(user_id), status='draft',
            name=(answers.get('name') or 'AI-Generated SOP')[:120],
            rules=rules, style=answers, doc=doc, source='ai_generated',
        )
        db.session.add(draft)
        db.session.commit()
        result = draft.to_dict()
        result['engine'] = engine
        return jsonify(result), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error generating SOP: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


# ---- Phase 4: the SOP drives the app — audit holdings against the active SOP ----

def _sop_asset_class(asset_type, symbol):
    at = (asset_type or '').lower()
    if at == 'crypto' or (symbol or '').upper().endswith('-USD'):
        return 'crypto'
    if at == 'option':
        return 'option'
    return 'equity'  # stock / etf


def _sop_compliance(user_id, account_id=None):
    """Audit the user's holdings against their ACTIVE SOP. Uses stored holding data
    (position size, price floor, asset type, stop-loss/take-profit, position count).
    Cap/sector/earnings/chase are entry-time or need live data — not audited here."""
    sop = TradingSOP.query.filter_by(user_id=user_id, status='active').order_by(TradingSOP.version.desc()).first()
    if not sop:
        return {'has_sop': False}
    rules = sop.rules or {}
    q = Portfolio.query.filter_by(user_id=user_id)
    if account_id:
        q = q.filter_by(account_id=account_id)
    holdings = q.all()

    def hval(h):
        px = float(h.current_price) if h.current_price else float(h.average_cost or 0)
        return px * float(h.quantity or 0)
    total = sum(hval(h) for h in holdings) or 0.0

    allowed_assets = set(rules.get('allowed_assets') or [])
    max_pos_pct = rules.get('max_position_pct')
    min_price = rules.get('min_price')
    stop_pct = rules.get('stop_loss_pct')
    tp_pct = rules.get('take_profit_pct')

    flagged = []
    for h in holdings:
        px = float(h.current_price) if h.current_price else float(h.average_cost or 0)
        cost = float(h.average_cost or 0)
        val = hval(h)
        weight = (val / total * 100) if total else 0
        pnl_pct = ((px - cost) / cost * 100) if cost else 0
        aclass = _sop_asset_class(h.asset_type, h.symbol)
        breaches = []
        if allowed_assets and aclass not in allowed_assets:
            breaches.append({'rule': 'allowed_assets', 'severity': 'high',
                             'detail': f'{aclass} not permitted (SOP allows {", ".join(sorted(allowed_assets))})'})
        if max_pos_pct and weight > float(max_pos_pct) + 1e-9:
            breaches.append({'rule': 'max_position_pct', 'severity': 'high',
                             'detail': f'{weight:.1f}% of portfolio exceeds your {max_pos_pct}% cap'})
        if min_price and px and px < float(min_price):
            breaches.append({'rule': 'min_price', 'severity': 'medium',
                             'detail': f'${px:.2f} is below your ${min_price} price floor'})
        if stop_pct and cost and pnl_pct <= -float(stop_pct):
            breaches.append({'rule': 'stop_loss', 'severity': 'high',
                             'detail': f'down {pnl_pct:.1f}% — past your {stop_pct}% stop; SOP says exit full'})
        if tp_pct and cost and pnl_pct >= float(tp_pct):
            breaches.append({'rule': 'take_profit', 'severity': 'medium',
                             'detail': f'up {pnl_pct:.1f}% — at/above your {tp_pct}% take-profit target'})
        if breaches:
            flagged.append({'symbol': h.symbol, 'account_id': h.account_id,
                            'weight': round(weight, 1), 'pnl_pct': round(pnl_pct, 1),
                            'value': round(val, 2), 'asset_class': aclass, 'breaches': breaches})

    portfolio_breaches = []
    maxp = rules.get('max_positions')
    if maxp and len(holdings) > int(maxp):
        portfolio_breaches.append({'rule': 'max_positions', 'severity': 'medium',
                                   'detail': f'{len(holdings)} open positions exceeds your {maxp}-position cap'})

    total_breaches = sum(len(f['breaches']) for f in flagged) + len(portfolio_breaches)
    return {
        'has_sop': True,
        'sop_name': sop.name,
        'sop_version': sop.version,
        'summary': {
            'positions': len(holdings),
            'flagged_positions': len(flagged),
            'total_breaches': total_breaches,
            'compliant': total_breaches == 0,
        },
        'holdings': sorted(flagged, key=lambda f: (-max((1 if b['severity'] == 'high' else 0) for b in f['breaches']), -len(f['breaches']))),
        'portfolio_breaches': portfolio_breaches,
        'audited_rules': ['allowed_assets', 'max_position_pct', 'min_price', 'stop_loss', 'take_profit', 'max_positions'],
        'note': 'Audited against stored holding prices — open the Portfolio first to refresh them. Market-cap, sector, earnings-blackout and chase are entry-time rules and are not audited on existing holdings.',
    }


@app.route('/api/sop/compliance', methods=['GET'])
@require_api_auth
def sop_compliance():
    """Live audit of holdings vs the active SOP. Optional ?account_id= to scope it."""
    try:
        uid = _get_current_user_id()
        if not uid:
            return jsonify({'error': 'Authentication required'}), 401
        account_id = request.args.get('account_id', type=int)
        return jsonify(_sop_compliance(uid, account_id))
    except Exception as e:
        logger.error(f"Error in SOP compliance: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


def _paper_strategy_list(user_id):
    rows = db.session.query(PaperTrade.strategy).filter_by(user_id=user_id).distinct().all()
    return sorted({(r[0] or 'default') for r in rows})


def _paper_price(symbol):
    """Latest market price for a symbol (last daily close). None if unavailable."""
    try:
        data = data_fetcher.fetch_stock_data(symbol, period='1d')
        if data is not None and not data.empty:
            return float(data.iloc[-1]['Close'])
    except Exception as e:
        logger.debug(f"_paper_price({symbol}) failed: {e}")
    return None


def _lazy_fill_pending(user_id):
    """Fill any of the user's pending paper orders whose limit has been crossed.
    Runs opportunistically when the user views the page; the background monitor
    also fills them so it works while the page is closed. Returns count filled."""
    try:
        pend = PaperTrade.query.filter_by(user_id=user_id, status='pending').all()
        if not pend:
            return 0
        prices, filled = {}, 0
        for o in pend:
            if o.symbol not in prices:
                prices[o.symbol] = _paper_price(o.symbol)
            px = prices[o.symbol]
            if px is not None and o.fills_at(px):
                o.fill()
                filled += 1
        if filled:
            db.session.commit()
        return filled
    except Exception as e:
        db.session.rollback()
        logger.warning(f"lazy pending-fill failed for user {user_id}: {e}")
        return 0


@app.route('/api/paper/trades', methods=['GET'])
@require_api_auth
def get_paper_trades():
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        _lazy_fill_pending(user_id)  # process any crossed limit orders first
        q = PaperTrade.query.filter_by(user_id=user_id)
        status = request.args.get('status')
        if status in ('open', 'closed', 'pending'):
            q = q.filter_by(status=status)
        strategy = request.args.get('strategy')
        if strategy:
            q = q.filter_by(strategy=strategy)
        trades = q.order_by(PaperTrade.entry_at.desc()).all()
        return jsonify({'trades': [t.to_dict() for t in trades]})
    except Exception as e:
        logger.error(f"Error listing paper trades: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/paper/pending', methods=['POST'])
@require_api_auth
def create_pending_order():
    """Create a pending limit order. It fills into an open position when the symbol's
    price crosses limit_price. trigger_side is derived from limit vs. current price:
    a limit below market waits for a drop ('below'); a limit above waits for a rise ('above')."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json() or {}
        symbol = (data.get('symbol') or '').upper().strip()
        if not symbol or data.get('limit_price') in (None, ''):
            return jsonify({'error': 'symbol and limit_price are required'}), 400
        limit_price = float(data['limit_price'])  # trigger level on the underlying
        market = _paper_price(symbol)
        if market is None:
            return jsonify({'error': f'Could not get a market price for {symbol} to place the order'}), 400
        trigger_side = 'below' if limit_price <= market else 'above'
        direction = (data.get('direction') or 'long').lower()
        kind = (data.get('kind') or 'stock').lower()
        kind = kind if kind in ('option', 'stock') else 'stock'
        # For options, the recorded entry is the PREMIUM (the underlying only triggers).
        if kind == 'option':
            if data.get('entry_premium') in (None, ''):
                return jsonify({'error': 'entry_premium (the option price you would pay) is required for option orders'}), 400
            entry = float(data['entry_premium'])
        else:
            entry = limit_price
        o = PaperTrade(
            user_id=user_id, symbol=symbol,
            strategy=(data.get('strategy') or 'default').strip()[:60] or 'default',
            kind=kind,
            direction=direction if direction in ('call', 'put', 'long', 'short') else 'long',
            contracts=float(data.get('contracts') or 1),
            entry_price=entry,                # stock: = trigger; option: = premium (kept on fill)
            limit_price=limit_price, trigger_side=trigger_side,
            target_price=float(data['target_price']) if data.get('target_price') not in (None, '') else None,
            stop_price=float(data['stop_price']) if data.get('stop_price') not in (None, '') else None,
            fees=float(data.get('fees') or 0),
            notes=data.get('notes'),
            status='pending',
        )
        db.session.add(o)
        db.session.commit()
        # If the price is already at/through the limit, fill immediately.
        if o.fills_at(market):
            o.fill()
            db.session.commit()
        result = o.to_dict()
        result['market_price'] = round(market, 4)
        return jsonify(result), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error creating pending order: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/paper/trades', methods=['POST'])
@require_api_auth
def create_paper_trade():
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json() or {}
        symbol = (data.get('symbol') or '').upper().strip()
        if not symbol or data.get('entry_price') in (None, ''):
            return jsonify({'error': 'symbol and entry_price are required'}), 400
        kind = (data.get('kind') or 'option').lower()
        direction = (data.get('direction') or 'call').lower()
        t = PaperTrade(
            user_id=user_id, symbol=symbol,
            strategy=(data.get('strategy') or 'default').strip()[:60] or 'default',
            kind=kind if kind in ('option', 'stock') else 'option',
            direction=direction if direction in ('call', 'put', 'long', 'short') else 'call',
            contracts=float(data.get('contracts') or 1),
            entry_price=float(data.get('entry_price')),
            entry_at=_parse_txn_date(data.get('entry_at')) or datetime.utcnow(),
            target_price=float(data['target_price']) if data.get('target_price') not in (None, '') else None,
            stop_price=float(data['stop_price']) if data.get('stop_price') not in (None, '') else None,
            fees=float(data.get('fees') or 0),
            notes=data.get('notes'),
            status='open',
        )
        if data.get('exit_price') not in (None, ''):  # log a completed trade in one shot
            t.exit_price = float(data['exit_price'])
            t.exit_at = _parse_txn_date(data.get('exit_at')) or datetime.utcnow()
            t.status = 'closed'
        db.session.add(t)
        db.session.commit()
        return jsonify(t.to_dict()), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error creating paper trade: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/paper/trades/<int:tid>', methods=['PUT'])
@require_api_auth
def update_paper_trade(tid):
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        t = PaperTrade.query.filter_by(id=tid, user_id=user_id).first()
        if not t:
            return jsonify({'error': 'Not found'}), 404
        data = request.get_json() or {}
        if data.get('exit_price') not in (None, ''):  # close the trade
            t.exit_price = float(data['exit_price'])
            t.exit_at = _parse_txn_date(data.get('exit_at')) or datetime.utcnow()
            t.status = 'closed'
        for f in ('target_price', 'stop_price', 'fees'):
            if f in data and data[f] not in (None, ''):
                setattr(t, f, float(data[f]))
        if 'notes' in data:
            t.notes = data['notes']
        if 'strategy' in data and data['strategy']:
            t.strategy = str(data['strategy']).strip()[:60]
        db.session.commit()
        return jsonify(t.to_dict())
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error updating paper trade: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/paper/trades/<int:tid>', methods=['DELETE'])
@require_api_auth
def delete_paper_trade(tid):
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        t = PaperTrade.query.filter_by(id=tid, user_id=user_id).first()
        if not t:
            return jsonify({'error': 'Not found'}), 404
        db.session.delete(t)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting paper trade: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/paper/stats', methods=['GET'])
@require_api_auth
def get_paper_stats():
    """Expectancy stats over closed paper trades — the honest edge test."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        _lazy_fill_pending(user_id)
        strategy = request.args.get('strategy')
        q = PaperTrade.query.filter_by(user_id=user_id, status='closed')
        if strategy:
            q = q.filter_by(strategy=strategy)
        trades = q.order_by(PaperTrade.exit_at.asc()).all()
        pnls = [t.pnl() for t in trades if t.pnl() is not None]
        open_count = PaperTrade.query.filter_by(user_id=user_id, status='open').count()
        pending_count = PaperTrade.query.filter_by(user_id=user_id, status='pending').count()
        strategies = _paper_strategy_list(user_id)
        n = len(pnls)
        if n == 0:
            return jsonify({'summary': {'count': 0}, 'strategies': strategies, 'open_count': open_count, 'pending_count': pending_count})
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        gross_win = sum(wins)
        gross_loss = sum(losses)
        net = round(sum(pnls), 2)
        eq = peak = mdd = 0.0
        for p in pnls:
            eq += p
            peak = max(peak, eq)
            mdd = min(mdd, eq - peak)
        holds = [t.hold_minutes() for t in trades if t.hold_minutes() is not None]
        summary = {
            'count': n,
            'wins': len(wins), 'losses': len(losses),
            'win_rate': round(len(wins) / n * 100, 1),
            'avg_win': round(gross_win / len(wins), 2) if wins else 0,
            'avg_loss': round(gross_loss / len(losses), 2) if losses else 0,
            'expectancy': round(net / n, 2),
            'profit_factor': round(gross_win / abs(gross_loss), 2) if gross_loss else None,
            'net_pnl': net,
            'max_drawdown': round(mdd, 2),
            'best': round(max(pnls), 2), 'worst': round(min(pnls), 2),
            'avg_hold_min': round(sum(holds) / len(holds), 1) if holds else None,
            'total_fees': round(sum(float(t.fees or 0) for t in trades), 2),
        }
        return jsonify({'summary': summary, 'strategies': strategies, 'open_count': open_count, 'pending_count': pending_count})
    except Exception as e:
        logger.error(f"Error computing paper stats: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/tax/realized', methods=['GET'])
@require_api_auth
def get_tax_realized():
    """Realized capital gains for a tax year, split short-term / long-term.

    Query params: year (YYYY), account_id (int), method (fifo|lifo|hifo).
    Tax-advantaged accounts are excluded automatically.
    """
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        year = request.args.get('year', type=int)
        account_id = request.args.get('account_id', type=int)
        method = request.args.get('method', 'fifo')
        result = tax_analyzer.realized_gains(user_id, year=year, account_id=account_id, method=method)
        return jsonify(result), 200
    except Exception as e:
        logger.error(f"Error in tax realized gains: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/tax/harvest', methods=['GET'])
@require_api_auth
def get_tax_harvest():
    """Tax-loss harvesting candidates — unrealized losers with wash-sale /
    IPO-lock flags and short/long classification."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        return jsonify(tax_analyzer.harvest_candidates(user_id)), 200
    except Exception as e:
        logger.error(f"Error in tax harvest: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/tax/lt-threshold', methods=['GET'])
@require_api_auth
def get_tax_lt_threshold():
    """Short-term gain positions approaching the 1-year long-term mark."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        return jsonify(tax_analyzer.lt_threshold(user_id)), 200
    except Exception as e:
        logger.error(f"Error in tax lt-threshold: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/tax/export/8949', methods=['GET'])
@require_api_auth
def export_tax_8949():
    """Realized gains as a Form 8949-style CSV (TurboTax-friendly), split into
    Part I (short-term) and Part II (long-term) with subtotals."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        year = request.args.get('year', type=int)
        account_id = request.args.get('account_id', type=int)
        method = request.args.get('method', 'fifo')
        result = tax_analyzer.realized_gains(user_id, year=year, account_id=account_id, method=method)
        disposals = result.get('disposals', [])

        from flask import make_response
        import csv
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['Description (a)', 'Date Acquired (b)', 'Date Sold (c)',
                    'Proceeds (d)', 'Cost Basis (e)', 'Gain/Loss (h)',
                    'Term', 'Account', 'Basis quality'])

        def _section(rows, label, part):
            if not rows:
                return
            w.writerow([])
            w.writerow([f'=== {label} — Form 8949 Part {part} ==='])
            for d in rows:
                w.writerow([
                    f"{d['quantity']} sh {d['symbol']}",
                    d.get('acquired_date') or '', d.get('sold_date') or '',
                    f"{d['proceeds']:.2f}", f"{d['basis']:.2f}", f"{d['gain']:.2f}",
                    'Long-term' if d['term'] == 'long' else 'Short-term',
                    d.get('account_name') or '',
                    'estimated' if d.get('estimated') else 'actual',
                ])
            w.writerow(['TOTAL ' + label, '', '',
                        f"{sum(d['proceeds'] for d in rows):.2f}",
                        f"{sum(d['basis'] for d in rows):.2f}",
                        f"{sum(d['gain'] for d in rows):.2f}", '', '', ''])

        _section([d for d in disposals if d['term'] == 'short'], 'Short-Term', 'I')
        _section([d for d in disposals if d['term'] == 'long'], 'Long-Term', 'II')

        resp = make_response(buf.getvalue())
        resp.headers['Content-Type'] = 'text/csv'
        resp.headers['Content-Disposition'] = f'attachment; filename=form8949_{year or "all"}.csv'
        return resp
    except Exception as e:
        logger.error(f"Error exporting 8949: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/tax/ai-read', methods=['GET'])
@require_api_auth
@require_ai_permission
def get_tax_ai_read():
    """Plain-English read of the whole tax picture — realized, harvestable
    losses, and positions approaching long-term. Claude primary → Gemini →
    local LLM fallback."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        year = request.args.get('year', type=int) or datetime.now().year
        realized = tax_analyzer.realized_gains(user_id, year=year)
        harvest = tax_analyzer.harvest_candidates(user_id)
        lt = tax_analyzer.lt_threshold(user_id)
        rs, hs, ls = realized['summary'], harvest['summary'], lt['summary']
        top_harvest = [c for c in harvest['candidates'] if c['harvestable']][:4]
        top_lt = lt['positions'][:3]

        facts = (
            f"Tax year: {year}\n"
            f"REALIZED so far: short-term {rs['short_term']['gain']}, long-term {rs['long_term']['gain']}, "
            f"total {rs['total_gain']} across {rs['disposal_count']} sales.\n"
            f"HARVESTABLE unrealized losses: {hs['harvestable_loss']} total (short-term {hs['harvestable_short']}, "
            f"long-term {hs['harvestable_long']}); {hs['harvestable_count']} positions harvestable, "
            f"{hs['blocked_count']} blocked by wash-sale or IPO-lock.\n"
            "Top harvestable positions: "
            + (", ".join(f"{c['symbol']} {c['unrealized_loss']} ({c['term']})" for c in top_harvest) or "none")
            + "\n"
            f"APPROACHING LONG-TERM: {ls['count']} short-term gain positions, {ls['within_90_count']} cross within 90 days.\n"
            "Soonest crossings: "
            + (", ".join(f"{r['symbol']} gain {r['unrealized_gain']} in {r['days_to_lt']}d" for r in top_lt) or "none")
            + "\n"
        )
        system = (
            "You are a sharp, plain-spoken tax-aware portfolio analyst. Given the owner's realized gains, "
            "harvestable unrealized losses, and positions approaching long-term status for the tax year, write a "
            "4-6 sentence read: where they stand on realized gains/losses, the single most useful tax-loss "
            "harvesting move (respecting the wash-sale and locked caveats), and any position worth holding a bit "
            "longer for long-term treatment. Be specific with the numbers. Note when realized losses already "
            "exceed likely gains, so extra harvesting mostly builds carryforward (losses offset gains, then up to "
            "$3,000 of ordinary income per year, then carry forward). Do NOT recommend buying or selling specific "
            "securities as investments. End by noting this is informational, not tax advice — reconcile with the "
            "actual 1099s and a CPA."
        )

        refresh = request.args.get('refresh') == '1'
        out = cached_ai_read(user_id, 'tax', system, facts,
                             ttl_minutes=360, max_tokens=700, refresh=refresh)
        if out.get('empty'):
            return jsonify({'empty': True, 'message': 'AI tax read unavailable right now.'}), 200
        out['year'] = year
        return jsonify(out), 200
    except Exception as e:
        logger.error(f"Error in tax ai-read: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'AI tax read temporarily unavailable'}), 200


@app.route('/api/tax/years', methods=['GET'])
@require_api_auth
def get_tax_years():
    """Tax years that have realized (sell) activity."""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        return jsonify({'years': tax_analyzer.available_years(user_id)}), 200
    except Exception as e:
        logger.error(f"Error in tax years: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


# ===================== TAX DOCUMENTS + INCOME-TAX ESTIMATE (Phase 3) =====================

TAX_DOC_TYPES = {'W2', '1099-NEC', '1099-MISC', '1099-INT', '1099-DIV', '1099-B', '1098', 'receipt', 'other'}
ALLOWED_DOC_MIMES = {'application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp'}


def _tax_doc_extract(doc):
    """Vision-read a stored W2/1099/receipt via Claude and return extracted fields (or None).
    Cached by file hash so re-extraction of the same file costs nothing."""
    if not doc.data or doc.content_type not in ALLOWED_DOC_MIMES:
        return None
    input_hash = hashlib.sha256(f"{doc.doc_type}\x1f".encode() + doc.data).hexdigest()
    now = datetime.utcnow()
    try:
        hit = (AIInsight.query.filter_by(user_id=doc.user_id, kind='taxdoc_extract', input_hash=input_hash)
               .filter(AIInsight.expires_at > now).first())
        if hit:
            return json.loads(hit.content)
    except Exception:
        pass
    system = ("You are a precise tax-document data extractor. Read the attached document and return ONLY a compact "
              "JSON object — no prose, no markdown code fences.")
    if doc.doc_type == 'receipt':
        prompt = ('Extract this receipt as JSON with keys: merchant (string), date (YYYY-MM-DD or null), '
                  'amount (number: the total), category (one of housing, utilities, transportation, insurance, food, '
                  'healthcare, subscriptions, entertainment, personal, other), tax_deductible (true or false, best guess), '
                  'card_last4 (string: the last FOUR digits of the card used, often shown as "****1234" or '
                  '"XXXX1234" near the payment line; null if paid in cash or not printed). '
                  'Return only the JSON object.')
    else:
        prompt = ('Extract this US tax form as JSON with keys: form_type (e.g. "W-2","1099-NEC"), tax_year (integer or null), '
                  'issuer (employer or payer name), wages (number: W-2 box 1 wages, or the 1099 income amount), '
                  'federal_income_tax_withheld (number: W-2 box 2, or 1099 withholding; 0 if none). '
                  'Use 0 for any missing number. Return only the JSON object.')
    import doc_crypto
    try:
        payload = doc_crypto.document_bytes(doc)
    except doc_crypto.DocumentCryptoError as e:
        logger.error('document %s could not be decrypted for extraction: %s', doc.id, e)
        return None
    raw = claude_analyzer.read_document(system, prompt, payload, doc.content_type, max_tokens=500)
    if not raw:
        return None
    txt = raw.strip()
    try:
        data = json.loads(txt[txt.find('{'):txt.rfind('}') + 1])
    except Exception as e:
        logger.warning(f"tax doc extract JSON parse failed: {e}")
        return None
    try:
        db.session.add(AIInsight(user_id=doc.user_id, kind='taxdoc_extract', input_hash=input_hash,
                                 engine='claude', model=claude_analyzer.model, content=json.dumps(data),
                                 created_at=now, expires_at=now + timedelta(days=365)))
        db.session.commit()
    except Exception:
        db.session.rollback()
    return data


def _num(data, *keys):
    for k in keys:
        v = data.get(k)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v.replace(',', '').replace('$', '').strip())
            except ValueError:
                pass
    return None


def _apply_extracted_to_doc(doc, data):
    """Map extracted JSON onto the doc's structured columns (wages/withheld or receipt fields)."""
    if not isinstance(data, dict):
        return
    doc.extracted = data
    if doc.doc_type == 'receipt':
        a = _num(data, 'amount', 'total')
        if a is not None:
            doc.amount = a
        if data.get('merchant'):
            doc.merchant = str(data['merchant'])[:160]
        if data.get('category'):
            doc.category = str(data['category'])[:50]
        if isinstance(data.get('tax_deductible'), bool):
            doc.deductible = data['tax_deductible']
        # Keep only four digits: models return "****1234", "x1234" and "1234" about equally.
        last4 = ''.join(ch for ch in str(data.get('card_last4') or '') if ch.isdigit())
        if len(last4) >= 4:
            doc.card_last4 = last4[-4:]
        d = _parse_csv_date(data.get('date'))
        if d:
            doc.purchase_date = d
    else:
        w = _num(data, 'wages', 'box1', 'income', 'amount')
        if w is not None:
            doc.wages = w
        fw = _num(data, 'federal_income_tax_withheld', 'withheld', 'box2', 'federal_withholding')
        if fw is not None:
            doc.fed_withheld = fw
        if data.get('issuer') and not doc.issuer:
            doc.issuer = str(data['issuer'])[:160]
        if isinstance(data.get('tax_year'), int) and not doc.tax_year:
            doc.tax_year = data['tax_year']


@app.route('/api/tax/documents', methods=['GET', 'POST'])
@require_api_auth
def tax_documents():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if request.method == 'GET':
        q = TaxDocument.query.filter(_visible(TaxDocument, uid))
        yr = request.args.get('year', type=int)
        if yr:
            q = q.filter_by(tax_year=yr)
        rows = q.order_by(TaxDocument.uploaded_at.desc()).all()
        return jsonify({'documents': [d.to_dict() for d in rows]})
    # POST — multipart upload
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify({'error': 'file is required'}), 400
    ctype = (f.mimetype or '').lower()
    if ctype not in ALLOWED_DOC_MIMES:
        return jsonify({'error': f'unsupported type {ctype}; use PDF or image'}), 400
    from werkzeug.utils import secure_filename
    blob = f.read()
    if not blob:
        return jsonify({'error': 'empty file'}), 400
    # These files carry Social Security numbers and the storage beneath them is not
    # encrypted, so refusing the upload is the correct failure: storing one in the clear
    # would be a silent, permanent exposure, whereas this is recoverable by setting a key.
    import doc_crypto
    if not doc_crypto.encryption_ready():
        return jsonify({'error': 'Document storage encryption is not configured, so uploads '
                                 'are refused. Set DOC_ENCRYPTION_KEY.',
                        'code': 'encryption_unavailable'}), 503
    form = request.form
    dt = (form.get('doc_type') or 'other')
    doc = TaxDocument(
        user_id=uid, data=doc_crypto.encrypt_document(blob), data_encrypted=True,
        size=len(blob), content_type=ctype,
        filename=secure_filename(f.filename)[:255],
        doc_type=dt if dt in TAX_DOC_TYPES else 'other',
        tax_year=(form.get('tax_year', type=int) or datetime.now().year),
        issuer=(form.get('issuer') or None),
        notes=(form.get('notes') or None),
    )
    db.session.add(doc)
    db.session.commit()
    # Best-effort auto-extract unless the client opts out (?extract=0) or lacks the AI
    # permission — the document is still stored either way, just not read automatically.
    if form.get('extract') != '0' and _can_use_ai():
        try:
            data = _tax_doc_extract(doc)
            if data:
                _apply_extracted_to_doc(doc, data)
                db.session.commit()
        except Exception as e:
            logger.warning(f"auto-extract failed for doc {doc.id}: {e}")
    return jsonify(doc.to_dict()), 201


@app.route('/api/tax/documents/<int:did>', methods=['PUT', 'DELETE'])
@require_api_auth
def tax_document_modify(did):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    doc = _get_editable(TaxDocument, did, uid)
    if not doc:
        return jsonify({'error': 'Not found'}), 404
    if request.method == 'DELETE':
        db.session.delete(doc)
        db.session.commit()
        return jsonify({'success': True})
    d = request.get_json() or {}
    if 'doc_type' in d and d['doc_type'] in TAX_DOC_TYPES:
        doc.doc_type = d['doc_type']
    if 'tax_year' in d:
        try:
            doc.tax_year = int(d['tax_year']) if d.get('tax_year') else None
        except (TypeError, ValueError):
            pass
    for f in ('issuer', 'merchant', 'category', 'notes'):
        if f in d:
            setattr(doc, f, (d.get(f) or None))
    for f in ('wages', 'fed_withheld', 'amount'):
        if f in d:
            try:
                setattr(doc, f, float(d.get(f) or 0))
            except (TypeError, ValueError):
                pass
    if 'deductible' in d:
        doc.deductible = bool(d.get('deductible'))
    db.session.commit()
    return jsonify(doc.to_dict())


@app.route('/api/tax/documents/encrypt-existing', methods=['POST'])
@require_api_auth
def tax_documents_encrypt_existing():
    """Encrypt documents stored before encryption existed.

    Scoped to the caller's own documents unless an administrator asks for all of them, and
    idempotent — it only touches rows still marked unencrypted, so it can be run repeatedly
    and interrupted without harm.
    """
    import doc_crypto
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    if not doc_crypto.encryption_ready():
        return jsonify({'error': 'DOC_ENCRYPTION_KEY is not set.',
                        'code': 'encryption_unavailable'}), 503
    user = User.query.get(uid)
    everyone = bool((request.get_json(silent=True) or {}).get('all')) and user and user.is_admin()
    try:
        result = doc_crypto.encrypt_existing(db, TaxDocument,
                                             user_id=None if everyone else uid)
    except Exception as e:
        db.session.rollback()
        logger.error('encrypt-existing failed: %s', e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    result['scope'] = 'all users' if everyone else 'your documents'
    return jsonify(result)


@app.route('/api/tax/documents/<int:did>/download', methods=['GET'])
@require_api_auth
def tax_document_download(did):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    doc = _get_viewable(TaxDocument, did, uid)
    if not doc or not doc.data:
        return jsonify({'error': 'Not found'}), 404
    # Re-validate the type on the way OUT. Uploads are already checked against
    # ALLOWED_DOC_MIMES, but the database is not a trust boundary: a row can predate that
    # check or arrive by another path, and this endpoint serves user-supplied bytes from
    # the app's own origin — where anything that executes runs with the viewer's session.
    import doc_crypto
    try:
        payload = doc_crypto.document_bytes(doc)
    except doc_crypto.DocumentCryptoError as e:
        logger.error('document %s could not be decrypted: %s', doc.id, e)
        return jsonify({'error': str(e), 'code': 'decrypt_failed'}), 500

    ctype = (doc.content_type or '').split(';')[0].strip().lower()
    if ctype in ALLOWED_DOC_MIMES:
        mimetype, disposition = ctype, 'inline'
    else:
        mimetype, disposition = 'application/octet-stream', 'attachment'
        logger.warning('tax document %s has unexpected content_type %r - serving as an '
                       'opaque download instead of rendering it', doc.id, doc.content_type)
    # The filename lands inside a quoted header value, so strip anything that could close
    # the quote or inject a header.
    safe_name = re.sub(r'[^A-Za-z0-9._-]', '_', doc.filename or 'document')[:100] or 'document'
    return Response(payload, mimetype=mimetype, headers={
        'Content-Disposition': '%s; filename="%s"' % (disposition, safe_name),
        # nosniff stops the browser second-guessing the type just declared; the CSP means
        # that even if something did render, it could load and execute nothing.
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; img-src 'self'; object-src 'none'; sandbox",
        'Referrer-Policy': 'no-referrer',
    })


@app.route('/api/tax/documents/<int:did>/extract', methods=['POST'])
@require_api_auth
@require_ai_permission
def tax_document_extract(did):
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    doc = _get_editable(TaxDocument, did, uid)
    if not doc:
        return jsonify({'error': 'Not found'}), 404
    data = _tax_doc_extract(doc)
    if not data:
        return jsonify({'empty': True, 'message': 'Could not extract fields (enter them manually).'}), 200
    _apply_extracted_to_doc(doc, data)
    db.session.commit()
    return jsonify({'extracted': data, 'document': doc.to_dict()}), 200


# ============================== FEDERAL TAX CONSTANTS ==============================
# VERIFY THESE ANNUALLY. They are 2025 figures and the IRS reindexes every one of them
# each year. TAX_CONSTANTS_VINTAGE is returned by the estimate endpoint so the UI can
# say out loud which year's numbers produced a figure — a tax estimate that silently
# uses stale brackets is worse than one that admits its vintage.
TAX_CONSTANTS_VINTAGE = 2026

# Rev. Proc. 2025-32, as amended by the One Big Beautiful Bill Act.
_FED_BRACKETS_MFJ = [(0, 0.10), (24800, 0.12), (100800, 0.22), (211400, 0.24),
                     (403550, 0.32), (512450, 0.35), (768700, 0.37)]
_FED_BRACKETS_SINGLE = [(0, 0.10), (12400, 0.12), (50400, 0.22), (105700, 0.24),
                        (201775, 0.32), (256225, 0.35), (640600, 0.37)]
_FED_BRACKETS_HOH = [(0, 0.10), (17700, 0.12), (67450, 0.22), (105700, 0.24),
                     (201750, 0.32), (256200, 0.35), (640600, 0.37)]
# Married filing separately matches single until the top band, which starts at half the
# joint threshold rather than at the single one.
_FED_BRACKETS_MFS = [(0, 0.10), (12400, 0.12), (50400, 0.22), (105700, 0.24),
                     (201775, 0.32), (256225, 0.35), (384350, 0.37)]
_FED_BRACKETS = {
    'mfj': _FED_BRACKETS_MFJ, 'qss': _FED_BRACKETS_MFJ,
    'single': _FED_BRACKETS_SINGLE, 'mfs': _FED_BRACKETS_MFS,
    'hoh': _FED_BRACKETS_HOH,
}
_STD_DEDUCTION = {'mfj': 32200, 'qss': 32200, 'single': 16100, 'mfs': 16100, 'hoh': 24150}
_SS_WAGE_BASE = 184500
# Employee half of FICA. The employer pays the same again, which is not the employee's
# money and is deliberately not shown.
_SS_RATE = 0.062
_MEDICARE_RATE = 0.0145
# Additional Medicare, employee only, no employer match and no wage cap.
_ADDL_MEDICARE_RATE = 0.009
_ADDL_MEDICARE_THRESHOLD = {'mfj': 250000, 'qss': 250000, 'mfs': 125000}
_401K_ELECTIVE_LIMIT = 24500   # employee elective deferral cap, traditional + Roth COMBINED
_CTC_PER_CHILD = 2200        # child tax credit, dependents under 17
_ODC_PER_DEPENDENT = 500     # other-dependent credit


def _tax_profile(user_id):
    """The user's TaxProfile, or an unsaved default. Never returns None so callers do not
    have to branch; the defaults are the same assumptions the estimator used to hardcode,
    except filing status, which now defaults to single rather than silently assuming MFJ."""
    prof = TaxProfile.query.filter_by(user_id=user_id).first()
    if prof:
        return prof
    # Column defaults are applied by SQLAlchemy at INSERT, not on construction, so an
    # unsaved instance would have state=None and read 'State None' in the AI briefing.
    # Spell the defaults out so an unsaved profile behaves exactly like a saved one.
    return TaxProfile(user_id=user_id, filing_status='single',
                      dependents_under_17=0, dependents_other=0,
                      pretax_retirement_annual=0, pretax_other_annual=0,
                      itemized_deductions=0, other_credits_annual=0,
                      pretax_retirement_mode='amount', pretax_retirement_pct=0,
                      roth_retirement_annual=0, roth_retirement_pct=0,
                      employer_match_rate_pct=0, employer_match_limit_pct=0,
                      state='MI', state_tax_rate=4.25, state_exemption_per_person=5600,
                      ytd_federal_withheld=0, ytd_state_withheld=0)


def _project_withholding(prof, user_id, yr, payroll=None):
    """Best available figure for federal withholding this year, plus how it was obtained.

    Order matters. Mid-year there is no W-2, so a YTD paystub figure annualized is the only
    real signal; documents only exist for closed years. When neither is available the answer
    is UNKNOWN, not zero — reporting zero is what made a September estimate claim the whole
    year's tax was owed.
    """
    today = date.today()
    # Per-job figures win: each employer withholds against its own wages on its own W-4, so
    # the household total is the sum of the paystubs rather than one number covering both.
    payroll = payroll or {}
    ytd = float(payroll.get('ytd_federal') or 0)
    as_of = payroll.get('ytd_as_of')
    if not ytd:
        ytd = float(getattr(prof, 'ytd_federal_withheld', 0) or 0)
        as_of = getattr(prof, 'ytd_as_of', None)
    if ytd > 0 and as_of and as_of.year == yr:
        elapsed = (as_of - date(yr, 1, 1)).days + 1
        if elapsed > 0:
            n = len(payroll.get('per_source') or [])
            return round(ytd * 365.0 / elapsed, 2), True, (
                'projected from %s withheld year-to-date as of %s%s' % (
                    _money(ytd), as_of.isoformat(),
                    ' across %d jobs' % n if n > 1 else ''))
    docs = round(sum(float(d.fed_withheld or 0) for d in
                     TaxDocument.query.filter_by(user_id=user_id, tax_year=yr).all()), 2)
    if docs > 0:
        return docs, True, 'from W-2/1099 documents on file for %d' % yr
    if yr >= today.year:
        return 0.0, False, (
            'UNKNOWN — no year-to-date figure entered and no %d W-2 exists yet. Enter '
            'federal tax withheld from a recent paystub to make the balance meaningful.' % yr)
    return 0.0, False, 'UNKNOWN — no W-2 on file for %d' % yr


def _bracket_tax(taxable, brackets):
    tax, n = 0.0, len(brackets)
    for i, (floor, rate) in enumerate(brackets):
        ceil = brackets[i + 1][0] if i + 1 < n else float('inf')
        if taxable > floor:
            tax += (min(taxable, ceil) - floor) * rate
        else:
            break
    return round(tax, 2)


def _employee_fica(fica_wages, filing):
    """Social Security and Medicare withheld from a W2 paycheck.

    Not part of the income-tax return, and therefore not part of the balance due — but it
    is money gone from the paycheck, and for most wage earners it is larger than their
    federal income tax. Leaving it out made take-home look thousands of dollars better than
    it is.

    `fica_wages` is gross less Section 125 deductions ONLY. A traditional 401(k) deferral
    does not reduce it: that deferral escapes income tax and is still fully subject to FICA,
    which is the detail most paycheck estimates get wrong.
    """
    w = max(0.0, float(fica_wages or 0))
    ss = min(w, _SS_WAGE_BASE) * _SS_RATE
    med = w * _MEDICARE_RATE
    threshold = _ADDL_MEDICARE_THRESHOLD.get((filing or 'single').lower(), 200000)
    addl = max(0.0, w - threshold) * _ADDL_MEDICARE_RATE
    return {
        'social_security': round(ss, 2),
        'medicare': round(med, 2),
        'additional_medicare': round(addl, 2),
        'total': round(ss + med + addl, 2),
        'wages': round(w, 2),
        'ss_capped': w > _SS_WAGE_BASE,
    }


def _payroll_rollup(srcs, prof):
    """Retirement, employer match and withholding, added up job by job.

    Withholding and a 401(k) deferral come off a PAYCHECK, so they belong to the job. A
    spouse's job has its own percentages, its own match schedule and its own W-4. All of it
    used to live on TaxProfile — one row per user — so a second income had nowhere to record
    any of it, and the match was computed as though a single employer matched the couple's
    combined wages. On a tiered schedule that is not a rounding error: two $60k jobs each
    matching the first 3% is a very different number from one employer matching $120k.

    The IRS elective-deferral limit is per PERSON, not per job, so it is applied per owner.
    Someone with two jobs shares one $23,500 allowance across both; a couple has two.

    Falls back to the household profile only when NO income has payroll detail of its own,
    so an estimate that worked before these fields existed keeps working unchanged. Mixing
    the two would double-count, so it is deliberately one or the other.
    """
    w2 = [x for x in srcs if x.tax_form == 'W2']
    detailed = [x for x in w2 if x.has_payroll_detail()]
    w2_gross = round(sum(x.gross_annual() for x in w2), 2)

    if not detailed:
        roth = prof.roth_annual(w2_gross)
        room = max(0.0, _401K_ELECTIVE_LIMIT - roth)
        trad = prof.retirement_annual(w2_gross, room)
        return {
            'per_source': [],
            'source': 'household profile',
            'roth': roth,
            'pretax_retirement': trad,
            'capped': prof.retirement_annual(w2_gross) > trad + 0.005,
            'section125': round(float(prof.pretax_other_annual or 0), 2),
            'posttax': 0.0,
            'employer_match': prof.employer_match_annual(w2_gross),
            'unclaimed_match': prof.unclaimed_match_annual(w2_gross),
            'ytd_federal': round(float(prof.ytd_federal_withheld or 0), 2),
            'ytd_state': round(float(prof.ytd_state_withheld or 0), 2),
            'ytd_as_of': prof.ytd_as_of,
        }

    rows, capped = [], False
    # Group by owner so one person's two jobs share a single elective-deferral allowance.
    by_owner = {}
    for x in detailed:
        by_owner.setdefault(x.owner or 'me', []).append(x)

    for owner, jobs in by_owner.items():
        room = float(_401K_ELECTIVE_LIMIT)
        for x in sorted(jobs, key=lambda j: -j.gross_annual()):
            g = x.gross_annual()
            roth = x.roth_annual(g, room)
            room = max(0.0, room - roth)
            want = x.retirement_annual(g)
            trad = x.retirement_annual(g, room)
            room = max(0.0, room - trad)
            if want > trad + 0.005:
                capped = True
            rows.append({
                'id': x.id, 'name': x.name, 'owner': owner,
                'gross': round(g, 2),
                'pretax_retirement': trad,
                'roth_retirement': roth,
                'section125': x.section125_annual(),
                'posttax': x.posttax_annual(),
                'employer_match': x.employer_match_annual(g),
                'unclaimed_match': x.unclaimed_match_annual(g),
                'full_match_pct': x.full_match_pct(),
                'deferral_for_full_match': x.deferral_for_full_match(),
                'total_deferral_pct': x.total_deferral_pct(g),
                'ytd_federal_withheld': round(float(x.ytd_federal_withheld or 0), 2),
                'ytd_state_withheld': round(float(x.ytd_state_withheld or 0), 2),
                'ytd_as_of': x.ytd_as_of.isoformat() if x.ytd_as_of else None,
            })

    # A source with no detail of its own contributes only its wages, never the other job's
    # percentages — applying one job's 6% to another's salary would invent a deduction.
    dated = [x.ytd_as_of for x in detailed if x.ytd_as_of]
    return {
        'per_source': rows,
        'source': 'per income source',
        'roth': round(sum(r['roth_retirement'] for r in rows), 2),
        'pretax_retirement': round(sum(r['pretax_retirement'] for r in rows), 2),
        'capped': capped,
        'section125': round(sum(r['section125'] for r in rows), 2),
        'posttax': round(sum(r['posttax'] for r in rows), 2),
        'employer_match': round(sum(r['employer_match'] for r in rows), 2),
        'unclaimed_match': round(sum(r['unclaimed_match'] for r in rows), 2),
        'ytd_federal': round(sum(r['ytd_federal_withheld'] for r in rows), 2),
        'ytd_state': round(sum(r['ytd_state_withheld'] for r in rows), 2),
        # The oldest as-of date, so annualising never assumes more of the year has elapsed
        # than the least current paystub actually covers.
        'ytd_as_of': min(dated) if dated else None,
    }


# Top of the 0% and 15% long-term capital gains bands, as taxable income. Same vintage as
# the ordinary brackets above so the two never disagree about which year they describe.
_LTCG_BREAKPOINTS = {'mfj': (98900, 613700), 'qss': (98900, 613700),
                     'single': (49450, 545500), 'hoh': (66200, 579600),
                     'mfs': (49450, 306850)}

# State and local tax cap (OBBBA): $40,400 for 2026, half for MFS, cut by 30% of MAGI over
# the threshold but never below the old $10,000 floor.
_SALT_CAP = 40400
_SALT_PHASEDOWN_START = 505000
_SALT_FLOOR = 10000
# Charitable (OBBBA, from 2026): itemizers lose the first 0.5% of AGI; people who take the
# standard deduction get up to $1,000 ($2,000 joint) of cash gifts on top of it.
_CHARITABLE_FLOOR_PCT = 0.005
_CHARITABLE_NONITEMIZER = {'mfj': 2000}
_CHARITABLE_NONITEMIZER_DEFAULT = 1000
# Schedule 1-A, straight off the 2025 form: overtime capped at $12,500 ($25,000 joint), less
# $100 per full $1,000 of MAGI over $150,000 ($300,000); car loan interest capped at $10,000,
# less $200 per $1,000 (rounded UP) over $100,000 ($200,000).
_OVERTIME_CAP = {'mfj': 25000}
_OVERTIME_CAP_DEFAULT = 12500
_OVERTIME_PHASEOUT = {'mfj': 300000}
_OVERTIME_PHASEOUT_DEFAULT = 150000
_CAR_LOAN_CAP = 10000
_CAR_LOAN_PHASEOUT = {'mfj': 200000}
_CAR_LOAN_PHASEOUT_DEFAULT = 100000


def _capital_gain_treatment(short_term, long_term, filing):
    """Net a year's realized gains the way Schedule D does.

    Short- and long-term results net against each other first. A net LOSS comes off ordinary
    income only up to $3,000 ($1,500 married filing separately) and the rest carries forward
    -- it is not lost, but it does not help this year either. A net GAIN keeps whatever
    character survives the netting: short-term is taxed as ordinary income, long-term at the
    preferential rates.

    Pure so the netting rules can be tested without a ledger.
    """
    st, lt = round(float(short_term or 0), 2), round(float(long_term or 0), 2)
    net = round(st + lt, 2)
    cap = 1500.0 if filing == 'mfs' else 3000.0
    if net <= 0:
        deducted = round(min(-net, cap), 2)
        return {'net': net, 'agi_adjustment': -deducted, 'ordinary': 0.0, 'preferential': 0.0,
                'loss_deducted': deducted, 'loss_carryforward': round(-net - deducted, 2),
                'loss_limit': cap}
    if st >= 0 and lt >= 0:
        ordinary, pref = st, lt
    elif lt < 0:
        ordinary, pref = net, 0.0          # a long-term loss eats into short-term gain
    else:
        ordinary, pref = 0.0, net          # a short-term loss eats into long-term gain
    return {'net': net, 'agi_adjustment': net, 'ordinary': ordinary, 'preferential': pref,
            'loss_deducted': 0.0, 'loss_carryforward': 0.0, 'loss_limit': cap}


def _preferential_tax(ordinary_taxable, pref, filing):
    """Tax on long-term gain, which stacks ON TOP of ordinary taxable income -- so the same
    gain can be free for one household and taxed at 15% for another."""
    zero_top, fifteen_top = _LTCG_BREAKPOINTS.get(filing, _LTCG_BREAKPOINTS['single'])
    lo, hi = float(ordinary_taxable), float(ordinary_taxable) + float(pref)
    in_fifteen = max(0.0, min(hi, fifteen_top) - max(lo, zero_top))
    in_twenty = max(0.0, hi - max(lo, fifteen_top))
    return round(in_fifteen * 0.15 + in_twenty * 0.20, 2)


def _realized_capital(user_id, yr, filing):
    """This year's realized gains from the trade ledger, netted for the return.

    The estimate used to see wages and nothing else, so a year with thousands in realized
    losses still projected a balance due as though none had been taken. The lot matching
    already existed for the Tax Center; this is the same engine, pointed at the estimate.
    Returns None rather than raising -- a ledger problem must not take the whole tax card
    down with it.
    """
    try:
        r = tax_analyzer.realized_gains(user_id, year=yr)
    except Exception as e:
        logger.warning('tax estimate: realized gains unavailable: %s', e)
        return None
    summ = r.get('summary') or {}
    if not summ.get('disposal_count'):
        return None
    st = summ['short_term']['gain']
    lt = summ['long_term']['gain']
    out = _capital_gain_treatment(st, lt, filing)
    out.update({'short_term': st, 'long_term': lt,
                'disposal_count': summ.get('disposal_count', 0),
                'estimated_count': summ.get('estimated_count', 0),
                'excluded_accounts': r.get('excluded_accounts') or []})
    return out


def _fed_tax(agi, deduction, below_line, pref, filing, credits):
    """(taxable, tax before credits, tax after credits) for one set of return figures.

    Long-term gain stacks on top of ordinary income, so it is split out of taxable income
    before the brackets apply rather than taxed as if it were wages.
    """
    taxable = max(0.0, float(agi) - float(deduction) - float(below_line))
    pref_in = min(max(0.0, float(pref)), taxable)
    ordinary = taxable - pref_in
    before = round(_bracket_tax(ordinary, _FED_BRACKETS[filing])
                   + _preferential_tax(ordinary, pref_in, filing), 2)
    return round(taxable, 2), before, round(max(0.0, before - float(credits)), 2)


def _mortgage_interest_annual(user_id, prof):
    """Home mortgage interest for the year and where the figure came from.

    Form 1098 wins when it has been entered. Otherwise a year of amortisation on each
    mortgage's current balance -- close to the calendar-year figure for a loan in its early
    years, and labelled as an estimate. HELOCs are deliberately left out: their interest is
    only deductible when the money built or improved the home, and a HELOC that paid off a
    credit card does not qualify.
    """
    stated = float(prof.mortgage_interest_annual or 0)
    if stated > 0:
        return round(stated, 2), 'entered (Form 1098)'
    total = 0.0
    for d in Debt.query.filter(_visible(Debt, user_id), Debt.type == 'mortgage').all():
        bal, r = float(d.balance or 0), float(d.apr or 0) / 1200.0
        if bal <= 0 or r <= 0:
            continue
        pmt = max(float(d.min_payment or 0), bal * r + 1)
        for _ in range(12):
            i = bal * r
            total += i
            bal = max(0.0, bal - (pmt - i))
    return round(total, 2), 'estimated from the mortgage balance and rate'


_PROPERTY_TAX_WORDS = ('property', 'real estate', 'township', 'county', 'village', 'school tax')


def _property_tax_annual(user_id):
    """Property tax from the tax bills. Matched by name so an income-tax payment filed under
    the same category is not mistaken for it."""
    bills = RecurringBill.query.filter(_visible(RecurringBill, user_id),
                                       RecurringBill.active.is_(True),
                                       RecurringBill.category == 'taxes').all()
    hits = [b for b in bills if any(w in ('%s %s' % (b.name or '', b.payee or '')).lower()
                                    for w in _PROPERTY_TAX_WORDS)]
    # Straight from amount x cadence: going through the rounded monthly figure and back
    # multiplies a cent of rounding by twelve, and a deduction should match the bill.
    #
    # A one-off tax bill counts ONCE, not zero. FREQ_PER_YEAR says 0 so a planned lump stays
    # out of the monthly budget floor, but a property tax actually paid this year is
    # deductible this year -- taking the cadence literally here would silently drop it from
    # Schedule A. Same treatment an 'annual' bill already gets: counted once, no date test.
    def _per_year(b):
        return 1 if b.frequency == 'one_time' else RecurringBill.FREQ_PER_YEAR.get(b.frequency, 12)

    return round(sum(float(b.amount or 0) * _per_year(b) for b in hits), 2)


def _itemized_deductions(user_id, prof, filing, agi, state_income_tax):
    """Schedule A, built from the pieces rather than typed as one total.

    The business carve-out comes off the personal mortgage interest here. That is the whole
    reason it exists: the same interest on Schedule A and on a farm schedule is a double
    deduction, and a return has already been filed with exactly that error in it.
    """
    mfs = filing == 'mfs'
    mortgage, mortgage_source = _mortgage_interest_annual(user_id, prof)
    carve = float(prof.business_mortgage_interest_annual or 0)
    mortgage_personal = round(max(0.0, mortgage - carve), 2)

    prop = _property_tax_annual(user_id)
    other_taxes = float(prof.other_taxes_annual or 0)
    salt_raw = round(prop + float(state_income_tax or 0) + other_taxes, 2)
    cap = _SALT_CAP / (2.0 if mfs else 1.0)
    start = _SALT_PHASEDOWN_START / (2.0 if mfs else 1.0)
    floor = _SALT_FLOOR / (2.0 if mfs else 1.0)
    if agi > start:
        cap = max(floor, cap - 0.30 * (agi - start))
    salt = round(min(salt_raw, cap), 2)

    charitable = float(prof.charitable_annual or 0)
    char_floor = round(_CHARITABLE_FLOOR_PCT * max(0.0, float(agi)), 2)
    char_allowed = round(max(0.0, charitable - char_floor), 2)

    computed = round(mortgage_personal + salt + char_allowed, 2)
    override = float(prof.itemized_deductions or 0)
    return {
        'mortgage_interest': mortgage, 'mortgage_interest_source': mortgage_source,
        'business_mortgage_interest': round(carve, 2),
        'mortgage_interest_personal': mortgage_personal,
        'property_tax': prop, 'state_income_tax': round(float(state_income_tax or 0), 2),
        'other_taxes': round(other_taxes, 2),
        'salt_before_cap': salt_raw, 'salt_cap': round(cap, 2), 'salt': salt,
        'charitable': round(charitable, 2), 'charitable_floor': char_floor,
        'charitable_allowed': char_allowed,
        'computed_total': computed,
        'override': override > 0,
        'total': round(override, 2) if override > 0 else computed,
    }


def _schedule_1a(prof, filing, magi):
    """Deductions taken whether or not the return itemizes."""
    joint = filing == 'mfj'
    ot = float(prof.qualified_overtime_annual or 0)
    if filing == 'mfs':
        ot_allowed = 0.0          # a married couple has to file jointly to claim it
    else:
        ot_allowed = min(ot, _OVERTIME_CAP.get(filing, _OVERTIME_CAP_DEFAULT))
        excess = float(magi) - _OVERTIME_PHASEOUT.get(filing, _OVERTIME_PHASEOUT_DEFAULT)
        if excess > 0:
            ot_allowed = max(0.0, ot_allowed - (int(excess) // 1000) * 100)
    car = float(prof.car_loan_interest_annual or 0)
    car_allowed = min(car, float(_CAR_LOAN_CAP))
    excess = float(magi) - _CAR_LOAN_PHASEOUT.get(filing, _CAR_LOAN_PHASEOUT_DEFAULT)
    if excess > 0:
        car_allowed = max(0.0, car_allowed - (-(-int(excess) // 1000)) * 200)
    return {'overtime': round(ot_allowed, 2), 'car_loan_interest': round(car_allowed, 2),
            'total': round(ot_allowed + car_allowed, 2), 'joint': joint}


def _mileage_for(user_id, entity_id, start, end):
    """(miles, deduction) logged for a set of books in [start, end], each trip at the rate in
    force on its own date."""
    q = MileageLog.query.filter(_visible(MileageLog, user_id), MileageLog.trip_date >= start,
                                MileageLog.trip_date <= end)
    q = q.filter(MileageLog.entity_id == entity_id) if entity_id else q.filter(MileageLog.entity_id.is_(None))
    trips = q.all()
    miles = round(sum(t.total_miles() for t in trips), 1)
    return miles, round(sum(t.total_miles() * mileage_rate(t.trip_date) for t in trips), 2)


def _vehicle_method_conflict(user_id, entity_id, start, end):
    """Is this book deducting one vehicle two ways in [start, end]? None if not.

    The standard mileage rate already contains fuel, oil, repairs, insurance and
    depreciation, so a car-and-truck expense row filed to a book that also logs trips
    deducts the same mile twice. app.py has always said so in a category label --
    'biz_car_truck': 'Car and truck, actual expenses (not with standard mileage)' -- and
    has never once checked. _business_books subtracts `expenses` and `mileage` from the
    same book without comparing them, so the overlap is invisible in the only figure
    anyone reads.

    It warns rather than blocks, deliberately. Switching methods is legitimate (a vehicle
    placed in service this year, a second vehicle genuinely on actual expenses), and the
    books cannot tell which vehicle a fuel receipt belongs to -- only the user knows. A
    hard refusal would be wrong often enough to be worked around, and a guard people route
    around is worse than a warning they read.
    """
    miles, deduction = _mileage_for(user_id, entity_id, start, end)
    if miles <= 0:
        return None
    rows = [t for t in SpendTransaction.query.filter(
        _visible(SpendTransaction, user_id), SpendTransaction.entity_id == entity_id,
        SpendTransaction.posted_at >= start, SpendTransaction.posted_at <= end).all()
        if (t.category or '') in VEHICLE_ACTUAL_CATEGORIES]
    if not rows:
        return None
    vehicles = sorted({t.vehicle for t in MileageLog.query.filter(
        _visible(MileageLog, user_id), MileageLog.entity_id == entity_id,
        MileageLog.trip_date >= start, MileageLog.trip_date <= end).all() if t.vehicle})
    cats = sorted({t.category for t in rows})
    return {'miles': miles, 'mileage_deduction': deduction, 'vehicles': vehicles,
            'expense_rows': len(rows),
            'expense_total': round(sum(float(t.amount or 0) for t in rows), 2),
            'categories': cats,
            # Labelled as well as slugged, same as by_category: a reader should see
            # "Car and truck", not "biz_car_truck", on a figure they may take to an
            # accountant.
            'category_labels': [category_label(c) for c in cats],
            'spend_ids': sorted(t.id for t in rows),
            'message': ('%s already deducts %s miles ($%s) by the standard rate, which '
                        'includes fuel and repairs. %d row(s) worth $%s are also claiming '
                        'vehicle costs as actual expenses, so that cost is counted twice. '
                        'Pick one method per vehicle%s.'
                        % ((vehicles[0] if len(vehicles) == 1 else 'This book'), miles,
                           format(deduction, ',.2f'), len(rows),
                           format(round(sum(float(t.amount or 0) for t in rows), 2), ',.2f'),
                           '' if len(vehicles) < 2 else ' (%s)' % ', '.join(vehicles)))}


def _business_books(user_id, yr, prof):
    """Farm and business (Schedule F / C) net for the year, and where it came from.

    A figure on the profile wins: much of a home farm's deduction is allocation -- a share
    of the utilities, the insurance, depreciation -- that never appears as a transaction,
    so the books alone understate it badly. Without one, the books are used: income tagged
    to the entity less its tagged spending so far this year, transfers excluded, and any
    mortgage interest carved out for the business subtracted as an expense.
    """
    ents = [e for e in _visible_entities(user_id).all()
            if (e.tax_form or ENTITY_TAX_FORMS.get(e.kind)) in ('Schedule C', 'Schedule F')]
    start, end = date(yr, 1, 1), date(yr, 12, 31)
    rows = []
    for e in ents:
        # _visible, to match the expense side directly below. Without it this query read
        # every income source tagged to the entity whoever owned it, while expenses
        # respected share_level -- so a household-shared farm could pull a partner's
        # private income into this filer's books and tax estimate but never their spending.
        # Inert while a household has one member, which is why it went unnoticed.
        srcs = [x for x in IncomeSource.query.filter(
            _visible(IncomeSource, user_id),
            IncomeSource.entity_id == e.id, IncomeSource.active.is_(True)).all()
            if x.tax_form != 'W2']
        # No take-home map here, on purpose and twice over. This query excludes W2 income,
        # and nothing is withheld from a 1099 cheque, so a deposit against one of these
        # sources IS the gross amount and the gross projection is the right comparator.
        # Asking for the map would also recurse: it runs a tax estimate, and the tax
        # estimate is what calls this function.
        inc = _income_view(srcs, yr)
        income = inc['projected']
        expenses = round(sum(float(t.amount or 0) * (0.5 if t.category in _HALF_DEDUCTIBLE else 1.0)
                             for t in SpendTransaction.query.filter(
            _visible(SpendTransaction, user_id), SpendTransaction.entity_id == e.id,
            SpendTransaction.posted_at >= start, SpendTransaction.posted_at <= end).all()
            if (t.category or 'other') not in NON_SPEND_CATEGORIES), 2)
        miles, mileage = _mileage_for(user_id, e.id, start, end)
        rows.append({'id': e.id, 'name': e.name,
                     'tax_form': e.tax_form or ENTITY_TAX_FORMS.get(e.kind),
                     'income': income, 'expenses': expenses,
                     'income_actual': inc['actual'], 'income_pace': inc,
                     'net_actual': round(inc['actual'] - expenses - mileage, 2),
                     'mileage_miles': miles, 'mileage_deduction': mileage,
                     # Warned, never netted out. Which of the two the user means to keep
                     # is theirs to decide, and silently dropping either would move the
                     # tax estimate on a guess.
                     'vehicle_conflict': _vehicle_method_conflict(user_id, e.id, start, end),
                     'net': round(income - expenses - mileage, 2)})
    carve = float(prof.business_mortgage_interest_annual or 0)
    books_net = round(sum(r['net'] for r in rows), 2)
    mileage_total = round(sum(r['mileage_deduction'] for r in rows), 2)
    # Hoisted to the top level so a caller showing one headline figure can surface the
    # warning without walking every entity. Empty list, not None, so `if conflicts:` reads
    # the same whether or not any book has mileage at all.
    conflicts = [dict(r['vehicle_conflict'], entity_id=r['id'], entity=r['name'])
                 for r in rows if r.get('vehicle_conflict')]
    if prof.business_net_annual is not None:
        net = round(float(prof.business_net_annual), 2)
        return {'net': net, 'source': 'entered', 'se_profit': max(0.0, net),
                'books_net_so_far': books_net, 'entities': rows, 'mileage_deduction': mileage_total,
                'entity_ids': [r['id'] for r in rows], 'mortgage_interest': round(carve, 2),
                'vehicle_conflicts': conflicts}
    if not rows and not carve:
        return None
    # Self-employment tax is filed per person, and two books can belong to two people -- a
    # farm loss on one spouse's Schedule F does not reduce the other's Schedule SE. The
    # books do not record whose each business is, so only profits are summed for SE: it
    # errs high rather than letting one business's loss hide the other's tax.
    se_profit = max(0.0, round(sum(max(0.0, r['net']) for r in rows) - carve, 2))
    return {'net': round(books_net - carve, 2), 'source': 'books so far this year',
            'se_profit': se_profit, 'books_net_so_far': books_net, 'entities': rows,
            'mileage_deduction': mileage_total,
            'entity_ids': [r['id'] for r in rows], 'mortgage_interest': round(carve, 2),
                'vehicle_conflicts': conflicts}


def _project_state_withholding(prof, yr, payroll, fallback):
    """State income tax paid this year, for the SALT deduction: paystub YTD annualised when
    there is one, the state estimate otherwise."""
    ytd = float((payroll or {}).get('ytd_state') or 0)
    as_of = (payroll or {}).get('ytd_as_of')
    if not ytd:
        ytd = float(getattr(prof, 'ytd_state_withheld', 0) or 0)
        as_of = getattr(prof, 'ytd_as_of', None)
    if ytd > 0 and as_of and as_of.year == yr:
        elapsed = (as_of - date(yr, 1, 1)).days + 1
        if elapsed > 0:
            return round(ytd * 365.0 / elapsed, 2)
    return round(float(fallback or 0), 2)


def _capital_clause(tax):
    """One sentence on what this year's sales did to the bill, or '' if there were none."""
    cg = (tax or {}).get('capital_gains')
    if not cg:
        return ''
    if cg.get('loss_deducted'):
        return (' Already counts %s of realized capital losses against income (net %s this '
                'year%s).' % (_money(cg['loss_deducted']), _money(cg['net']),
                              ('; %s carries forward to next year' % _money(cg['loss_carryforward']))
                              if cg.get('loss_carryforward') else ''))
    if (cg.get('net') or 0) > 0:
        return (' Includes about %s of tax on %s of realized capital gains.' % (
            _money(tax.get('capital_gains_tax_effect')), _money(cg['net'])))
    return ''


def _income_tax_estimate(user_id, year=None, filing=None):
    """Approximate federal (and flat-rate state) tax from tracked income and the household
    profile. Still an estimate — no itemization beyond a supplied total, no phase-outs, no
    AMT, no credits beyond CTC/ODC/a manual total. It is now at least aware of who the
    person is, which the previous version was not."""
    prof = _tax_profile(user_id)
    filing = (filing or prof.filing_status or 'single').lower()
    if filing not in _STD_DEDUCTION:
        filing = 'single'
    yr = year or datetime.now().year

    srcs = IncomeSource.query.filter_by(user_id=user_id, active=True).all()
    # A single/HoH/MFS filer does not report a spouse's income on their return.
    if filing in ('single', 'hoh', 'mfs'):
        srcs = [x for x in srcs if (x.owner or 'me') != 'spouse']

    # Farm and business books first, so 1099 income already counted inside them is not
    # counted a second time as freestanding self-employment income.
    business = _business_books(user_id, yr, prof)
    biz_ids = set(business['entity_ids']) if business else set()
    w2_gross = round(sum(x.gross_annual() for x in srcs if x.tax_form == 'W2'), 2)
    se_income = round(sum(x.gross_annual() for x in srcs
                          if x.tax_form == '1099' and x.entity_id not in biz_ids), 2)

    # Only TRADITIONAL deferrals reduce taxable wages. Roth comes out of the same paycheck
    # and feels identical, but it is post-tax — deducting it would understate the bill.
    # The IRS elective limit covers traditional and Roth together, so Roth consumes the
    # allowance first and traditional is capped at what remains.
    payroll = _payroll_rollup(srcs, prof)
    roth_retirement = payroll['roth']
    retirement = payroll['pretax_retirement']
    retirement_capped = payroll['capped']
    section125 = payroll['section125']
    # Income tax sees both; FICA sees only the Section 125 part.
    pretax = round(retirement + section125, 2)
    w2_taxable = max(0.0, w2_gross - pretax)
    fica = _employee_fica(max(0.0, w2_gross - section125), filing)

    employer_match = payroll['employer_match']
    unclaimed_match = payroll['unclaimed_match']
    if payroll['per_source']:
        retirement_basis = '; '.join(
            '%s %s%% of %s' % (r['name'], r['total_deferral_pct'], _money(r['gross']))
            for r in payroll['per_source'])
    elif (prof.pretax_retirement_mode or 'amount') == 'percent':
        retirement_basis = '%s%% traditional + %s%% Roth of %s wages' % (
            prof.pretax_retirement_pct or 0, prof.roth_retirement_pct or 0, _money(w2_gross))
    else:
        retirement_basis = 'fixed annual amounts'

    se_net = round(se_income * 0.9235, 2)
    ss_room = max(0.0, _SS_WAGE_BASE - w2_gross)
    se_tax = round(min(se_net, ss_room) * 0.124 + se_net * 0.029, 2)
    half_se = round(se_tax / 2.0, 2)

    std = _STD_DEDUCTION[filing]
    itemized = float(prof.itemized_deductions or 0)
    deduction = max(std, itemized)
    taxable = max(0.0, w2_taxable + se_income - half_se - deduction)
    fed_before_credits = _bracket_tax(taxable, _FED_BRACKETS[filing])

    kids = int(prof.dependents_under_17 or 0)
    others = int(prof.dependents_other or 0)
    ctc = kids * _CTC_PER_CHILD
    odc = others * _ODC_PER_DEPENDENT
    manual_credits = float(prof.other_credits_annual or 0)
    credits = round(ctc + odc + manual_credits, 2)
    # Credits offset income tax, not self-employment tax. Floored at zero: the refundable
    # portion of the CTC can exceed liability in reality, which this does not model.
    fed_income_tax = round(max(0.0, fed_before_credits - credits), 2)

    # ------------------------------------------------------------------ the return
    # Everything above is the WAGE picture, and it drives take-home and the cash-flow
    # ledger: a stock sale, a farm loss or a mortgage deduction does not change what lands
    # in a paycheck. The return below is what is owed at filing -- capital gains, the farm
    # and business schedules, Schedule A, Schedule 1-A -- and it alone sets the balance due.
    rate = float(prof.state_tax_rate or 0)
    exempt = float(prof.state_exemption_per_person or 0) * prof.household_size()
    state_taxable = max(0.0, w2_gross + se_income - pretax - exempt)
    state_tax = round(state_taxable * rate / 100.0, 2) if rate else 0.0
    state_paid = _project_state_withholding(prof, yr, payroll, state_tax)

    capital = _realized_capital(user_id, yr, filing)
    cap_adj = capital['agi_adjustment'] if capital else 0.0
    cap_pref = capital['preferential'] if capital else 0.0
    biz_net = business['net'] if business else 0.0

    # Only a business PROFIT adds to the self-employment base. A loss would offset other
    # self-employment income only when it belongs to the same person, which the books do
    # not record -- so it is not netted, and the SE figure errs high rather than low.
    se_base_all = round((se_income + (business.get('se_profit', max(0.0, biz_net)) if business else 0.0)) * 0.9235, 2)
    se_tax_all = round(min(se_base_all, ss_room) * 0.124 + se_base_all * 0.029, 2)
    half_se_all = round(se_tax_all / 2.0, 2)
    agi_all = round(w2_taxable + se_income + biz_net - half_se_all + cap_adj, 2)

    charitable = float(prof.charitable_annual or 0)
    nonitem_charity = min(charitable, _CHARITABLE_NONITEMIZER.get(filing, _CHARITABLE_NONITEMIZER_DEFAULT))

    def _deductions(agi):
        item = _itemized_deductions(user_id, prof, filing, agi, state_paid)
        s1a = _schedule_1a(prof, filing, agi)
        if item['total'] > std + nonitem_charity:
            return item, s1a, 'itemized', item['total'], s1a['total'], 0.0
        return item, s1a, 'standard', std, s1a['total'] + nonitem_charity, nonitem_charity

    itemized_detail, sched_1a, basis_all, deduction_all, below_all, charity_std = _deductions(agi_all)
    taxable_all, fed_all_before, fed_income_tax_all = _fed_tax(
        agi_all, deduction_all, below_all, cap_pref, filing, credits)

    # The capital share of the bill, isolated by working the return again without it.
    capital_tax_effect = 0.0
    if capital and (cap_adj or cap_pref):
        agi_nc = round(agi_all - cap_adj, 2)
        _, _, _, ded_nc, below_nc, _ = _deductions(agi_nc)
        fed_nc = _fed_tax(agi_nc, ded_nc, below_nc, 0.0, filing, credits)[2]
        capital_tax_effect = round(fed_income_tax_all - fed_nc, 2)
    if capital:
        capital['tax_effect'] = capital_tax_effect

    total_fed = round(fed_income_tax_all + se_tax_all, 2)
    withheld, withholding_known, withholding_source = _project_withholding(
        prof, user_id, yr, payroll)
    balance_due = round(total_fed - withheld, 2)

    # Kept apart from state_tax for the same reason as the federal figure: state_tax feeds
    # take-home. A flat-rate state starts from federal AGI, so it sees the capped capital
    # result and the business net -- but not itemized deductions, which it does not allow.
    state_capital_effect = round(cap_adj * rate / 100.0, 2) if rate else 0.0
    state_taxable_return = max(0.0, w2_gross + se_income + biz_net + cap_adj - pretax - exempt)
    state_tax_return = round(state_taxable_return * rate / 100.0, 2) if rate else 0.0

    gross = w2_gross + se_income
    # What is actually left of a W2 paycheck. This is the figure to hold a bank deposit
    # against; the tax "balance due" answers a different question entirely and is no use
    # for checking a payslip. Every term comes out of gross exactly once:
    #   Section 125  — escapes income tax AND FICA
    #   401(k) traditional — escapes income tax, NOT FICA; Roth escapes neither
    #   federal income tax, state tax, FICA
    #   post-tax     — group life over $50k, post-tax disability, union dues
    take_home = round(max(0.0, w2_gross - section125 - retirement - roth_retirement
                          - fed_income_tax - state_tax - fica['total']
                          - payroll['posttax']), 2)
    return {
        'year': yr, 'filing_status': filing,
        'constants_vintage': TAX_CONSTANTS_VINTAGE,
        'household_size': prof.household_size(),
        'dependents_under_17': kids, 'dependents_other': others,
        'w2_wages': w2_gross, 'se_income': se_income, 'se_net': se_net,
        'pretax_deductions': pretax,
        'pretax_retirement': retirement,
        'roth_retirement': roth_retirement,
        'retirement_basis': retirement_basis,
        'retirement_capped': retirement_capped,
        'elective_deferral_limit': _401K_ELECTIVE_LIMIT,
        'employer_match': employer_match,
        'unclaimed_match': unclaimed_match,
        'payroll_source': payroll['source'],
        'payroll_by_source': payroll['per_source'],
        'match_tiers': [{'employee_pct': w, 'match_pct': m} for w, m in prof.match_tiers()],
        'full_match_pct': prof.full_match_pct(),
        'deferral_for_full_match': prof.deferral_for_full_match(),
        'matched_pct': prof.matched_pct(w2_gross),
        'total_deferral_pct': prof.total_deferral_pct(w2_gross),
        'standard_deduction': std, 'itemized_deductions': itemized,
        'deduction_used': deduction,
        'deduction_basis': 'itemized' if itemized > std else 'standard',
        'taxable_income': round(taxable, 2),
        'federal_income_tax_before_credits': fed_before_credits,
        'credits': credits, 'child_tax_credit': ctc, 'other_dependent_credit': odc,
        'fica': fica,
        'fica_total': fica['total'],
        'take_home': take_home,
        'take_home_monthly': round(take_home / 12.0, 2),
        'section125_deductions': section125,
        'posttax_deductions': payroll['posttax'],
        'federal_income_tax': fed_income_tax, 'self_employment_tax': se_tax,
        # The return. federal_income_tax / taxable_income above are the WAGE picture that
        # drives take-home; these are what is filed, and total_federal_tax and balance_due
        # come from them.
        'agi': agi_all,
        'deduction_basis_return': basis_all,
        'deduction_used_return': round(deduction_all, 2),
        'itemized': itemized_detail,
        'charitable_nonitemizer': round(charity_std, 2),
        'schedule_1a': sched_1a,
        'business': business,
        'taxable_income_return': taxable_all,
        'federal_income_tax_before_credits_return': fed_all_before,
        'federal_income_tax_return': fed_income_tax_all,
        'self_employment_tax_return': se_tax_all,
        'return_tax_effect': round(total_fed - fed_income_tax - se_tax, 2),
        'capital_gains': capital,
        'capital_gains_tax_effect': capital_tax_effect,
        'taxable_income_with_capital': taxable_all,
        'state_capital_effect': state_capital_effect,
        'state_tax_return': state_tax_return,
        'total_federal_tax': total_fed,
        'withheld': withheld,
        'withholding_known': withholding_known,
        'withholding_source': withholding_source,
        'balance_due': balance_due if withholding_known else None,
        'refund': round(-balance_due, 2) if (withholding_known and balance_due < 0) else 0,
        'state': prof.state, 'state_tax_rate': rate, 'state_tax': state_tax,
        'effective_rate': round(total_fed / gross * 100, 1) if gross else 0,
        'quarterly_estimate': round(max(0.0, se_tax_all + (fed_income_tax_all if not withholding_known else 0)) / 4.0, 2),
        'note': 'Approximate: %d federal brackets and deduction limits; no AMT, no QBI '
                'deduction, no hobby-loss or excess-business-loss limits; flat-rate state '
                'approximation. Not tax advice.' % TAX_CONSTANTS_VINTAGE,
    }


@app.route('/api/finance/tax-profile', methods=['GET', 'PUT'])
@require_api_auth
def finance_tax_profile():
    """The household facts behind the tax estimate. Everything here is user-supplied; none
    of it can be inferred from transactions."""
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    prof = TaxProfile.query.filter_by(user_id=uid).first()
    if request.method == 'GET':
        return jsonify({'profile': (prof or _tax_profile(uid)).to_dict(),
                        'saved': prof is not None,
                        'filing_statuses': list(TaxProfile.FILING_STATUSES),
                        'constants_vintage': TAX_CONSTANTS_VINTAGE})
    d = request.get_json() or {}
    if not prof:
        prof = TaxProfile(user_id=uid)
        db.session.add(prof)
    fs = (d.get('filing_status') or '').lower()
    if fs in TaxProfile.FILING_STATUSES:
        prof.filing_status = fs
    for f in ('dependents_under_17', 'dependents_other'):
        if f in d:
            try:
                setattr(prof, f, max(0, int(d[f] or 0)))
            except (TypeError, ValueError):
                pass
    if 'employer_match_tiers' in d:
        prof.employer_match_tiers = _clean_match_tiers(d.get('employer_match_tiers'))

    mode = (d.get('pretax_retirement_mode') or '').lower()
    if mode in ('amount', 'percent'):
        prof.pretax_retirement_mode = mode
    for f in ('pretax_retirement_annual', 'pretax_retirement_pct',
              'roth_retirement_annual', 'roth_retirement_pct',
              'employer_match_rate_pct', 'employer_match_limit_pct',
              'pretax_other_annual', 'itemized_deductions',
              'other_credits_annual', 'state_tax_rate', 'state_exemption_per_person',
              'ytd_federal_withheld', 'ytd_state_withheld',
              'mortgage_interest_annual', 'other_taxes_annual', 'charitable_annual',
              'qualified_overtime_annual', 'car_loan_interest_annual',
              'business_mortgage_interest_annual'):
        if f in d:
            try:
                setattr(prof, f, max(0.0, float(d[f] or 0)))
            except (TypeError, ValueError):
                pass
    if 'business_net_annual' in d:
        # Signed, and blank is a different answer from zero: blank means "use the books".
        raw = d.get('business_net_annual')
        if raw in (None, ''):
            prof.business_net_annual = None
        else:
            try:
                prof.business_net_annual = round(float(raw), 2)
            except (TypeError, ValueError):
                pass
    if 'state' in d:
        prof.state = ((d.get('state') or 'MI').strip().upper()[:2] or 'MI')
    if 'ytd_as_of' in d:
        prof.ytd_as_of = _parse_csv_date((d.get('ytd_as_of') or '').strip())
    if 'notes' in d:
        prof.notes = (d.get('notes') or None)
    db.session.commit()
    return jsonify({'profile': prof.to_dict(), 'saved': True})


@app.route('/api/tax/income-estimate', methods=['GET'])
@require_api_auth
def tax_income_estimate():
    uid = _get_current_user_id()
    if not uid:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        year = request.args.get('year', type=int)
        filing = (request.args.get('filing') or 'mfj').lower()
        return jsonify(_income_tax_estimate(uid, year=year, filing=filing))
    except Exception as e:
        db.session.rollback()   # a failed statement poisons the transaction on PostgreSQL
        logger.error(f"Error in income-tax estimate: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/admin')
@login_required
def admin_page():
    """Render the admin dashboard (admin only)."""
    if not current_user.is_admin():
        return redirect(url_for('portfolio'))
    return render_template('admin.html')


@app.route('/community')
@login_required
def community_page():
    """Render the community discussion page."""
    return render_template('community.html')


# ===================== ADMIN API =====================

@app.route('/api/admin/users', methods=['GET'])
@require_api_auth
def admin_list_users():
    """List all users (admin only)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    users = User.query.order_by(User.created_at.desc()).all()
    return jsonify({'users': [u.to_dict() for u in users]})


@app.route('/api/admin/users/<int:user_id>/role', methods=['PUT'])
@require_api_auth
def admin_change_role(user_id):
    """Change a user's role (admin only)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    data = request.get_json()
    role = data.get('role')
    if role not in ('user', 'moderator', 'admin'):
        return jsonify({'error': 'Invalid role'}), 400
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        return jsonify({'error': 'Cannot change your own role'}), 400
    user.role = role
    db.session.commit()
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/api/admin/users/<int:user_id>/active', methods=['PUT'])
@require_api_auth
def admin_toggle_active(user_id):
    """Enable/disable a user account (admin only)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        return jsonify({'error': 'Cannot disable your own account'}), 400
    data = request.get_json()
    user.is_active = data.get('is_active', True)
    db.session.commit()
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/api/admin/stats', methods=['GET'])
@require_api_auth
def admin_stats():
    """Get admin dashboard stats."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    total_users = User.query.count()
    active_users = User.query.filter_by(is_active=True).count()
    total_threads = DiscussionThread.query.count()
    total_holdings = Portfolio.query.count()
    return jsonify({
        'total_users': total_users,
        'active_users': active_users,
        'total_threads': total_threads,
        'total_holdings': total_holdings,
    })


# ===================== GROUPS & PERMISSIONS (RBAC) =====================

# Canonical permission registry. A user's effective permissions = the union across
# their groups; admins bypass and implicitly hold every permission. Add a key here
# and it becomes assignable in the admin Groups UI; gate a feature with
# @require_permission('key') or user_has_permission(user, 'key').
PERMISSIONS = {
    'ai_analysis': 'Use AI analysis (holding/tax/SOP reads)',
    'paper_trading': 'Access the Paper Trading module',
    'copy_trading': 'Use copy trading / follow traders',
    'community_post': 'Post and reply in the Community',
    'tax_center': 'Access the Tax Center',
    'premium_intervals': 'Unlock faster refresh/alert intervals',
    'unlimited_watchlist': 'Remove watchlist size limits',
    'data_export': 'Export portfolio / tax data',
    'api_tokens': 'Create Personal Access Tokens (API / AI access)',
    'plaid_link': 'Connect bank/brokerage accounts via Plaid and see the data they return',
}


def _effective_permissions(user):
    """Set of permission keys a user effectively has. Admins get everything."""
    if user is None:
        return set()
    if user.is_admin():
        return set(PERMISSIONS.keys())
    return {p for p in user.group_permissions() if p in PERMISSIONS}


def user_has_permission(user, perm):
    return perm in _effective_permissions(user)


def require_permission(perm):
    """Decorator to gate an endpoint on a permission (admins always pass)."""
    def wrapper(f):
        @wraps(f)
        def inner(*args, **kwargs):
            uid = _get_current_user_id()
            user = User.query.get(uid) if uid else None
            if not user:
                return jsonify({'error': 'Authentication required'}), 401
            if not user_has_permission(user, perm):
                return jsonify({'error': 'Permission denied', 'missing_permission': perm}), 403
            return f(*args, **kwargs)
        return inner
    return wrapper


def _seed_default_groups():
    """Create built-in groups once, so the RBAC system is usable out of the box."""
    try:
        if Group.query.count() > 0:
            return
        defaults = [
            ('Members', 'Baseline access for all standard members.',
             ['ai_analysis', 'paper_trading', 'community_post', 'tax_center', 'data_export'], True),
            ('Premium', 'Paid tier — everything, including faster intervals and no limits.',
             list(PERMISSIONS.keys()), True),
        ]
        for name, desc, perms, is_sys in defaults:
            db.session.add(Group(name=name, description=desc, permissions=perms, is_system=is_sys))
        db.session.commit()
        logger.info("✓ Seeded default permission groups")
    except Exception as e:
        db.session.rollback()
        logger.warning(f"Could not seed default groups: {e}")


@app.route('/api/user/permissions', methods=['GET'])
@require_api_auth
def get_my_permissions():
    """The current user's effective permissions + the full registry (for UI gating)."""
    uid = _get_current_user_id()
    user = User.query.get(uid) if uid else None
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    return jsonify({
        'permissions': sorted(_effective_permissions(user)),
        'is_admin': user.is_admin(),
        'registry': PERMISSIONS,
        'groups': [{'id': g.id, 'name': g.name} for g in (user.groups or [])],
    })


@app.route('/api/admin/permissions', methods=['GET'])
@require_api_auth
def admin_list_permissions():
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    return jsonify({'permissions': PERMISSIONS})


@app.route('/api/admin/groups', methods=['GET'])
@require_api_auth
def admin_list_groups():
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    groups = Group.query.order_by(Group.name.asc()).all()
    return jsonify({'groups': [g.to_dict(member_count=len(g.members)) for g in groups],
                    'registry': PERMISSIONS})


@app.route('/api/admin/groups', methods=['POST'])
@require_api_auth
def admin_create_group():
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    data = request.get_json() or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    if Group.query.filter(db.func.lower(Group.name) == name.lower()).first():
        return jsonify({'error': 'A group with that name already exists'}), 400
    perms = [p for p in (data.get('permissions') or []) if p in PERMISSIONS]
    g = Group(name=name[:60], description=(data.get('description') or '').strip() or None,
              permissions=perms, is_system=False)
    db.session.add(g)
    db.session.commit()
    return jsonify(g.to_dict(member_count=0)), 201


@app.route('/api/admin/groups/<int:group_id>', methods=['PUT'])
@require_api_auth
def admin_update_group(group_id):
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    g = Group.query.get_or_404(group_id)
    data = request.get_json() or {}
    if 'name' in data and g.is_system:
        return jsonify({'error': 'Cannot rename a system group'}), 400
    if 'name' in data:
        name = (data.get('name') or '').strip()
        if not name:
            return jsonify({'error': 'Name cannot be empty'}), 400
        clash = Group.query.filter(db.func.lower(Group.name) == name.lower(), Group.id != group_id).first()
        if clash:
            return jsonify({'error': 'A group with that name already exists'}), 400
        g.name = name[:60]
    if 'description' in data:
        g.description = (data.get('description') or '').strip() or None
    if 'permissions' in data:
        g.permissions = [p for p in (data.get('permissions') or []) if p in PERMISSIONS]
    db.session.commit()
    return jsonify(g.to_dict(member_count=len(g.members)))


@app.route('/api/admin/groups/<int:group_id>', methods=['DELETE'])
@require_api_auth
def admin_delete_group(group_id):
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    g = Group.query.get_or_404(group_id)
    if g.is_system:
        return jsonify({'error': 'Cannot delete a built-in system group'}), 400
    g.members = []  # drop association rows
    db.session.delete(g)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/admin/users/<int:user_id>/groups', methods=['PUT'])
@require_api_auth
def admin_set_user_groups(user_id):
    """Replace a user's group memberships with the provided list of group ids."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    user = User.query.get_or_404(user_id)
    ids = (request.get_json() or {}).get('group_ids') or []
    groups = Group.query.filter(Group.id.in_(ids)).all() if ids else []
    user.groups = groups
    db.session.commit()
    return jsonify({'success': True, 'user': user.to_dict()})


# ===================== COMMUNITY API =====================

@app.route('/api/community/threads', methods=['GET'])
@require_api_auth
def list_threads():
    """List discussion threads with optional category filter."""
    category = request.args.get('category', 'all')
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 20))
    
    query = DiscussionThread.query
    if category != 'all':
        query = query.filter_by(category=category)
    query = query.order_by(DiscussionThread.pinned.desc(), DiscussionThread.created_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    
    threads = []
    for t in pagination.items:
        td = t.to_dict()
        td['reply_count'] = ThreadReply.query.filter_by(thread_id=t.id).count()
        threads.append(td)
    
    return jsonify({
        'threads': threads,
        'total': pagination.total,
        'pages': pagination.pages,
        'current_page': page,
    })


@app.route('/api/community/threads', methods=['POST'])
@require_api_auth
def create_thread():
    """Create a new discussion thread."""
    data = request.get_json()
    title = (data.get('title') or '').strip()
    body = (data.get('body') or '').strip()
    if not title or not body:
        return jsonify({'error': 'Title and body are required'}), 400
    
    thread = DiscussionThread(
        user_id=current_user.id,
        title=title[:200],
        body=body[:10000],
        symbol=(data.get('symbol') or '').upper()[:10] or None,
        category=data.get('category', 'general'),
    )
    db.session.add(thread)
    db.session.commit()
    return jsonify({'success': True, 'thread': thread.to_dict()}), 201


@app.route('/api/community/threads/<int:thread_id>', methods=['GET'])
@require_api_auth
def get_thread(thread_id):
    """Get a single thread with its replies."""
    thread = DiscussionThread.query.get_or_404(thread_id)
    thread.views = (thread.views or 0) + 1
    db.session.commit()
    
    td = thread.to_dict()
    replies = ThreadReply.query.filter_by(thread_id=thread_id)\
        .order_by(ThreadReply.created_at.asc()).all()
    td['replies'] = [r.to_dict() for r in replies]
    
    # Include current user's votes
    votes = ThreadVote.query.filter_by(user_id=current_user.id, thread_id=thread_id).all()
    user_votes = {}
    for v in votes:
        key = f'reply_{v.reply_id}' if v.reply_id else 'thread'
        user_votes[key] = v.vote
    td['user_votes'] = user_votes
    
    return jsonify(td)


@app.route('/api/community/threads/<int:thread_id>/replies', methods=['POST'])
@require_api_auth
def add_reply(thread_id):
    """Add a reply to a thread."""
    thread = DiscussionThread.query.get_or_404(thread_id)
    if thread.locked:
        return jsonify({'error': 'Thread is locked'}), 403
    
    data = request.get_json()
    body = (data.get('body') or '').strip()
    if not body:
        return jsonify({'error': 'Reply body is required'}), 400
    
    reply = ThreadReply(
        thread_id=thread_id,
        user_id=current_user.id,
        body=body[:10000],
    )
    db.session.add(reply)
    thread.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'success': True, 'reply': reply.to_dict()}), 201


@app.route('/api/community/threads/<int:thread_id>/vote', methods=['POST'])
@require_api_auth
def vote_thread(thread_id):
    """Upvote/downvote a thread."""
    thread = DiscussionThread.query.get_or_404(thread_id)
    data = request.get_json()
    vote_val = data.get('vote', 1)
    if vote_val not in (1, -1):
        return jsonify({'error': 'Vote must be 1 or -1'}), 400
    
    existing = ThreadVote.query.filter_by(
        user_id=current_user.id, thread_id=thread_id, reply_id=None
    ).first()
    
    if existing:
        if existing.vote == vote_val:
            # Remove vote
            thread.upvotes = (thread.upvotes or 0) - vote_val
            db.session.delete(existing)
        else:
            # Change vote
            thread.upvotes = (thread.upvotes or 0) + (vote_val - existing.vote)
            existing.vote = vote_val
    else:
        thread.upvotes = (thread.upvotes or 0) + vote_val
        db.session.add(ThreadVote(
            user_id=current_user.id, thread_id=thread_id, reply_id=None, vote=vote_val
        ))
    
    db.session.commit()
    return jsonify({'success': True, 'upvotes': thread.upvotes})


@app.route('/api/community/replies/<int:reply_id>/vote', methods=['POST'])
@require_api_auth
def vote_reply(reply_id):
    """Upvote/downvote a reply."""
    reply = ThreadReply.query.get_or_404(reply_id)
    data = request.get_json()
    vote_val = data.get('vote', 1)
    if vote_val not in (1, -1):
        return jsonify({'error': 'Vote must be 1 or -1'}), 400
    
    existing = ThreadVote.query.filter_by(
        user_id=current_user.id, thread_id=reply.thread_id, reply_id=reply_id
    ).first()
    
    if existing:
        if existing.vote == vote_val:
            reply.upvotes = (reply.upvotes or 0) - vote_val
            db.session.delete(existing)
        else:
            reply.upvotes = (reply.upvotes or 0) + (vote_val - existing.vote)
            existing.vote = vote_val
    else:
        reply.upvotes = (reply.upvotes or 0) + vote_val
        db.session.add(ThreadVote(
            user_id=current_user.id, thread_id=reply.thread_id, reply_id=reply_id, vote=vote_val
        ))
    
    db.session.commit()
    return jsonify({'success': True, 'upvotes': reply.upvotes})


@app.route('/api/community/threads/<int:thread_id>', methods=['DELETE'])
@require_api_auth
def delete_thread(thread_id):
    """Delete a thread (author or moderator)."""
    thread = DiscussionThread.query.get_or_404(thread_id)
    if thread.user_id != current_user.id and not current_user.is_moderator():
        return jsonify({'error': 'Unauthorized'}), 403
    db.session.delete(thread)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/community/threads/<int:thread_id>/lock', methods=['PUT'])
@require_api_auth
def lock_thread(thread_id):
    """Lock/unlock a thread (moderator only)."""
    if not current_user.is_moderator():
        return jsonify({'error': 'Unauthorized'}), 403
    thread = DiscussionThread.query.get_or_404(thread_id)
    data = request.get_json()
    thread.locked = data.get('locked', True)
    db.session.commit()
    return jsonify({'success': True, 'locked': thread.locked})


@app.route('/api/community/threads/<int:thread_id>/pin', methods=['PUT'])
@require_api_auth
def pin_thread(thread_id):
    """Pin/unpin a thread (moderator only)."""
    if not current_user.is_moderator():
        return jsonify({'error': 'Unauthorized'}), 403
    thread = DiscussionThread.query.get_or_404(thread_id)
    data = request.get_json()
    thread.pinned = data.get('pinned', True)
    db.session.commit()
    return jsonify({'success': True, 'pinned': thread.pinned})


@app.route('/api/community/online', methods=['GET'])
@require_api_auth
def online_users():
    """List recently active users (active in last 5 minutes)."""
    cutoff = datetime.utcnow() - timedelta(minutes=5)
    users = User.query.filter(User.last_active >= cutoff).all()
    return jsonify({'online': [{'id': u.id, 'name': u.name, 'picture_url': u.picture_url} for u in users]})


# ===================== COPY TRADING MEMBER API =====================

@app.route('/api/copytrading/members', methods=['GET'])
@require_api_auth
def list_copy_trading_members():
    """List users who have opted in to member copy trading."""
    members = User.query.filter_by(copy_trading_enabled=True, is_active=True).all()
    result = []
    for m in members:
        holdings_count = Portfolio.query.filter_by(user_id=m.id).count()
        follower_count = CopyTradingFollow.query.filter_by(leader_id=m.id).count()
        is_following = CopyTradingFollow.query.filter_by(
            follower_id=current_user.id, leader_id=m.id
        ).first() is not None
        result.append({
            'id': m.id,
            'name': m.name,
            'picture_url': m.picture_url,
            'bio': m.bio,
            'holdings_count': holdings_count,
            'follower_count': follower_count,
            'is_following': is_following,
            'member_since': m.created_at.isoformat() if m.created_at else None,
        })
    return jsonify({'members': result})


@app.route('/api/copytrading/opt-in', methods=['POST'])
@require_api_auth
def toggle_copy_trading():
    """Toggle copy trading opt-in for current user."""
    data = request.get_json()
    current_user.copy_trading_enabled = data.get('enabled', False)
    if data.get('bio') is not None:
        current_user.bio = (data['bio'] or '')[:500]
    db.session.commit()
    return jsonify({'success': True, 'enabled': current_user.copy_trading_enabled})


@app.route('/api/copytrading/follow/<int:leader_id>', methods=['POST'])
@require_api_auth
def follow_member(leader_id):
    """Follow a member for copy trading."""
    if leader_id == current_user.id:
        return jsonify({'error': 'Cannot follow yourself'}), 400
    leader = User.query.get_or_404(leader_id)
    if not leader.copy_trading_enabled:
        return jsonify({'error': 'This user has not enabled copy trading'}), 400
    existing = CopyTradingFollow.query.filter_by(
        follower_id=current_user.id, leader_id=leader_id
    ).first()
    if existing:
        return jsonify({'error': 'Already following'}), 400
    db.session.add(CopyTradingFollow(follower_id=current_user.id, leader_id=leader_id))
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/copytrading/unfollow/<int:leader_id>', methods=['POST'])
@require_api_auth
def unfollow_member(leader_id):
    """Unfollow a copy trading member."""
    follow = CopyTradingFollow.query.filter_by(
        follower_id=current_user.id, leader_id=leader_id
    ).first()
    if follow:
        db.session.delete(follow)
        db.session.commit()
    return jsonify({'success': True})


@app.route('/api/copytrading/status', methods=['GET'])
@require_api_auth
def copy_trading_status():
    """Get current user's copy trading status."""
    return jsonify({
        'enabled': current_user.copy_trading_enabled or False,
        'bio': current_user.bio or '',
        'follower_count': CopyTradingFollow.query.filter_by(leader_id=current_user.id).count(),
        'following_count': CopyTradingFollow.query.filter_by(follower_id=current_user.id).count(),
    })


@app.route('/api/user/heartbeat', methods=['POST'])
@require_api_auth
def user_heartbeat():
    """Update user's last active timestamp."""
    current_user.last_active = datetime.utcnow()
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/user/preferences', methods=['GET'])
@require_api_auth
def get_preferences():
    """Get current user's preferences."""
    prefs = current_user.preferences or {}
    return jsonify({'preferences': prefs})


@app.route('/api/user/preferences', methods=['PUT'])
@require_api_auth
def save_preferences():
    """Save current user's preferences."""
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({'error': 'Invalid data'}), 400
    # Only allow known safe keys
    allowed = {'darkMode', 'autoRefreshWatchlist', 'notificationsEnabled',
                'defaultPeriod', 'defaultChartType'}
    prefs = {k: v for k, v in data.items() if k in allowed}
    current_user.preferences = {**(current_user.preferences or {}), **prefs}
    db.session.commit()
    return jsonify({'success': True, 'preferences': current_user.preferences})


@app.route('/api/user/profile', methods=['GET'])
@require_api_auth
def get_user_profile():
    """Current user's profile (self)."""
    return jsonify({'user': current_user.to_dict()})


@app.route('/api/user/profile', methods=['PUT'])
@require_api_auth
def update_user_profile():
    """Update the current user's own editable profile fields (name, bio)."""
    data = request.get_json() or {}
    if 'name' in data:
        name = (data.get('name') or '').strip()
        if name:
            current_user.name = name[:255]
    if 'bio' in data:
        bio = (data.get('bio') or '').strip()
        current_user.bio = bio[:2000] or None
    db.session.commit()
    return jsonify({'success': True, 'user': current_user.to_dict()})


# ===================== ACCOUNT LIFECYCLE (soft-delete) =====================

def _soft_delete_user(user, by_id):
    """Mark an account deleted: scrub display PII, disable login, kill sessions.
    google_id is KEPT so re-login can restore it within the retention window; rows
    are retained (anonymized) until an admin hard-purges."""
    user.deleted_at = datetime.utcnow()
    user.deleted_by = by_id
    user.is_active = False
    user.email = f'deleted+{user.id}@deleted.invalid'  # unique per id, frees the real address
    user.name = 'Deleted User'
    user.picture_url = None
    user.bio = None
    # Invalidate every session/PAT so existing tokens stop working immediately.
    try:
        from models import UserSession
        UserSession.query.filter_by(user_id=user.id).delete()
    except Exception as e:
        logger.warning(f"Could not clear sessions for deleted user {user.id}: {e}")


@app.route('/api/user/account', methods=['DELETE'])
@require_api_auth
def delete_own_account():
    """Self-serve soft-delete of the current user's own account."""
    try:
        uid = _get_current_user_id()
        if not uid:
            return jsonify({'error': 'Authentication required'}), 401
        user = User.query.get(uid)
        if not user or user.is_deleted():
            return jsonify({'error': 'Not found'}), 404
        _soft_delete_user(user, by_id=uid)
        db.session.commit()
        try:
            logout_user()
            session.clear()
        except Exception:
            pass
        return jsonify({'success': True, 'message': 'Account deleted. Signing you out. Logging back in with the same Google account within the retention window will restore it.'})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting own account: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/users/<int:user_id>/delete', methods=['PUT'])
@require_api_auth
def admin_soft_delete_user(user_id):
    """Admin soft-delete of a member (reversible)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    if user_id == current_user.id:
        return jsonify({'error': 'Use the account page to delete your own account'}), 400
    user = User.query.get_or_404(user_id)
    if user.is_deleted():
        return jsonify({'error': 'Already deleted'}), 400
    _soft_delete_user(user, by_id=current_user.id)
    db.session.commit()
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/api/admin/users/<int:user_id>/restore', methods=['PUT'])
@require_api_auth
def admin_restore_user(user_id):
    """Admin restore of a soft-deleted member. PII stays scrubbed until the user next
    logs in (which re-hydrates it from Google)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    user = User.query.get_or_404(user_id)
    if not user.is_deleted():
        return jsonify({'error': 'Account is not deleted'}), 400
    user.deleted_at = None
    user.deleted_by = None
    user.is_active = True
    db.session.commit()
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/api/admin/users/<int:user_id>/purge', methods=['DELETE'])
@require_api_auth
def admin_purge_user(user_id):
    """Admin HARD-purge: permanently delete a user and ALL their data. Irreversible.
    Requires the user to be soft-deleted first (two-step safety)."""
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403
    if user_id == current_user.id:
        return jsonify({'error': 'Cannot purge your own account'}), 400
    user = User.query.get_or_404(user_id)
    if not user.is_deleted():
        return jsonify({'error': 'Soft-delete the account before purging'}), 400
    try:
        # Shared with the scheduled retention job (retention.py) so the cascade has exactly
        # one definition — a second copy would drift the moment a model is added.
        from retention import purge_user_record
        uid = purge_user_record(db, user)
        db.session.commit()
        return jsonify({'success': True, 'purged_user_id': uid})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error purging user {user_id}: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/auth/token', methods=['POST'])
@login_required
def create_api_token():
    """Mint a Personal Access Token for programmatic API access (automation/agent).

    Requires an interactive logged-in session (cannot be created from another token)
    AND the 'api_tokens' permission (admins bypass). Returns the token ONCE. Send it
    as `Authorization: Bearer <token>` on API requests. Tokens expire in 30 days and
    can be revoked via DELETE /api/auth/token.
    """
    if not user_has_permission(current_user, 'api_tokens'):
        return jsonify({'error': 'You do not have permission to create API tokens. Ask an admin to grant the "api_tokens" permission.'}), 403
    try:
        from models import UserSession
        import secrets as _secrets
        token = _secrets.token_urlsafe(32)
        sess = UserSession(
            user_id=current_user.id,
            session_token=token,
            expires_at=datetime.utcnow() + timedelta(days=30)
        )
        db.session.add(sess)
        db.session.commit()
        # Verify it actually persisted and is readable back (catches silent write failures)
        check = UserSession.query.filter_by(session_token=token).first()
        if not check:
            return jsonify({'error': 'Token did not persist (DB write silently failed)'}), 500
        return jsonify({
            'token': token,
            'token_type': 'Bearer',
            'expires_in_days': 30,
            'persisted': True,
            'usage': 'Send header: Authorization: Bearer <token>'
        })
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error creating API token: {e}", exc_info=True)
        return jsonify({'error': f'Failed to create token: {type(e).__name__}: {str(e)}'}), 500


@app.route('/api/auth/token', methods=['DELETE'])
@require_api_auth
def revoke_api_token():
    """Revoke a Personal Access Token. Body {"token": "..."} to revoke a specific token,
    or omit to revoke the Bearer token used on this request. Only revokes your own tokens.
    """
    try:
        from models import UserSession
        user = getattr(request, 'current_user', None) or current_user
        data = request.get_json(silent=True) or {}
        target = data.get('token')
        if not target:
            auth_header = request.headers.get('Authorization', '')
            if auth_header.startswith('Bearer '):
                target = auth_header[7:]
        if not target:
            return jsonify({'error': 'No token specified'}), 400
        sess = UserSession.query.filter_by(session_token=target, user_id=user.id).first()
        if not sess:
            return jsonify({'error': 'Token not found'}), 404
        db.session.delete(sess)
        db.session.commit()
        return jsonify({'success': True, 'revoked': True})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error revoking API token: {e}")
        return jsonify({'error': 'Failed to revoke token'}), 500


@app.route('/api/analyze', methods=['POST'])
def analyze_stock():
    """Analyze a stock symbol and return comprehensive results."""
    logger.info("Starting stock analysis...")
    try:
        data = request.get_json()
        if data is None:
            logger.error("No JSON data in request")
            return jsonify({'error': 'No JSON data provided'}), 400
        
        symbol = data.get('symbol', 'AAPL').upper()
        logger.info(f"Analyzing symbol: {symbol}")
        period = data.get('period', '6mo')
        interval = data.get('interval', '1d')
        chart_type = data.get('chart_type', 'candlestick')
        
        # Fetch stock data
        logger.info(f"Fetching data for {symbol} (period={period}, interval={interval})")
        stock_data = data_fetcher.fetch_stock_data(symbol, period, interval)
        
        if stock_data is None:
            logger.error(f"No data returned for {symbol} - check Yahoo Finance API status")
            return jsonify({
                'error': f'Unable to fetch data for {symbol}. Yahoo Finance may be rate limiting or the symbol may be invalid.',
                'symbol': symbol,
                'suggestion': 'Try again in a few moments or verify the symbol is correct.'
            }), 503
        
        if stock_data.empty:
            logger.error(f"Empty dataframe for {symbol}")
            return jsonify({
                'error': f'No data available for {symbol}',
                'symbol': symbol,
                'suggestion': 'Please verify the symbol is correct.'
            }), 404
        
        logger.info(f"Data fetched: {len(stock_data)} rows")
        
        # Calculate indicators
        logger.debug("Calculating technical indicators...")
        try:
            stock_data = pattern_recognizer.calculate_indicators(stock_data)
        except Exception as e:
            logger.error(f"Error calculating indicators: {e}")
            return jsonify({'error': f'Error calculating indicators: {str(e)}'}), 500
        
        # Generate chart
        logger.debug(f"Generating {chart_type} chart...")
        try:
            if chart_type == 'line':
                chart_base64 = chart_generator.generate_line_chart(
                    stock_data, symbol
                )
            elif chart_type == 'volume':
                chart_base64 = chart_generator.generate_volume_chart(
                    stock_data, symbol
                )
            else:  # Default to candlestick
                chart_base64 = chart_generator.generate_candlestick_chart(
                    stock_data, symbol
                )
        except Exception as e:
            logger.error(f"Error generating chart: {e}")
            # Continue without chart
            chart_base64 = ""
        
        # Detect patterns
        logger.debug("Detecting patterns...")
        try:
            candlestick_patterns = pattern_recognizer.detect_candlestick_patterns(stock_data)
            support_resistance = pattern_recognizer.detect_support_resistance(stock_data)
            trend = pattern_recognizer.detect_trend(stock_data)
            signals = pattern_recognizer.generate_signals(stock_data)
        except Exception as e:
            logger.error(f"Error detecting patterns: {e}")
            candlestick_patterns = []
            support_resistance = {'support': [], 'resistance': []}
            trend = 'unknown'
            signals = {}
        
        # Get latest values
        try:
            latest = stock_data.iloc[-1]
            prev = stock_data.iloc[-2] if len(stock_data) > 1 else latest
        except Exception as e:
            logger.error(f"Error accessing stock data: {e}")
            return jsonify({'error': f'Error processing stock data: {str(e)}'}), 500
        
        # Prepare indicators summary
        try:
            indicators = {
                'RSI': round(float(latest.get('RSI', 0)), 2) if pd.notna(latest.get('RSI')) else 0,
                'MACD': round(float(latest.get('MACD', 0)), 4) if pd.notna(latest.get('MACD')) else 0,
                'MACD_Signal': round(float(latest.get('MACD_Signal', 0)), 4) if pd.notna(latest.get('MACD_Signal')) else 0,
                'SMA_20': round(float(latest.get('SMA_20', 0)), 2) if pd.notna(latest.get('SMA_20')) else 0,
                'SMA_50': round(float(latest.get('SMA_50', 0)), 2) if pd.notna(latest.get('SMA_50')) else 0,
                'BB_High': round(float(latest.get('BB_High', 0)), 2) if pd.notna(latest.get('BB_High')) else 0,
                'BB_Low': round(float(latest.get('BB_Low', 0)), 2) if pd.notna(latest.get('BB_Low')) else 0,
            }
        except Exception as e:
            logger.error(f"Error preparing indicators: {e}")
            indicators = {'RSI': 0, 'MACD': 0, 'MACD_Signal': 0, 'SMA_20': 0, 'SMA_50': 0, 'BB_High': 0, 'BB_Low': 0}
        
        # LLM analysis
        logger.debug("Running LLM analysis...")
        try:
            llm_analysis = llm_analyzer.analyze_chart(
                chart_base64,
                symbol,
                indicators,
                candlestick_patterns,
                context=f"Current trend: {trend}"
            )
        except Exception as e:
            logger.error(f"Error in LLM analysis: {e}")
            llm_analysis = f"Error performing AI analysis: {str(e)}"
        
        # ML Pattern Detection (Phase 2)
        ml_patterns = []
        ml_prediction = None
        if PHASE2_ENABLED and ml_detector:
            logger.debug("Detecting ML patterns...")
            try:
                ml_patterns = ml_detector.detect_patterns(stock_data, symbol)
                logger.info(f"Detected {len(ml_patterns)} ML patterns")
            except Exception as e:
                logger.error(f"Error detecting ML patterns: {e}")
            
            logger.debug("Generating ML prediction...")
            try:
                ml_prediction = ml_detector.make_prediction(stock_data, symbol)
                if ml_prediction:
                    logger.info(f"ML Prediction: {ml_prediction['predicted_direction']} ({ml_prediction['confidence']*100:.1f}% confidence)")
            except Exception as e:
                logger.error(f"Error making ML prediction: {e}")
        
        # Phase 3: Advanced Analysis
        sentiment_analysis = None
        risk_analysis = None
        timing_analysis = None
        if PHASE3_ENABLED:
            logger.debug("Running Phase 3 analysis...")
            try:
                sentiment_analysis = sentiment_analyzer.analyze_sentiment(stock_data, symbol)
                logger.info(f"Sentiment: {sentiment_analysis.get('sentiment_label', 'N/A')}")
            except Exception as e:
                logger.error(f"Error in sentiment analysis: {e}")
            
            try:
                risk_analysis = risk_analyzer.comprehensive_risk_analysis(stock_data, symbol)
                logger.info(f"Risk Score: {risk_analysis.get('overall_risk_score', 'N/A')}")
            except Exception as e:
                logger.error(f"Error in risk analysis: {e}")
            
            try:
                timing_analysis = {
                    'entry': trading_time_analyzer.analyze_entry_points(stock_data, symbol),
                    'exit': trading_time_analyzer.analyze_exit_points(stock_data, symbol),
                    'volume': trading_time_analyzer.analyze_volume_profile(stock_data, symbol)
                }
                logger.info(f"Entry Score: {timing_analysis['entry'].get('entry_score', 'N/A')}")
            except Exception as e:
                logger.error(f"Error in timing analysis: {e}")
        
        # Company info
        logger.debug("Fetching company info...")
        try:
            company_info = data_fetcher.get_company_info(symbol)
        except Exception as e:
            logger.error(f"Error fetching company info: {e}")
            company_info = {'name': symbol, 'sector': 'N/A', 'industry': 'N/A', 'market_cap': 'N/A', 'description': 'N/A'}
        
        # Prepare response
        try:
            response = {
                'symbol': symbol,
                'company_info': company_info,
                'current_price': round(float(latest['Close']), 2),
                'price_change': round(float(latest['Close'] - prev['Close']), 2),
                'price_change_pct': round(float((latest['Close'] - prev['Close']) / prev['Close'] * 100), 2) if float(prev['Close']) != 0 else 0,
                'volume': int(latest['Volume']) if not pd.isna(latest['Volume']) else 0,
                'trend': trend,
                'chart': f'data:image/png;base64,{chart_base64}' if chart_base64 else '',
                'indicators': indicators,
                'signals': signals,
                'support_resistance': {
                    'support': [round(float(x), 2) for x in support_resistance['support'][-3:]] if support_resistance['support'] else [],
                    'resistance': [round(float(x), 2) for x in support_resistance['resistance'][-3:]] if support_resistance['resistance'] else []
                },
                'patterns': candlestick_patterns,
                'ml_patterns': ml_patterns,
                'ml_prediction': ml_prediction,
                'sentiment': sentiment_analysis,
                'risk': risk_analysis,
                'timing': timing_analysis,
                'llm_analysis': llm_analysis
            }
        except Exception as e:
            logger.error(f"Error preparing response: {e}")
            logger.error(traceback.format_exc())
            return jsonify({'error': f'Error preparing response: {str(e)}'}), 500
        
        logger.info(f"✓ Analysis complete for {symbol}")
        return jsonify(response)
        
    except Exception as e:
        logger.error(f"Error analyzing stock: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e), 'traceback': traceback.format_exc()}), 500


@app.route('/api/technical-chart', methods=['POST'])
def generate_technical_chart():
    """Generate technical chart with customizable indicators."""
    try:
        data = request.get_json()
        if data is None:
            return jsonify({'error': 'No JSON data provided'}), 400
        
        symbol = data.get('symbol', 'AAPL').upper()
        period = data.get('period', '6mo')
        interval = data.get('interval', '1d')
        indicators = data.get('indicators', [])  # ['rsi', 'macd', 'bb', 'ma']
        
        logger.info(f"Generating technical chart for {symbol} with indicators: {indicators}")
        
        # Fetch stock data
        stock_data = data_fetcher.fetch_stock_data(symbol, period, interval)
        
        if stock_data is None or stock_data.empty:
            return jsonify({'error': f'No data found for {symbol}'}), 404
        
        # Generate technical chart
        chart_base64 = chart_generator.generate_technical_chart(
            stock_data, symbol, indicators
        )
        
        # Get current stats
        latest = stock_data.iloc[-1]
        current_price = float(latest['Close'])
        prev_close = float(stock_data.iloc[-2]['Close']) if len(stock_data) > 1 else current_price
        price_change = current_price - prev_close
        price_change_pct = (price_change / prev_close * 100) if prev_close != 0 else 0
        
        return jsonify({
            'symbol': symbol,
            'chart': f'data:image/png;base64,{chart_base64}',
            'current_price': round(current_price, 2),
            'price_change': round(price_change, 2),
            'price_change_pct': round(price_change_pct, 2),
            'indicators': indicators
        })
        
    except Exception as e:
        logger.error(f"Error generating technical chart: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/health', methods=['GET'])
@app.route('/api/health', methods=['GET'])
def health_check():
    """LIVENESS: is this process alive? Always 200 while it can answer at all.

    Deliberately does NOT fail when the database or auth stack is broken. Liveness failing
    kills and restarts the pod, so reporting a persistent migration failure here would
    produce a restart loop instead of a diagnosis. Readiness is the probe that should react
    to a degraded app — see /health/ready.
    """
    return jsonify({
        'status': 'healthy',
        'message': 'Server is running',
        'git_commit': os.environ.get('GIT_COMMIT', 'unknown'),
        'phase2_enabled': bool(PHASE2_ENABLED),
        'routes_registered': [str(rule) for rule in app.url_map.iter_rules()]
    })


@app.route('/health/ready', methods=['GET'])
def readiness_check():
    """READINESS: should this pod receive traffic?

    503 when the auth stack failed to initialize. A pod that cannot authenticate anyone has
    nothing useful to serve — it answers 401 on every authenticated endpoint, which reads
    like a login bug rather than a broken deploy. Failing readiness instead takes it out of
    the load balancer, so a rolling update stalls with the previous pods still serving
    rather than replacing them with broken ones.
    """
    if not PHASE2_ENABLED:
        return jsonify({
            'status': 'degraded',
            'ready': False,
            'reason': 'Database or authentication failed to initialize at startup. '
                      'Authenticated endpoints cannot work. See the startup logs.',
            'git_commit': os.environ.get('GIT_COMMIT', 'unknown'),
        }), 503
    return jsonify({'status': 'ready', 'ready': True,
                    'git_commit': os.environ.get('GIT_COMMIT', 'unknown')})


@app.route('/api/import-data', methods=['POST'])
def import_data():
    """One-time data import from SQLite export JSON. Remove after use."""
    import_key = os.environ.get('IMPORT_KEY', '')
    provided_key = request.headers.get('X-Import-Key', '')
    if not import_key or provided_key != import_key:
        return jsonify({'error': 'Unauthorized'}), 401

    if not PHASE2_ENABLED:
        return jsonify({'error': 'Database not initialized'}), 503

    from models import db
    from sqlalchemy import text

    data = request.get_json()
    if not data:
        return jsonify({'error': 'No JSON data provided'}), 400

    results = {}
    # Import order matters for foreign keys
    table_order = [
        'users', 'user_sessions', 'watchlist', 'portfolio_accounts', 'portfolio',
        'transactions', 'options_positions', 'alerts', 'market_conditions',
        'portfolio_snapshots', 'alert_suggestions', 'dividends',
        'discussion_threads', 'thread_replies', 'thread_votes', 'copy_trading_follows',
    ]

    for table in table_order:
        if table not in data:
            continue
        rows = data[table]
        if not rows:
            continue

        imported = 0
        for row in rows:
            cols = list(row.keys())
            col_list = ', '.join(f'"{c}"' for c in cols)
            placeholders = ', '.join(f':{c}' for c in cols)
            sql = text(f'INSERT INTO "{table}" ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING')
            try:
                db.session.execute(sql, row)
                imported += 1
            except Exception as e:
                db.session.rollback()
                logger.warning(f"Import error in {table}: {e}")
                continue

        # Reset sequence
        try:
            db.session.execute(text(
                f"SELECT setval('{table}_id_seq', COALESCE((SELECT MAX(id) FROM \"{table}\"), 0) + 1, false)"
            ))
        except Exception:
            pass

        db.session.commit()
        results[table] = f"{imported}/{len(rows)}"

    return jsonify({'results': results})


@app.route('/api/version', methods=['GET'])
def version():
    """Return the deployed commit SHA for deployment verification."""
    return jsonify({'commit': os.environ.get('GIT_COMMIT', 'unknown')})


@app.route('/api/status', methods=['GET'])
def check_status():
    """Check system status."""
    ollama_status = llm_analyzer.check_ollama_status()
    return jsonify({
        'status': 'ok',
        'ollama': ollama_status
    })


@app.route('/api/pattern-info/<pattern_name>', methods=['GET'])
def get_pattern_info(pattern_name):
    """Get information about a specific pattern."""
    try:
        explanation = llm_analyzer.get_pattern_explanation(pattern_name)
        return jsonify({
            'pattern': pattern_name,
            'explanation': explanation
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/compare', methods=['POST'])
@require_api_auth
def compare_stocks():
    """Compare multiple stocks with optional chart."""
    try:
        data = request.get_json()
        symbols = data.get('symbols', [])
        period = data.get('period', '6mo')
        normalize = data.get('normalize', True)
        include_chart = data.get('include_chart', False)
        
        if not symbols:
            return jsonify({'error': 'No symbols provided'}), 400
        
        # The cap bounds outbound work. Symbols now go out in a single batched request
        # rather than one rate-limited call each, so a longer watchlist no longer costs
        # proportionally more — but a cap still stops one caller asking for hundreds.
        if len(symbols) > 50:
            return jsonify({'error': 'Maximum 50 symbols per request',
                            'received': len(symbols)}), 400
        
        results = {}
        data_dict = {}
        
        # One batched request for the whole list instead of a rate-limited call per
        # symbol: the limiter sleeps 5s plus jitter while holding a global lock, so the
        # old loop cost ~7s per symbol and blocked every other market-data request.
        uppers = [str(sym).upper() for sym in symbols if sym]
        fetched = data_fetcher.fetch_multiple_symbols(uppers, period)

        for symbol_upper in uppers:
            stock_data = fetched.get(symbol_upper)
            
            if stock_data is not None and not stock_data.empty:
                data_dict[symbol_upper] = stock_data
                
                latest = stock_data.iloc[-1]
                first = stock_data.iloc[0]
                
                # Calculate volatility safely
                volatility = 0
                if 'Returns' in stock_data.columns:
                    vol_value = stock_data['Returns'].std() * 100
                    volatility = round(float(vol_value), 2) if pd.notna(vol_value) else 0
                
                # Calculate return safely
                return_pct = 0
                if pd.notna(latest['Close']) and pd.notna(first['Close']) and first['Close'] != 0:
                    return_pct = round(float((latest['Close'] - first['Close']) / first['Close'] * 100), 2)
                
                results[symbol_upper] = {
                    'current_price': round(float(latest['Close']), 2) if pd.notna(latest['Close']) else 0,
                    'return_pct': return_pct,
                    'volatility': volatility,
                    'volume': int(latest['Volume']) if pd.notna(latest['Volume']) else 0,
                    'high': round(float(stock_data['High'].max()), 2) if pd.notna(stock_data['High'].max()) else 0,
                    'low': round(float(stock_data['Low'].min()), 2) if pd.notna(stock_data['Low'].min()) else 0
                }
        
        response = {'symbols': results}
        
        # Generate comparison chart if requested
        if include_chart and data_dict:
            try:
                chart_base64 = chart_generator.generate_comparison_chart(
                    data_dict, 
                    normalize=normalize
                )
                response['chart'] = f'data:image/png;base64,{chart_base64}'
            except Exception as e:
                logger.error(f"Error generating comparison chart: {e}")
                response['chart'] = None
        
        return jsonify(response)
        
    except Exception as e:
        logger.error(f"Error in compare_stocks: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/watchlist', methods=['GET', 'POST', 'DELETE'])
def manage_watchlist():
    """Manage watchlist."""
    if not PHASE2_ENABLED:
        # Phase 1: Use localStorage
        if request.method == 'GET':
            return jsonify({'message': 'Use localStorage on client', 'symbols': []})
        elif request.method == 'POST':
            data = request.get_json()
            return jsonify({'message': 'Use localStorage on client', 'success': True})
        elif request.method == 'DELETE':
            return jsonify({'message': 'Use localStorage on client', 'success': True})
    
    # Phase 2: Database-backed watchlist
    if not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        if request.method == 'GET':
            watchlist = Watchlist.query.filter_by(user_id=current_user.id).all()
            
            # If watchlist is empty, auto-populate with portfolio symbols
            if not watchlist and PHASE2_ENABLED:
                portfolio_positions = Portfolio.query.filter_by(user_id=current_user.id).all()
                if portfolio_positions:
                    for pos in portfolio_positions:
                        item = Watchlist(
                            user_id=current_user.id,
                            symbol=pos.symbol,
                            notes='Auto-added from portfolio'
                        )
                        db.session.add(item)
                    
                    # Also add common market indices
                    for symbol in ['SPY', 'QQQ', 'DIA']:
                        if not Watchlist.query.filter_by(user_id=current_user.id, symbol=symbol).first():
                            item = Watchlist(
                                user_id=current_user.id,
                                symbol=symbol,
                                notes='Market index'
                            )
                            db.session.add(item)
                    
                    db.session.commit()
                    watchlist = Watchlist.query.filter_by(user_id=current_user.id).all()
                    logger.info(f"Auto-populated watchlist with {len(watchlist)} symbols for user {current_user.id}")
            
            return jsonify({'symbols': [item.to_dict() for item in watchlist]})
        
        elif request.method == 'POST':
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            notes = data.get('notes', '')
            
            if not symbol:
                return jsonify({'error': 'No symbol provided'}), 400
            
            # Check if already exists
            existing = Watchlist.query.filter_by(
                user_id=current_user.id,
                symbol=symbol
            ).first()
            
            if existing:
                return jsonify({'error': 'Symbol already in watchlist'}), 400
            
            # Add to watchlist
            item = Watchlist(
                user_id=current_user.id,
                symbol=symbol,
                notes=notes
            )
            db.session.add(item)
            db.session.commit()
            
            return jsonify({'message': f'Added {symbol} to watchlist', 'success': True})
        
        elif request.method == 'DELETE':
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            
            if not symbol:
                return jsonify({'error': 'No symbol provided'}), 400
            
            item = Watchlist.query.filter_by(
                user_id=current_user.id,
                symbol=symbol
            ).first()
            
            if item:
                db.session.delete(item)
                db.session.commit()
                return jsonify({'message': f'Removed {symbol} from watchlist', 'success': True})
            
            return jsonify({'error': 'Symbol not found in watchlist'}), 404
    
    except Exception as e:
        logger.error(f"Error managing watchlist: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/alerts', methods=['GET', 'POST', 'DELETE'])
def manage_alerts():
    """Manage price alerts."""
    if not PHASE2_ENABLED:
        # Phase 1: Use localStorage
        if request.method == 'GET':
            return jsonify({'message': 'Use localStorage on client', 'alerts': []})
        elif request.method == 'POST':
            return jsonify({'message': 'Use localStorage on client', 'success': True})
        elif request.method == 'DELETE':
            return jsonify({'message': 'Use localStorage on client', 'success': True})
    
    # Phase 2: Database-backed alerts
    if not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        if request.method == 'GET':
            alerts = Alert.query.filter_by(user_id=current_user.id, enabled=True).all()
            return jsonify({'alerts': [alert.to_dict() for alert in alerts]})
        
        elif request.method == 'POST':
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            alert_type = data.get('type')  # 'above' or 'below'
            target_price = data.get('targetPrice')
            
            if not all([symbol, alert_type, target_price]):
                return jsonify({'error': 'Missing required fields'}), 400
            
            # Create alert
            alert = Alert(
                user_id=current_user.id,
                symbol=symbol,
                alert_type=alert_type,
                target_price=target_price,
                enabled=True
            )
            db.session.add(alert)
            db.session.commit()
            
            return jsonify({
                'message': f'Alert created for {symbol}',
                'success': True,
                'alert': alert.to_dict()
            })
        
        elif request.method == 'DELETE':
            data = request.get_json()
            alert_id = data.get('id')
            
            if not alert_id:
                return jsonify({'error': 'No alert ID provided'}), 400
            
            alert = Alert.query.filter_by(
                id=alert_id,
                user_id=current_user.id
            ).first()
            
            if alert:
                db.session.delete(alert)
                db.session.commit()
                return jsonify({'message': 'Alert deleted', 'success': True})
            
            return jsonify({'error': 'Alert not found'}), 404
    
    except Exception as e:
        logger.error(f"Error managing alerts: {e}")
        return jsonify({'error': str(e)}), 500

# Portfolio Account Management
@app.route('/api/portfolio/accounts', methods=['GET'])
def list_portfolio_accounts():
    """List all portfolio accounts for the user."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        accounts = PortfolioAccount.query.filter_by(user_id=current_user.id).order_by(PortfolioAccount.created_at).all()
        
        # Calculate totals per account
        result = []
        for acc in accounts:
            holdings = Portfolio.query.filter_by(user_id=current_user.id, account_id=acc.id).all()
            total_value = sum(float(h.quantity) * float(h.current_price or h.average_cost) for h in holdings)
            total_cost = sum(float(h.quantity) * float(h.average_cost) for h in holdings)
            cash = float(acc.cash_balance) if acc.cash_balance else 0
            result.append({
                **acc.to_dict(),
                'total_value': round(total_value, 2),
                'total_cost': round(total_cost, 2),
                'gain_loss': round(total_value - total_cost, 2),
                'holdings_count': len(holdings),
                'total_account_value': round(total_value + cash, 2),
                'cash_pct': round((cash / (total_value + cash) * 100) if (total_value + cash) > 0 else 0, 1)
            })
        
        # Also get unassigned holdings count
        unassigned = Portfolio.query.filter_by(user_id=current_user.id, account_id=None).count()
        
        return jsonify({'accounts': result, 'unassigned_count': unassigned})
    except Exception as e:
        logger.error(f"Error listing accounts: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/accounts', methods=['POST'])
def create_portfolio_account():
    """Create a new portfolio account."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        data = request.get_json()
        name = data.get('name', '').strip()
        investment_style = data.get('investment_style', 'moderate')
        description = data.get('description', '').strip()
        
        if not name:
            return jsonify({'error': 'Account name is required'}), 400
        
        valid_styles = ['aggressive', 'moderate', 'conservative', 'balanced']
        if investment_style not in valid_styles:
            return jsonify({'error': f'Invalid style. Must be one of: {", ".join(valid_styles)}'}), 400
        
        existing = PortfolioAccount.query.filter_by(user_id=current_user.id, name=name).first()
        if existing:
            return jsonify({'error': 'Account with this name already exists'}), 400
        
        account = PortfolioAccount(
            user_id=current_user.id,
            name=name,
            investment_style=investment_style,
            description=description,
            cash_balance=float(data.get('cash_balance', 0))
        )
        db.session.add(account)
        db.session.commit()
        
        return jsonify({'account': account.to_dict(), 'message': 'Account created'}), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error creating account: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/accounts/<int:account_id>', methods=['PUT'])
def update_portfolio_account(account_id):
    """Update portfolio account settings."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        account = PortfolioAccount.query.filter_by(id=account_id, user_id=current_user.id).first()
        if not account:
            return jsonify({'error': 'Account not found'}), 404
        
        data = request.get_json()
        if 'name' in data and data['name'].strip():
            account.name = data['name'].strip()
        if 'investment_style' in data:
            valid_styles = ['aggressive', 'moderate', 'conservative', 'balanced']
            if data['investment_style'] in valid_styles:
                account.investment_style = data['investment_style']
        if 'description' in data:
            account.description = data['description'].strip()
        if 'cash_balance' in data:
            account.cash_balance = max(0, float(data['cash_balance']))
        
        db.session.commit()
        return jsonify({'account': account.to_dict(), 'message': 'Account updated'})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error updating account: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/accounts/<int:account_id>', methods=['DELETE'])
def delete_portfolio_account(account_id):
    """Delete a portfolio account (moves holdings to unassigned)."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        account = PortfolioAccount.query.filter_by(id=account_id, user_id=current_user.id).first()
        if not account:
            return jsonify({'error': 'Account not found'}), 404
        
        # Unassign holdings instead of deleting them
        Portfolio.query.filter_by(account_id=account_id).update({'account_id': None})
        Transaction.query.filter_by(account_id=account_id).update({'account_id': None})
        
        db.session.delete(account)
        db.session.commit()
        return jsonify({'message': 'Account deleted, holdings moved to unassigned'})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting account: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/accounts/<int:account_id>/cash', methods=['PUT'])
def update_account_cash(account_id):
    """Update cash balance for an account."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        account = PortfolioAccount.query.filter_by(id=account_id, user_id=current_user.id).first()
        if not account:
            return jsonify({'error': 'Account not found'}), 404
        
        data = request.get_json()
        account.cash_balance = max(0, float(data.get('cash_balance', 0)))
        db.session.commit()
        return jsonify({'message': 'Cash balance updated', 'cash_balance': float(account.cash_balance)})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error updating cash: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/cash-optimization', methods=['GET'])
def get_cash_optimization():
    """Get cash optimization suggestions based on account style and holdings."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        account_id = request.args.get('account_id', type=int)
        if not account_id:
            return jsonify({'error': 'account_id is required'}), 400
        
        account = PortfolioAccount.query.filter_by(id=account_id, user_id=current_user.id).first()
        if not account:
            return jsonify({'error': 'Account not found'}), 404
        
        cash = float(account.cash_balance) if account.cash_balance else 0
        if cash <= 0:
            return jsonify({'suggestions': [], 'message': 'No free cash to optimize'})
        
        holdings = Portfolio.query.filter_by(user_id=current_user.id, account_id=account_id).all()
        invested_value = sum(float(h.quantity) * float(h.current_price or h.average_cost) for h in holdings)
        total_account = invested_value + cash
        cash_pct = (cash / total_account * 100) if total_account > 0 else 100
        
        held_symbols = {h.symbol for h in holdings}
        style = account.investment_style or 'moderate'
        
        # Suggestions based on investment style
        suggestions = []
        
        # Style-specific ETF suggestions
        style_etfs = {
            'aggressive': [
                {'symbol': 'QQQ', 'name': 'Invesco QQQ Trust (Nasdaq 100)', 'reason': 'High-growth tech exposure for aggressive portfolios', 'allocation': 30},
                {'symbol': 'ARKK', 'name': 'ARK Innovation ETF', 'reason': 'Disruptive innovation exposure', 'allocation': 15},
                {'symbol': 'SOXX', 'name': 'iShares Semiconductor ETF', 'reason': 'Semiconductor sector growth play', 'allocation': 15},
                {'symbol': 'VGT', 'name': 'Vanguard Info Tech ETF', 'reason': 'Broad tech sector allocation', 'allocation': 20},
                {'symbol': 'TQQQ', 'name': 'ProShares UltraPro QQQ', 'reason': '3x leveraged Nasdaq for high-risk plays', 'allocation': 10},
            ],
            'moderate': [
                {'symbol': 'VOO', 'name': 'Vanguard S&P 500 ETF', 'reason': 'Core S&P 500 index exposure', 'allocation': 35},
                {'symbol': 'QQQ', 'name': 'Invesco QQQ Trust', 'reason': 'Growth tilt via Nasdaq 100', 'allocation': 20},
                {'symbol': 'SCHD', 'name': 'Schwab US Dividend Equity', 'reason': 'Reliable dividend income', 'allocation': 20},
                {'symbol': 'BND', 'name': 'Vanguard Total Bond Market', 'reason': 'Fixed income ballast', 'allocation': 15},
                {'symbol': 'VNQ', 'name': 'Vanguard Real Estate ETF', 'reason': 'Real estate diversification', 'allocation': 10},
            ],
            'conservative': [
                {'symbol': 'BND', 'name': 'Vanguard Total Bond Market', 'reason': 'Core bond holding for stability', 'allocation': 30},
                {'symbol': 'SCHD', 'name': 'Schwab US Dividend Equity', 'reason': 'High-quality dividend stocks', 'allocation': 25},
                {'symbol': 'VIG', 'name': 'Vanguard Dividend Appreciation', 'reason': 'Dividend growth for income', 'allocation': 20},
                {'symbol': 'SHY', 'name': 'iShares 1-3 Year Treasury', 'reason': 'Short-term treasury safety', 'allocation': 15},
                {'symbol': 'VTIP', 'name': 'Vanguard Short-Term TIPS', 'reason': 'Inflation protection', 'allocation': 10},
            ],
            'balanced': [
                {'symbol': 'VTI', 'name': 'Vanguard Total Stock Market', 'reason': 'Broad US equity exposure', 'allocation': 30},
                {'symbol': 'VXUS', 'name': 'Vanguard Total International', 'reason': 'International diversification', 'allocation': 20},
                {'symbol': 'BND', 'name': 'Vanguard Total Bond Market', 'reason': 'Bond allocation for balance', 'allocation': 20},
                {'symbol': 'SCHD', 'name': 'Schwab US Dividend Equity', 'reason': 'Dividend income stream', 'allocation': 15},
                {'symbol': 'GLD', 'name': 'SPDR Gold Shares', 'reason': 'Gold as inflation hedge', 'allocation': 15},
            ]
        }
        
        etfs = style_etfs.get(style, style_etfs['moderate'])
        
        for etf in etfs:
            already_held = etf['symbol'] in held_symbols
            dollar_amount = round(cash * etf['allocation'] / 100, 2)
            suggestions.append({
                'symbol': etf['symbol'],
                'name': etf['name'],
                'reason': etf['reason'],
                'allocation_pct': etf['allocation'],
                'dollar_amount': dollar_amount,
                'already_held': already_held,
                'action': 'Add to position' if already_held else 'New position'
            })
        
        # Cash analysis
        if cash_pct > 30:
            urgency = 'high'
            message = f'{cash_pct:.0f}% of your account is in cash — significant drag on returns. Consider deploying capital.'
        elif cash_pct > 15:
            urgency = 'medium'
            message = f'{cash_pct:.0f}% cash allocation is above typical targets. Consider partially investing.'
        else:
            urgency = 'low'
            message = f'{cash_pct:.0f}% cash is a reasonable reserve. Optional to optimize further.'
        
        return jsonify({
            'account_name': account.name,
            'style': style,
            'cash_balance': cash,
            'invested_value': round(invested_value, 2),
            'total_account_value': round(total_account, 2),
            'cash_pct': round(cash_pct, 1),
            'urgency': urgency,
            'message': message,
            'suggestions': suggestions
        })
    except Exception as e:
        logger.error(f"Error getting cash optimization: {e}")
        return jsonify({'error': str(e)}), 500

# Income (dividend / special distribution / share-lending / interest) tracking endpoints
INCOME_TYPES = {'dividend', 'special', 'lending', 'interest'}

@app.route('/api/portfolio/dividends', methods=['GET'])
def get_dividends():
    """Get dividend history with optional filters."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        query = Dividend.query.filter_by(user_id=current_user.id)
        account_id = request.args.get('account_id')
        if account_id and account_id.isdigit():
            query = query.filter_by(account_id=int(account_id))
        elif account_id == 'unassigned':
            query = query.filter(Dividend.account_id.is_(None))
        symbol = request.args.get('symbol')
        if symbol:
            query = query.filter_by(symbol=symbol.upper())
        dividends = query.order_by(Dividend.pay_date.desc(), Dividend.recorded_at.desc()).all()
        return jsonify([d.to_dict() for d in dividends])
    except Exception as e:
        logger.error(f"Error getting dividends: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/dividends', methods=['POST'])
def record_dividend():
    """Record a new dividend payment."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        data = request.get_json()
        if not data or not data.get('symbol') or not data.get('total_amount'):
            return jsonify({'error': 'symbol and total_amount are required'}), 400
        symbol = data['symbol'].upper().strip()
        total_amount = float(data['total_amount'])
        shares = float(data.get('shares', 0))
        amount_per_share = float(data.get('amount_per_share', 0))
        if shares > 0 and amount_per_share == 0 and total_amount > 0:
            amount_per_share = total_amount / shares
        elif amount_per_share > 0 and shares > 0 and total_amount == 0:
            total_amount = amount_per_share * shares
        income_type = (data.get('income_type') or 'dividend').lower().strip()
        if income_type not in INCOME_TYPES:
            income_type = 'dividend'
        # Only regular dividends can be qualified; special/lending/interest are ordinary.
        if 'qualified' in data:
            qualified = bool(data.get('qualified')) and income_type == 'dividend'
        else:
            qualified = (income_type == 'dividend')
        dividend = Dividend(
            user_id=current_user.id,
            account_id=int(data['account_id']) if data.get('account_id') else None,
            symbol=symbol,
            amount_per_share=amount_per_share,
            shares=shares,
            total_amount=total_amount,
            ex_date=datetime.strptime(data['ex_date'], '%Y-%m-%d').date() if data.get('ex_date') else None,
            pay_date=datetime.strptime(data['pay_date'], '%Y-%m-%d').date() if data.get('pay_date') else None,
            reinvested=data.get('reinvested', False),
            income_type=income_type,
            qualified=qualified,
            notes=data.get('notes', '')
        )
        db.session.add(dividend)
        db.session.commit()
        return jsonify(dividend.to_dict()), 201
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error recording dividend: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/dividends/<int:dividend_id>', methods=['DELETE'])
def delete_dividend(dividend_id):
    """Delete a dividend record."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        dividend = Dividend.query.filter_by(id=dividend_id, user_id=current_user.id).first()
        if not dividend:
            return jsonify({'error': 'Dividend not found'}), 404
        db.session.delete(dividend)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting dividend: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/dividends/<int:dividend_id>', methods=['PUT'])
def update_dividend(dividend_id):
    """Update an income record — reclassify its type (dividend/special/lending/interest) or edit notes."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        dividend = Dividend.query.filter_by(id=dividend_id, user_id=current_user.id).first()
        if not dividend:
            return jsonify({'error': 'Dividend not found'}), 404
        data = request.get_json() or {}
        if 'income_type' in data:
            it = (data.get('income_type') or 'dividend').lower().strip()
            if it not in INCOME_TYPES:
                return jsonify({'error': 'invalid income_type'}), 400
            dividend.income_type = it
            if it != 'dividend':  # non-dividend income is inherently ordinary
                dividend.qualified = False
        if 'qualified' in data:
            dividend.qualified = bool(data.get('qualified')) and (dividend.income_type == 'dividend')
        if 'notes' in data:
            dividend.notes = (data.get('notes') or '').strip()
        db.session.commit()
        return jsonify(dividend.to_dict())
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error updating dividend: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/dividends/summary', methods=['GET'])
def get_dividend_summary():
    """Get aggregate dividend summary."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        from sqlalchemy import func as sqlfunc
        account_id = request.args.get('account_id')
        base_query = Dividend.query.filter_by(user_id=current_user.id)
        if account_id and account_id.isdigit():
            base_query = base_query.filter_by(account_id=int(account_id))
        elif account_id == 'unassigned':
            base_query = base_query.filter(Dividend.account_id.is_(None))

        # Total dividend income
        total_income = db.session.query(sqlfunc.sum(Dividend.total_amount)).filter(
            Dividend.user_id == current_user.id
        )
        if account_id and account_id.isdigit():
            total_income = total_income.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            total_income = total_income.filter(Dividend.account_id.is_(None))
        total_income = total_income.scalar() or 0

        # Per-symbol breakdown
        symbol_query = db.session.query(
            Dividend.symbol,
            sqlfunc.sum(Dividend.total_amount),
            sqlfunc.count(Dividend.id)
        ).filter(Dividend.user_id == current_user.id)
        if account_id and account_id.isdigit():
            symbol_query = symbol_query.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            symbol_query = symbol_query.filter(Dividend.account_id.is_(None))
        symbol_rows = symbol_query.group_by(Dividend.symbol).all()

        by_symbol = [{'symbol': row[0], 'total': round(float(row[1]), 2), 'count': row[2]} for row in symbol_rows]

        # Per-type breakdown (dividend / special / lending / interest); null -> dividend
        type_query = db.session.query(
            Dividend.income_type,
            sqlfunc.sum(Dividend.total_amount),
            sqlfunc.count(Dividend.id)
        ).filter(Dividend.user_id == current_user.id)
        if account_id and account_id.isdigit():
            type_query = type_query.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            type_query = type_query.filter(Dividend.account_id.is_(None))
        _agg = {}
        for row in type_query.group_by(Dividend.income_type).all():
            t = row[0] or 'dividend'
            bucket = _agg.setdefault(t, {'total': 0.0, 'count': 0})
            bucket['total'] += float(row[1] or 0)
            bucket['count'] += int(row[2] or 0)
        by_type = [{'type': t, 'total': round(v['total'], 2), 'count': v['count']} for t, v in _agg.items()]

        # YTD income
        year_start = datetime(datetime.now().year, 1, 1).date()
        ytd_query = db.session.query(sqlfunc.sum(Dividend.total_amount)).filter(
            Dividend.user_id == current_user.id,
            Dividend.pay_date >= year_start
        )
        if account_id and account_id.isdigit():
            ytd_query = ytd_query.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            ytd_query = ytd_query.filter(Dividend.account_id.is_(None))
        ytd_income = ytd_query.scalar() or 0

        # Monthly average (last 12 months)
        year_ago = (datetime.now() - timedelta(days=365)).date()
        recent_query = db.session.query(sqlfunc.sum(Dividend.total_amount)).filter(
            Dividend.user_id == current_user.id,
            Dividend.pay_date >= year_ago
        )
        if account_id and account_id.isdigit():
            recent_query = recent_query.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            recent_query = recent_query.filter(Dividend.account_id.is_(None))
        recent_total = recent_query.scalar() or 0
        monthly_avg = round(float(recent_total) / 12, 2)

        # Qualified (long-term rate) vs ordinary income split. Only regular
        # dividends flagged qualified count as qualified; everything else is ordinary.
        qual_query = db.session.query(sqlfunc.sum(Dividend.total_amount)).filter(
            Dividend.user_id == current_user.id,
            Dividend.income_type == 'dividend',
            Dividend.qualified.is_(True)
        )
        if account_id and account_id.isdigit():
            qual_query = qual_query.filter(Dividend.account_id == int(account_id))
        elif account_id == 'unassigned':
            qual_query = qual_query.filter(Dividend.account_id.is_(None))
        qualified_income = round(float(qual_query.scalar() or 0), 2)
        ordinary_income = round(float(total_income) - qualified_income, 2)

        return jsonify({
            'total_income': round(float(total_income), 2),
            'ytd_income': round(float(ytd_income), 2),
            'monthly_avg': monthly_avg,
            'qualified_income': qualified_income,
            'ordinary_income': ordinary_income,
            'by_symbol': sorted(by_symbol, key=lambda x: x['total'], reverse=True),
            'by_type': sorted(by_type, key=lambda x: x['total'], reverse=True),
            'payment_count': base_query.count()
        })
    except Exception as e:
        logger.error(f"Error getting dividend summary: {e}")
        return jsonify({'error': str(e)}), 500

# Phase 2: Portfolio endpoints
# NONQUOTABLE_SYMBOLS (data_fetcher): placeholder lines such as the 401k aggregate. Never
# sent to the price provider -- yfinance retries ~20s trying to resolve them, which pushed
# cold-cache portfolio loads past the request timeout. Their stored current_price is kept.


@app.route('/api/portfolio/list', methods=['GET'])
def list_portfolio_holdings():
    """Get list of portfolio holdings (Phase 2)."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        # Filter by account if specified
        account_id = request.args.get('account_id')
        query = Portfolio.query.filter_by(user_id=current_user.id)
        if account_id:
            if account_id == 'unassigned':
                query = query.filter_by(account_id=None)
            else:
                query = query.filter_by(account_id=int(account_id))
        
        holdings = query.all()
        
        # Update current prices — best-effort + cached. A single symbol's
        # data-provider error (rate limit, delisted/new IPO ticker) or a transient
        # DB write must NEVER fail the whole request, or the watchlist renders empty.
        # Prices are cached for PRICE_TTL to avoid a live Yahoo fetch per holding on
        # every call (which is what was rate-limiting into 500s).
        #
        # Two things kept a cold-cache load slow enough to hit the worker/gateway
        # timeout (→ 500): non-quotable placeholder tickers (the 401k TOTAL line
        # 'TA401K' isn't a real symbol and made yfinance retry ~22s), and pricing
        # every stale symbol SERIALLY. So: skip placeholders, and fetch the rest in
        # parallel under a hard time budget — whatever doesn't finish keeps its
        # cached price and refreshes next call.
        import concurrent.futures
        now = datetime.utcnow()
        PRICE_TTL = timedelta(minutes=10)
        prices_updated = False
        stale = [
            h for h in holdings
            if h.symbol not in NONQUOTABLE_SYMBOLS
            and not (h.current_price and h.last_updated and (now - h.last_updated) < PRICE_TTL)
        ]

        def _fetch_price(sym):
            try:
                sd = data_fetcher.fetch_stock_data(sym, '1d')
                if sd is not None and not sd.empty:
                    return sym, float(sd.iloc[-1]['Close'])
            except Exception as pe:
                logger.warning(f"Price update failed for {sym}: {pe}")
            return sym, None

        fresh_prices = {}
        stale_syms = {h.symbol for h in stale}
        if stale:
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=8)
            try:
                futs = [ex.submit(_fetch_price, h.symbol) for h in stale]
                for fut in concurrent.futures.as_completed(futs, timeout=12):
                    sym, px = fut.result()
                    if px is not None:
                        fresh_prices[sym] = px
            except concurrent.futures.TimeoutError:
                logger.warning("portfolio/list price refresh hit 12s budget; using cached for the rest")
            except Exception as pe:
                logger.warning(f"portfolio/list parallel price refresh error: {pe}")
            finally:
                ex.shutdown(wait=False)  # don't block the response on stragglers

        for holding in holdings:
            if holding.symbol in fresh_prices:
                holding.current_price = float(fresh_prices[holding.symbol])
                holding.last_updated = now
                prices_updated = True
            elif holding.symbol in stale_syms and holding.current_price:
                # Fetch failed or ran past the budget, but we have a cached price —
                # mark it attempted (bump last_updated) so it isn't re-fetched on every
                # call (which kept warm loads slow); it retries after PRICE_TTL.
                holding.last_updated = now
                prices_updated = True
        if prices_updated:
            try:
                db.session.commit()
            except Exception as ce:
                db.session.rollback()
                logger.warning(f"Portfolio price commit failed (holdings still returned): {ce}")

        return jsonify({
            'holdings': [h.to_dict() for h in holdings],
            'total_value': sum(float(h.quantity) * float(h.current_price) for h in holdings if h.current_price),
            'total_cost': sum(float(h.quantity) * float(h.average_cost) for h in holdings)
        })
        
    except Exception as e:
        logger.error(f"Error listing portfolio: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/portfolio', methods=['POST', 'DELETE'])
def manage_portfolio():
    """Add or remove portfolio holdings (Phase 2)."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        if request.method == 'POST':
            # Add new position
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            asset_type = data.get('asset_type', 'stock')
            quantity = float(data.get('quantity', 0))
            price = float(data.get('price', 0))
            purchase_date = data.get('purchase_date')  # Get purchase date if provided
            account_id = data.get('account_id')  # Optional portfolio account
            
            if not all([symbol, quantity > 0, price > 0]):
                return jsonify({'error': 'Missing or invalid fields'}), 400
            
            # Normalize crypto symbols (e.g., AVAX → AVAX-USD for yfinance)
            original_symbol = symbol
            symbol = normalize_crypto_symbol(symbol, asset_type)
            if symbol != original_symbol:
                logger.info(f"Normalized crypto symbol: {original_symbol} → {symbol}")
            
            # Parse purchase date if provided (datetime is imported at module scope;
            # a local import here shadowed it and broke the no-date path).
            parsed_date = None
            if purchase_date:
                try:
                    parsed_date = datetime.fromisoformat(purchase_date.replace('Z', '+00:00'))
                except Exception:
                    parsed_date = datetime.utcnow()
            else:
                parsed_date = datetime.utcnow()
            
            # Validate account_id if provided
            if account_id:
                account_id = int(account_id)
                account = PortfolioAccount.query.filter_by(id=account_id, user_id=current_user.id).first()
                if not account:
                    return jsonify({'error': 'Invalid account'}), 400
            
            # Check if position exists (scoped to account)
            existing = Portfolio.query.filter_by(
                user_id=current_user.id,
                symbol=symbol,
                asset_type=asset_type,
                account_id=account_id
            ).first()
            
            if existing:
                # Update average cost - cast DB Decimal values to float to avoid type mismatch
                logger.info(f"Updating existing {symbol}: qty type={type(existing.quantity).__name__}, avg_cost type={type(existing.average_cost).__name__}")
                existing_quantity = float(existing.quantity)
                existing_avg_cost = float(existing.average_cost)
                total_cost = (existing_quantity * existing_avg_cost) + (quantity * price)
                total_quantity = existing_quantity + quantity
                logger.info(f"Computed: total_cost={total_cost}, total_quantity={total_quantity}")
                existing.average_cost = total_cost / total_quantity
                existing.quantity = total_quantity
                # Keep original purchase date for existing positions
            else:
                # Create new position
                position = Portfolio(
                    user_id=current_user.id,
                    account_id=account_id,
                    symbol=symbol,
                    asset_type=asset_type,
                    quantity=quantity,
                    average_cost=price,
                    purchase_date=parsed_date
                )
                db.session.add(position)
            
            # Record transaction with the purchase date
            transaction = Transaction(
                user_id=current_user.id,
                account_id=account_id,
                symbol=symbol,
                asset_type=asset_type,
                transaction_type='buy',
                quantity=quantity,
                price=price,
                transaction_date=parsed_date
            )
            db.session.add(transaction)
            db.session.commit()
            
            resp = {'message': f'Added {quantity} shares of {symbol}', 'success': True}
            if symbol != original_symbol:
                resp['corrected_symbol'] = symbol
                resp['message'] = f'Added {quantity} shares of {symbol} (normalized from {original_symbol})'
            return jsonify(resp), 201
        
        elif request.method == 'DELETE':
            # Remove position
            data = request.get_json()
            position_id = data.get('id')
            
            if not position_id:
                return jsonify({'error': 'No position ID provided'}), 400
            
            position = Portfolio.query.filter_by(
                id=position_id,
                user_id=current_user.id
            ).first()
            
            if position:
                db.session.delete(position)
                db.session.commit()
                return jsonify({'message': 'Position removed', 'success': True})
            
            return jsonify({'error': 'Position not found'}), 404
    
    except Exception as e:
        logger.error(f"Error managing portfolio: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e), 'traceback': traceback.format_exc()}), 500


@app.route('/api/transactions', methods=['GET'])
def get_transactions():
    """Get transaction history."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        symbol = request.args.get('symbol')
        
        query = Transaction.query.filter_by(user_id=current_user.id)
        if symbol:
            query = query.filter_by(symbol=symbol.upper())
        
        transactions = query.order_by(Transaction.transaction_date.desc()).limit(100).all()
        
        return jsonify({
            'transactions': [t.to_dict() for t in transactions]
        })
    
    except Exception as e:
        logger.error(f"Error fetching transactions: {e}")
        return jsonify({'error': str(e)}), 500


def _parse_txn_date(s):
    """Parse a transaction date from ISO / YYYY-MM-DD / US formats; None if unparseable."""
    if not s:
        return None
    s = str(s).strip()
    try:
        return datetime.fromisoformat(s.replace('Z', ''))
    except Exception:
        pass
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


@app.route('/api/portfolio/transactions/import', methods=['POST'])
@require_api_auth
def import_transactions():
    """Bulk-import historical transactions (buys + sells) for cost-basis / tax.

    Body: {"transactions": [{symbol, transaction_type, quantity, price,
    transaction_date, account_id?, asset_type?, commission?, notes?}, ...],
    "account_id": <default account for rows without one>}

    Inserts raw Transaction rows only — does NOT touch holdings or cash (these
    are historical records, not live position changes). Dedupes on
    (symbol, type, date, qty, price, account) so re-imports are idempotent.
    """
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json() or {}
        rows = data.get('transactions') or []
        default_account = data.get('account_id')
        if not isinstance(rows, list) or not rows:
            return jsonify({'error': 'transactions[] required'}), 400

        def _key(sym, ttype, d, qty, price, acct):
            return (sym, ttype, d, round(float(qty or 0), 6), round(float(price or 0), 4), acct)

        existing = set()
        for t in Transaction.query.filter_by(user_id=user_id).all():
            d = t.transaction_date.date().isoformat() if t.transaction_date else None
            existing.add(_key(t.symbol.upper(), t.transaction_type, d, t.quantity, t.price, t.account_id))

        imported = skipped = 0
        errors = []
        for r in rows:
            try:
                sym = (r.get('symbol') or '').upper().strip()
                ttype = (r.get('transaction_type') or '').lower().strip()
                if ttype in ('b', 'buy', 'bought'):
                    ttype = 'buy'
                elif ttype in ('s', 'sell', 'sold'):
                    ttype = 'sell'
                if not sym or ttype not in ('buy', 'sell'):
                    skipped += 1
                    continue
                qty = float(r.get('quantity') or 0)
                price = float(r.get('price') or 0)
                if qty <= 0:
                    skipped += 1
                    continue
                acct = r.get('account_id', default_account)
                acct = int(acct) if acct not in (None, '', 'null') else None
                dt = _parse_txn_date(r.get('transaction_date'))
                dkey = dt.date().isoformat() if dt else None
                k = _key(sym, ttype, dkey, qty, price, acct)
                if k in existing:
                    skipped += 1
                    continue
                db.session.add(Transaction(
                    user_id=user_id, account_id=acct, symbol=sym,
                    asset_type=(r.get('asset_type') or 'stock'),
                    transaction_type=ttype, quantity=qty, price=price,
                    commission=float(r.get('commission') or 0),
                    transaction_date=(dt or datetime.utcnow()),
                    notes=r.get('notes')))
                existing.add(k)
                imported += 1
            except Exception as ex:
                errors.append(str(ex))
                skipped += 1
        db.session.commit()
        return jsonify({'imported': imported, 'skipped': skipped, 'errors': errors[:5]}), 200
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error importing transactions: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/transactions/<int:txn_id>', methods=['DELETE'])
@require_api_auth
def delete_transaction(txn_id):
    """Delete a single transaction (for cleaning up stray/duplicate records)."""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        t = Transaction.query.filter_by(id=txn_id, user_id=user_id).first()
        if not t:
            return jsonify({'error': 'Transaction not found'}), 404
        db.session.delete(t)
        db.session.commit()
        return jsonify({'success': True}), 200
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting transaction: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/options', methods=['GET', 'POST'])
def manage_options():
    """Manage options positions."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        if request.method == 'GET':
            positions = OptionsPosition.query.filter_by(
                user_id=current_user.id,
                status='open'
            ).all()
            
            return jsonify({
                'positions': [p.to_dict() for p in positions]
            })
        
        elif request.method == 'POST':
            data = request.get_json()
            
            position = OptionsPosition(
                user_id=current_user.id,
                underlying_symbol=data.get('symbol', '').upper(),
                option_type=data.get('option_type'),
                strike_price=float(data.get('strike_price')),
                expiration_date=data.get('expiration_date'),
                quantity=int(data.get('quantity')),
                premium_paid=float(data.get('premium_paid'))
            )
            
            db.session.add(position)
            db.session.commit()
            
            return jsonify({
                'message': 'Options position added',
                'success': True,
                'position': position.to_dict()
            })
    
    except Exception as e:
        logger.error(f"Error managing options: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/options/<int:position_id>', methods=['DELETE'])
def delete_option_position(position_id):
    """Delete an options position."""
    if not PHASE2_ENABLED or not current_user.is_authenticated:
        return jsonify({'error': 'Authentication required'}), 401
    
    try:
        position = OptionsPosition.query.filter_by(
            id=position_id,
            user_id=current_user.id
        ).first()
        
        if not position:
            return jsonify({'error': 'Position not found'}), 404
        
        db.session.delete(position)
        db.session.commit()
        
        logger.info(f"Deleted options position {position.underlying_symbol} (ID: {position_id}) for user {current_user.id}")
        return jsonify({'message': 'Position deleted successfully'}), 200
    
    except Exception as e:
        logger.error(f"Error deleting options position: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/ml-patterns', methods=['GET', 'POST'])
def manage_ml_patterns():
    """Get or generate ML detected patterns."""
    if not PHASE2_ENABLED:
        return jsonify({'message': 'ML features not available', 'patterns': []})
    
    try:
        if request.method == 'GET':
            # Get existing patterns from database
            symbol = request.args.get('symbol')
            
            query = MLPattern.query
            if symbol:
                query = query.filter_by(symbol=symbol.upper())
            
            patterns = query.order_by(MLPattern.detected_at.desc()).limit(50).all()
            
            return jsonify({
                'patterns': [p.to_dict() for p in patterns]
            })
        
        elif request.method == 'POST':
            # Generate new patterns for a symbol
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            period = data.get('period', '6mo')
            
            if not symbol:
                return jsonify({'error': 'No symbol provided'}), 400
            
            # Fetch stock data
            stock_data = data_fetcher.fetch_stock_data(symbol, period)
            
            if stock_data is None or stock_data.empty:
                return jsonify({'error': f'No data for {symbol}'}), 404
            
            # Detect patterns
            patterns = ml_detector.detect_patterns(stock_data, symbol)
            
            # Save to database
            saved_patterns = []
            for pattern_data in patterns:
                pattern = MLPattern(
                    symbol=pattern_data['symbol'],
                    pattern_type=pattern_data['pattern_type'],
                    confidence=pattern_data['confidence'],
                    prediction=pattern_data['prediction'],
                    time_horizon=pattern_data['time_horizon'],
                    pattern_data=pattern_data['pattern_data'],
                    price_at_detection=pattern_data['price_at_detection']
                )
                db.session.add(pattern)
                saved_patterns.append(pattern_data)
            
            db.session.commit()
            
            return jsonify({
                'message': f'Detected {len(patterns)} patterns for {symbol}',
                'patterns': saved_patterns
            })
    
    except Exception as e:
        logger.error(f"Error managing ML patterns: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/ml-predictions', methods=['GET', 'POST'])
def manage_ml_predictions():
    """Get or generate ML predictions."""
    if not PHASE2_ENABLED:
        return jsonify({'message': 'ML features not available', 'predictions': []})
    
    try:
        if request.method == 'GET':
            # Get existing predictions
            symbol = request.args.get('symbol')
            
            query = MLPrediction.query
            if symbol:
                query = query.filter_by(symbol=symbol.upper())
            
            predictions = query.order_by(MLPrediction.created_at.desc()).limit(50).all()
            
            return jsonify({
                'predictions': [p.to_dict() for p in predictions]
            })
        
        elif request.method == 'POST':
            # Generate new prediction
            data = request.get_json()
            symbol = data.get('symbol', '').upper()
            period = data.get('period', '6mo')
            horizon_days = data.get('horizon_days', 5)
            
            if not symbol:
                return jsonify({'error': 'No symbol provided'}), 400
            
            # Fetch stock data
            stock_data = data_fetcher.fetch_stock_data(symbol, period)
            
            if stock_data is None or stock_data.empty:
                return jsonify({'error': f'No data for {symbol}'}), 404
            
            # Make prediction
            prediction_data = ml_detector.make_prediction(stock_data, symbol, horizon_days)
            
            if not prediction_data:
                return jsonify({'error': 'Could not generate prediction'}), 500
            
            # Save to database
            prediction = MLPrediction(
                symbol=prediction_data['symbol'],
                prediction_type=prediction_data['prediction_type'],
                predicted_direction=prediction_data['predicted_direction'],
                predicted_price=prediction_data['predicted_price'],
                confidence=prediction_data['confidence'],
                time_horizon=prediction_data['time_horizon'],
                target_date=prediction_data['target_date'],
                model_version=prediction_data['model_version']
            )
            
            db.session.add(prediction)
            db.session.commit()
            
            return jsonify({
                'message': f'Generated prediction for {symbol}',
                'prediction': prediction_data
            })
    
    except Exception as e:
        logger.error(f"Error managing ML predictions: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/monitoring/status', methods=['GET'])
def monitoring_status():
    """Get monitoring service status."""
    if not PHASE2_ENABLED:
        return jsonify({'message': 'Monitoring not available', 'running': False})
    
    try:
        service = get_monitoring_service()
        if service:
            stats = service.get_monitoring_stats()
            return jsonify(stats)
        else:
            return jsonify({'message': 'Monitoring service not initialized', 'running': False})
    
    except Exception as e:
        logger.error(f"Error getting monitoring status: {e}")
        return jsonify({'error': str(e)}), 500


# Selectable intervals for alerts and watchlist refresh. Faster options are
# gated per role via each config's 'floors', so future member tiers can unlock
# them by editing one dict — no loop/UI changes needed.
INTERVAL_CONFIG = {
    'alerts': {
        'column': 'alert_check_interval',
        'default': 900,
        'options': [
            {'seconds': 60,    'label': '1 minute'},
            {'seconds': 300,   'label': '5 minutes'},
            {'seconds': 900,   'label': '15 minutes'},
            {'seconds': 1800,  'label': '30 minutes'},
            {'seconds': 3600,  'label': '1 hour'},
            {'seconds': 21600, 'label': '6 hours'},
        ],
        'floors': {'admin': 60, 'moderator': 60, 'premium': 300, 'user': 900},
        'floor_default': 900,
    },
    'watchlist': {
        'column': 'watchlist_refresh_interval',
        'default': 60,
        'options': [
            {'seconds': 15,  'label': '15 seconds'},
            {'seconds': 30,  'label': '30 seconds'},
            {'seconds': 60,  'label': '1 minute'},
            {'seconds': 120, 'label': '2 minutes'},
            {'seconds': 300, 'label': '5 minutes'},
        ],
        'floors': {'admin': 15, 'moderator': 15, 'premium': 30, 'user': 60},
        'floor_default': 60,
    },
}


def _interval_floor(cfg, role):
    return cfg['floors'].get((role or 'user'), cfg['floor_default'])


def _get_interval_payload(kind):
    """Shared GET handler: current value, tier floor, and locked-flagged options."""
    cfg = INTERVAL_CONFIG[kind]
    user_id = _get_current_user_id()
    if not user_id:
        return jsonify({'error': 'Authentication required'}), 401
    user = User.query.get(user_id)
    role = user.role if user else 'user'
    floor = _interval_floor(cfg, role)
    current = getattr(user, cfg['column'], None) or cfg['default']
    options = [{**opt, 'locked': opt['seconds'] < floor} for opt in cfg['options']]
    return jsonify({
        'interval': current,
        'min_interval': floor,
        'default': cfg['default'],
        'role': role,
        'options': options
    })


def _set_interval(kind):
    """Shared PUT handler: validate against options + tier floor, then persist."""
    cfg = INTERVAL_CONFIG[kind]
    user_id = _get_current_user_id()
    if not user_id:
        return jsonify({'error': 'Authentication required'}), 401
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'User not found'}), 404

    data = request.get_json() or {}
    try:
        interval = int(data.get('interval'))
    except (TypeError, ValueError):
        return jsonify({'error': 'interval (seconds) is required'}), 400

    allowed = {o['seconds'] for o in cfg['options']}
    if interval not in allowed:
        return jsonify({'error': 'Invalid interval', 'options': sorted(allowed)}), 400

    floor = _interval_floor(cfg, user.role)
    if interval < floor:
        return jsonify({
            'error': f'Your tier ({user.role or "user"}) allows a minimum of {floor}s. Upgrade for faster updates.',
            'min_interval': floor
        }), 403

    setattr(user, cfg['column'], interval)
    db.session.commit()
    return jsonify({'message': 'Interval updated', 'interval': interval})


@app.route('/api/monitoring/interval', methods=['GET'])
@require_api_auth
def get_alert_interval():
    """Alert-check interval + tier floor + option list."""
    try:
        return _get_interval_payload('alerts')
    except Exception as e:
        logger.error(f"Error getting alert interval: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/monitoring/interval', methods=['PUT'])
@require_api_auth
def set_alert_interval():
    """Set the alert-check interval (validated against options + tier floor)."""
    try:
        return _set_interval('alerts')
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error setting alert interval: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/monitoring/watchlist-interval', methods=['GET'])
@require_api_auth
def get_watchlist_interval():
    """Watchlist refresh interval + tier floor + option list."""
    try:
        return _get_interval_payload('watchlist')
    except Exception as e:
        logger.error(f"Error getting watchlist interval: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/monitoring/watchlist-interval', methods=['PUT'])
@require_api_auth
def set_watchlist_interval():
    """Set the watchlist refresh interval (validated against options + tier floor)."""
    try:
        return _set_interval('watchlist')
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error setting watchlist interval: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/monitoring/check/<symbol>', methods=['GET'])
def check_symbol_price(symbol):
    """Manually check a symbol's current price."""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Monitoring not available'}), 503
    
    try:
        service = get_monitoring_service()
        if service:
            result = service.check_symbol(symbol.upper())
            return jsonify(result)
        else:
            return jsonify({'error': 'Monitoring service not initialized'}), 503
    
    except Exception as e:
        logger.error(f"Error checking symbol {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/ml-patterns', methods=['GET'])
def get_ml_patterns():
    """Get ML detected patterns."""
    if not PHASE2_ENABLED:
        return jsonify({'message': 'ML features not available', 'patterns': []})
    
    try:
        symbol = request.args.get('symbol')
        
        query = MLPattern.query
        if symbol:
            query = query.filter_by(symbol=symbol.upper())
        
        patterns = query.order_by(MLPattern.detected_at.desc()).limit(50).all()
        
        return jsonify({
            'patterns': [p.to_dict() for p in patterns]
        })
    
    except Exception as e:
        logger.error(f"Error fetching ML patterns: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/ml-predictions', methods=['GET'])
def get_ml_predictions():
    """Get ML predictions."""
    if not PHASE2_ENABLED:
        return jsonify({'message': 'ML features not available', 'predictions': []})
    
    try:
        symbol = request.args.get('symbol')
        
        query = MLPrediction.query
        if symbol:
            query = query.filter_by(symbol=symbol.upper())
        
        predictions = query.order_by(MLPrediction.created_at.desc()).limit(50).all()
        
        return jsonify({
            'predictions': [p.to_dict() for p in predictions]
        })
    
    except Exception as e:
        logger.error(f"Error fetching ML predictions: {e}")
        return jsonify({'error': str(e)}), 500


# ==========================================
# PHASE 3: ADVANCED TRADING INTELLIGENCE API
# ==========================================

@app.route('/api/options/<symbol>', methods=['GET'])
def get_options_analysis(symbol):
    """Get comprehensive options analysis for a symbol."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        analysis = options_analyzer.analyze_options_comprehensive(symbol)
        
        return jsonify(analysis)
    
    except Exception as e:
        logger.error(f"Error in options analysis for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/options/<symbol>/chain', methods=['GET'])
def get_options_chain(symbol):
    """Get options chain data."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        expiration = request.args.get('expiration')
        chain = options_analyzer.get_options_chain(symbol, expiration)
        
        return jsonify(chain)
    
    except Exception as e:
        logger.error(f"Error fetching options chain for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/options/<symbol>/max-pain', methods=['GET'])
def get_max_pain(symbol):
    """Calculate max pain for options."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        expiration = request.args.get('expiration')
        max_pain = options_analyzer.calculate_max_pain(symbol, expiration)
        
        return jsonify(max_pain)
    
    except Exception as e:
        logger.error(f"Error calculating max pain for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/timing/<symbol>/entry', methods=['GET'])
def get_entry_timing(symbol):
    """Get optimal entry point analysis."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        period = request.args.get('period', '6mo')
        
        stock_data = data_fetcher.fetch_stock_data(symbol, period, '1d')
        if stock_data is None or stock_data.empty:
            return jsonify({'error': 'No data available'}), 404
        
        stock_data = pattern_recognizer.calculate_indicators(stock_data)
        entry_analysis = trading_time_analyzer.analyze_entry_points(stock_data, symbol)
        
        return jsonify(entry_analysis)
    
    except Exception as e:
        logger.error(f"Error analyzing entry timing for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/timing/<symbol>/exit', methods=['GET'])
def get_exit_timing(symbol):
    """Get optimal exit point analysis."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        period = request.args.get('period', '6mo')
        entry_price = request.args.get('entry_price', type=float)
        
        stock_data = data_fetcher.fetch_stock_data(symbol, period, '1d')
        if stock_data is None or stock_data.empty:
            return jsonify({'error': 'No data available'}), 404
        
        stock_data = pattern_recognizer.calculate_indicators(stock_data)
        exit_analysis = trading_time_analyzer.analyze_exit_points(stock_data, symbol, entry_price)
        
        return jsonify(exit_analysis)
    
    except Exception as e:
        logger.error(f"Error analyzing exit timing for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/timing/<symbol>/volume', methods=['GET'])
def get_volume_analysis(symbol):
    """Get volume profile analysis."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        period = request.args.get('period', '6mo')
        
        stock_data = data_fetcher.fetch_stock_data(symbol, period, '1d')
        if stock_data is None or stock_data.empty:
            return jsonify({'error': 'No data available'}), 404
        
        volume_analysis = trading_time_analyzer.analyze_volume_profile(stock_data, symbol)
        
        return jsonify(volume_analysis)
    
    except Exception as e:
        logger.error(f"Error analyzing volume for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/sentiment/<symbol>', methods=['GET'])
def get_sentiment_analysis(symbol):
    """Get comprehensive sentiment analysis."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        period = request.args.get('period', '6mo')
        
        stock_data = data_fetcher.fetch_stock_data(symbol, period, '1d')
        if stock_data is None or stock_data.empty:
            return jsonify({'error': 'No data available'}), 404
        
        stock_data = pattern_recognizer.calculate_indicators(stock_data)
        sentiment = sentiment_analyzer.analyze_sentiment(stock_data, symbol)
        
        return jsonify(sentiment)
    
    except Exception as e:
        logger.error(f"Error analyzing sentiment for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/risk/<symbol>', methods=['GET'])
def get_risk_analysis(symbol):
    """Get comprehensive risk analysis."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        symbol = symbol.upper()
        period = request.args.get('period', '6mo')
        position_size = request.args.get('position_size', type=int)
        portfolio_value = request.args.get('portfolio_value', type=float)
        
        stock_data = data_fetcher.fetch_stock_data(symbol, period, '1d')
        if stock_data is None or stock_data.empty:
            return jsonify({'error': 'No data available'}), 404
        
        risk = risk_analyzer.comprehensive_risk_analysis(
            stock_data, symbol, position_size, portfolio_value
        )
        
        return jsonify(risk)
    
    except Exception as e:
        logger.error(f"Error analyzing risk for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/risk/position-sizing', methods=['POST'])
def calculate_position_sizing():
    """Calculate optimal position size."""
    if not PHASE3_ENABLED:
        return jsonify({'message': 'Phase 3 features not available'}), 501
    
    try:
        data = request.get_json()
        
        account_value = data.get('account_value')
        risk_per_trade_pct = data.get('risk_per_trade_pct', 2)
        entry_price = data.get('entry_price')
        stop_loss_price = data.get('stop_loss_price')
        
        if not all([account_value, entry_price, stop_loss_price]):
            return jsonify({'error': 'Missing required parameters'}), 400
        
        position_sizing = risk_analyzer.calculate_position_sizing(
            account_value, risk_per_trade_pct, entry_price, stop_loss_price
        )
        
        return jsonify(position_sizing)
    
    except Exception as e:
        logger.error(f"Error calculating position sizing: {e}")
        return jsonify({'error': str(e)}), 500

# ============================================================================
# Phase 4: Portfolio Management & Market Intelligence API Endpoints
# ============================================================================

@app.route('/api/market/vix', methods=['GET'])
def get_vix():
    """Get current VIX data with interpretation"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        vix_data = volatility_monitor.get_vix_data()
        
        if not vix_data:
            return jsonify({'error': 'VIX data not available'}), 503
        
        return jsonify(vix_data)
    
    except Exception as e:
        logger.error(f"Error fetching VIX data: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/volatility-indices', methods=['GET'])
def get_volatility_indices():
    """Get all major volatility indices (VIX, VXN, RVX)"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        indices = volatility_monitor.get_all_volatility_indices()
        return jsonify(indices)
    
    except Exception as e:
        logger.error(f"Error fetching volatility indices: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/snapshot', methods=['GET'])
def get_market_snapshot():
    """Get quick market overview"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        snapshot = volatility_monitor.get_market_snapshot()
        
        if not snapshot:
            return jsonify({'error': 'Market snapshot not available'}), 503
        
        return jsonify(snapshot)
    
    except Exception as e:
        logger.error(f"Error fetching market snapshot: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/fear-greed', methods=['GET'])
def get_fear_greed():
    """Get Fear & Greed Index"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        fear_greed = volatility_monitor.get_fear_greed_index()
        return jsonify(fear_greed)
    
    except Exception as e:
        logger.error(f"Error calculating fear & greed: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/volatile-stocks', methods=['GET'])
def get_volatile_stocks():
    """Get top volatile stocks with comprehensive metrics"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        limit = request.args.get('limit', 50, type=int)
        limit = min(limit, 100)  # Cap at 100
        
        volatile_stocks = volatility_monitor.get_top_volatile_stocks(limit=limit)
        
        return jsonify({
            'count': len(volatile_stocks),
            'stocks': volatile_stocks,
            'timestamp': datetime.now().isoformat()
        })
    
    except Exception as e:
        logger.error(f"Error fetching volatile stocks: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/fastest-movers', methods=['GET'])
def get_fastest_movers():
    """Get fastest moving stocks by daily % change"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        limit = request.args.get('limit', 25, type=int)
        limit = min(limit, 50)
        
        fastest = volatility_monitor.get_fastest_movers(limit=limit)
        
        return jsonify({
            'count': len(fastest),
            'movers': fastest,
            'timestamp': datetime.now().isoformat()
        })
    
    except Exception as e:
        logger.error(f"Error fetching fastest movers: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/volume-leaders', methods=['GET'])
def get_volume_leaders():
    """Get stocks with highest volume surges"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        limit = request.args.get('limit', 25, type=int)
        limit = min(limit, 50)
        
        volume_leaders = volatility_monitor.get_volume_leaders(limit=limit)
        
        return jsonify({
            'count': len(volume_leaders),
            'leaders': volume_leaders,
            'timestamp': datetime.now().isoformat()
        })
    
    except Exception as e:
        logger.error(f"Error fetching volume leaders: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/market/momentum-stocks', methods=['GET'])
def get_momentum_stocks():
    """Get stocks with strongest momentum"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        limit = request.args.get('limit', 25, type=int)
        limit = min(limit, 50)
        
        momentum_stocks = volatility_monitor.get_high_momentum_stocks(limit=limit)
        
        return jsonify({
            'count': len(momentum_stocks),
            'stocks': momentum_stocks,
            'timestamp': datetime.now().isoformat()
        })
    
    except Exception as e:
        logger.error(f"Error fetching momentum stocks: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio', methods=['GET'])
@require_api_auth
def get_portfolio():
    """Get complete portfolio analysis"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        analysis = portfolio_analyzer.analyze_portfolio(user_id)
        
        if not analysis:
            return jsonify({'error': 'Could not analyze portfolio'}), 500
        
        return jsonify(analysis)
    
    except Exception as e:
        logger.error(f"Error analyzing portfolio: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/holding/<int:holding_id>', methods=['GET'])
@require_api_auth
def get_holding_analysis(holding_id):
    """Get detailed analysis of specific holding"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        holding_type = request.args.get('type', 'stock')
        analysis = portfolio_analyzer.analyze_holding(holding_id, holding_type)
        
        if not analysis:
            return jsonify({'error': 'Holding not found'}), 404
        
        logger.info(f"Holding {holding_id} analysis: {analysis.get('symbol')} - Recommendation: {analysis.get('recommendation', {}).get('action', 'N/A')}")
        return jsonify(analysis)
    
    except Exception as e:
        logger.error(f"Error analyzing holding {holding_id}: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500

def _format_holding_facts(a, intent, rec):
    """Compact fact sheet about one holding for the AI models."""
    p3 = a.get('phase3') or {}
    unit = 'contracts' if a.get('type') == 'option' else 'shares'
    lines = [
        f"Symbol: {a.get('symbol')}",
        f"Position: {a.get('quantity')} {unit}",
        f"Cost basis: ${a.get('cost_basis')} per unit (${a.get('total_cost')} total)",
        f"Current price: ${a.get('current_price')} (market value ${a.get('market_value')})",
        f"Unrealized P&L: ${a.get('pnl')} ({a.get('pnl_pct')}%)",
        f"Dividends collected on this symbol: ${a.get('dividend_income')}",
        f"Owner's stated thesis / intent: {intent or 'none recorded'}",
        "Quant signals:",
        f"  - Sentiment: {p3.get('sentiment') or 'n/a'} (score {p3.get('sentiment_score')})",
        f"  - Risk grade: {p3.get('risk_grade') or 'n/a'} (risk score {p3.get('risk_score')})",
        f"  - Technical entry score: {p3.get('entry_score')}/100 ({p3.get('entry_recommendation') or 'n/a'})",
        f"Rule-based recommendation: {rec.get('action')} — {rec.get('reason')}",
    ]
    opt = a.get('option_details')
    if opt:
        lines.append(
            f"Option: {opt.get('type')} strike ${opt.get('strike')} exp {opt.get('expiration')} "
            f"({opt.get('days_to_expiry')} days to expiry)"
        )
    return "\n".join(lines)


@app.route('/api/portfolio/holding/<int:holding_id>/ai-read', methods=['GET'])
@require_api_auth
def get_holding_ai_read(holding_id):
    """Multi-model AI read of ONE holding.

    Claude gives the primary analyst take; Gemini gives an independent
    counterpoint / bear-case (two different models, so the reads diverge instead
    of echoing). Falls back to the local LLM only when neither cloud model is
    available. Also surfaces the pre-computed quant signals (sentiment / risk /
    technical entry) that feed the models.
    """
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401

        holding_type = request.args.get('type', 'stock')

        # Ownership check + fetch the stated thesis/intent
        intent = None
        if holding_type == 'stock':
            row = Portfolio.query.filter_by(id=holding_id, user_id=user_id).first()
            if not row:
                return jsonify({'error': 'Holding not found'}), 404
            intent = getattr(row, 'intent', None)
        else:
            row = OptionsPosition.query.filter_by(id=holding_id, user_id=user_id).first()
            if not row:
                return jsonify({'error': 'Holding not found'}), 404

        analysis = portfolio_analyzer.analyze_holding(holding_id, holding_type)
        if not analysis:
            return jsonify({'empty': True, 'message': 'Could not analyze this holding right now.'}), 200

        p3 = analysis.get('phase3') or {}
        rec = analysis.get('recommendation') or {}
        signals = {
            'sentiment': p3.get('sentiment'),
            'sentiment_score': p3.get('sentiment_score'),
            'risk_grade': p3.get('risk_grade'),
            'risk_score': p3.get('risk_score'),
            'entry_score': p3.get('entry_score'),
        }

        facts = _format_holding_facts(analysis, intent, rec)

        analyst_system = (
            "You are a sharp, plain-spoken equity analyst. You are given the facts about ONE "
            "position a retail investor holds: cost basis, current price, unrealized P&L, the owner's "
            "stated thesis, and pre-computed quant signals (sentiment, risk grade, technical entry "
            "score). In 3-4 sentences, tell the owner where this position stands relative to their "
            "thesis and the quant signals, and name the single most important thing to watch next. "
            "Be direct and specific. No bullet points, no preamble, no hedging. Do NOT tell them to buy or sell."
        )
        counter_system = (
            "You are a rigorous, risk-focused analyst giving a SECOND OPINION on ONE position a retail "
            "investor holds. You are given cost basis, current price, unrealized P&L, the owner's stated "
            "thesis, and quant signals (sentiment, risk grade, technical entry score). In 2-3 sentences, "
            "state the strongest counter-argument or the biggest risk to the owner's current stance — the "
            "thing most likely to break the thesis. Be specific and unsentimental. No preamble, no bullet "
            "points. Do NOT give an explicit buy or sell instruction."
        )

        # Run the two cloud models in parallel (both are network-bound).
        from concurrent.futures import ThreadPoolExecutor
        results = {}
        with ThreadPoolExecutor(max_workers=2) as ex:
            futs = {}
            if claude_analyzer.available():
                futs['claude'] = ex.submit(claude_analyzer.read, analyst_system, facts)
            if gemini_analyzer.available():
                futs['gemini'] = ex.submit(gemini_analyzer.read, counter_system, facts)
            for key, fut in futs.items():
                try:
                    results[key] = fut.result(timeout=45)
                except Exception as e:
                    logger.warning("Holding AI read (%s) failed: %s", key, e)
                    results[key] = None

        reads = []
        if results.get('claude'):
            reads.append({'engine': 'claude', 'label': 'Analyst Read · Claude', 'text': results['claude'].strip()})
        if results.get('gemini'):
            reads.append({'engine': 'gemini', 'label': 'Second Opinion · Gemini', 'text': results['gemini'].strip()})

        # Local fallback only if neither cloud model produced anything.
        if not reads:
            try:
                local_prompt = f"{analyst_system}\n\n{facts}\nWrite the 3-4 sentence read now."
                local = llm_analyzer._call_llm([{'role': 'user', 'content': local_prompt}], timeout=60)
                if local and not (local.lstrip().startswith("{'") or "'choices'" in local or 'rkllm_chat' in local):
                    reads.append({'engine': 'local', 'label': 'Local LLM', 'text': local.strip()})
            except Exception as e:
                logger.warning("Local LLM fallback failed for holding ai-read: %s", e)

        if not reads:
            return jsonify({'empty': True, 'signals': signals, 'symbol': analysis.get('symbol'),
                            'message': 'AI analysis unavailable right now.'}), 200

        return jsonify({
            'symbol': analysis.get('symbol'),
            'signals': signals,
            'recommendation': {'action': rec.get('action'), 'reason': rec.get('reason')},
            'reads': reads,
        }), 200

    except Exception as e:
        logger.error(f"Error in holding ai-read {holding_id}: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'AI analysis temporarily unavailable'}), 200


@app.route('/api/ai/status', methods=['GET'])
@require_api_auth
def get_ai_status():
    """Diagnostic: which AI engines are wired up (no secrets exposed, just booleans).

    ?test=1 additionally fires a tiny live Gemini call and returns the raw error
    string if it fails — for diagnosing why a provider is silent.
    """
    import claude_analyzer as _cl
    import gemini_analyzer as _gm
    out = {
        'claude': {
            'available': claude_analyzer.available(),
            'package_importable': _cl._ANTHROPIC_AVAILABLE,
            'key_set': bool(getattr(Config, 'ANTHROPIC_API_KEY', '')),
            'model': claude_analyzer.model,
        },
        'gemini': {
            'available': gemini_analyzer.available(),
            'package_importable': _gm._GENAI_AVAILABLE,
            'key_set': bool(getattr(Config, 'GOOGLE_AI_API_KEY', '')),
            'model': gemini_analyzer.model,
        },
    }
    if request.args.get('test') == '1':
        # The booleans above are free; ?test=1 fires live Claude and Gemini calls, so the
        # diagnostic stays open while the part that costs money does not.
        if not _can_use_ai():
            return jsonify({'error': 'Live provider tests require the "ai_analysis" permission.',
                            'missing_permission': 'ai_analysis'}), 403
        if claude_analyzer.available():
            try:
                # Live one-shot — reflects exactly what users get, and now fails fast
                # (15s timeout) instead of hanging the whole request.
                out['claude']['test_read'] = claude_analyzer.read(
                    "Reply with the single word OK.", "Say OK.", max_tokens=10)
            except Exception as e:
                out['claude']['test_error'] = repr(e)
            out['claude']['last_error'] = getattr(claude_analyzer, 'last_error', None)
        if gemini_analyzer.available():
            try:
                out['gemini']['available_models'] = gemini_analyzer.list_models()
            except Exception as e:
                out['gemini']['list_error'] = repr(e)
            try:
                # Uses the self-healing read path, so this reflects what users get.
                out['gemini']['test_read'] = gemini_analyzer.read("Reply with the single word OK.", "Say OK.")
                out['gemini']['resolved_model'] = gemini_analyzer._resolved_model
            except Exception as e:
                out['gemini']['test_error'] = repr(e)
            out['gemini']['last_error'] = getattr(gemini_analyzer, 'last_error', None)
    return jsonify(out), 200


@app.route('/api/portfolio/holding/<int:holding_id>', methods=['DELETE'])
@require_api_auth
def delete_holding(holding_id):
    """Delete a portfolio holding"""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        
        holding = Portfolio.query.filter_by(id=holding_id, user_id=user_id).first()
        if not holding:
            return jsonify({'error': 'Holding not found'}), 404
        
        db.session.delete(holding)
        db.session.commit()
        
        logger.info(f"Deleted holding {holding.symbol} (ID: {holding_id}) for user {user_id}")
        return jsonify({'message': 'Holding deleted successfully'}), 200
    
    except Exception as e:
        logger.error(f"Error deleting holding {holding_id}: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/holding/<int:holding_id>', methods=['PUT'])
@require_api_auth
def update_holding(holding_id):
    """Update a portfolio holding (e.g., cost basis)"""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json()
        
        holding = Portfolio.query.filter_by(id=holding_id, user_id=user_id).first()
        if not holding:
            return jsonify({'error': 'Holding not found'}), 404
        
        if 'cost_basis' in data:
            holding.average_cost = float(data['cost_basis'])
        
        if 'purchase_date' in data:
            purchase_date = data['purchase_date']
            if purchase_date:
                try:
                    from datetime import datetime
                    holding.purchase_date = datetime.fromisoformat(purchase_date.replace('Z', '+00:00'))
                except:
                    pass
        
        if 'account_id' in data:
            new_account_id = data['account_id']
            if new_account_id is not None:
                account = PortfolioAccount.query.filter_by(id=new_account_id, user_id=user_id).first()
                if not account:
                    return jsonify({'error': 'Account not found'}), 404
            holding.account_id = new_account_id

        if 'intent' in data:
            val = data['intent']
            holding.intent = val if val in ('core', 'lottery', 'signal') else None

        if 'ipo_lock_until' in data:
            val = data['ipo_lock_until']
            if val:
                try:
                    from datetime import datetime as _dt
                    holding.ipo_lock_until = _dt.fromisoformat(str(val)[:10]).date()
                except Exception:
                    return jsonify({'error': 'ipo_lock_until must be YYYY-MM-DD'}), 400
            else:
                holding.ipo_lock_until = None

        # Per-position take-profit / stop-loss targets (% of average cost).
        # Send null/empty to clear. TP must be positive; SL between 0 and 100.
        for field, label in (('take_profit_pct', 'take_profit_pct'), ('stop_loss_pct', 'stop_loss_pct')):
            if field in data:
                raw = data[field]
                if raw in (None, ''):
                    setattr(holding, field, None)
                else:
                    try:
                        pct = float(raw)
                    except (TypeError, ValueError):
                        return jsonify({'error': f'{label} must be a number'}), 400
                    if pct <= 0:
                        return jsonify({'error': f'{label} must be greater than 0'}), 400
                    if field == 'stop_loss_pct' and pct >= 100:
                        return jsonify({'error': 'stop_loss_pct must be less than 100'}), 400
                    setattr(holding, field, pct)

        db.session.commit()

        logger.info(f"Updated holding {holding.symbol} (ID: {holding_id}) for user {user_id}")
        return jsonify({'message': 'Holding updated successfully'}), 200
    
    except Exception as e:
        logger.error(f"Error updating holding {holding_id}: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/transaction', methods=['POST'])
@require_api_auth
def record_portfolio_transaction():
    """Record a sell transaction or position adjustment"""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        data = request.get_json()
        
        holding_id = data.get('holding_id')
        transaction_type = data.get('transaction_type', 'sell')
        quantity = data.get('quantity')
        price = float(data.get('price', 0))
        sell_all = data.get('sell_all', False)
        
        holding = Portfolio.query.filter_by(id=holding_id, user_id=user_id).first()
        if not holding:
            return jsonify({'error': 'Holding not found'}), 404
        
        # Record transaction in Transaction table
        transaction = Transaction(
            user_id=user_id,
            account_id=holding.account_id,
            symbol=holding.symbol,
            asset_type=holding.asset_type or 'stock',
            transaction_type=transaction_type,
            quantity=(float(quantity) if quantity else float(holding.quantity)),
            price=price,
            transaction_date=datetime.utcnow()
        )
        db.session.add(transaction)
        
        # Update or delete holding
        holding_quantity = float(holding.quantity)
        sell_quantity = float(quantity) if quantity else holding_quantity
        if sell_all:
            sell_quantity = holding_quantity
        sell_quantity = min(sell_quantity, holding_quantity)

        # A sale returns cash to the account it was sold from: proceeds =
        # shares sold x execution price. Credit the account's cash balance so
        # available cash reflects the sale (buy-side cash handling lives elsewhere).
        proceeds = round(sell_quantity * float(price or 0), 2)
        new_cash = None
        if transaction_type == 'sell' and holding.account_id:
            _acct = PortfolioAccount.query.filter_by(id=holding.account_id, user_id=user_id).first()
            if _acct:
                _acct.cash_balance = round(float(_acct.cash_balance or 0) + proceeds, 2)
                new_cash = float(_acct.cash_balance)

        if sell_all or sell_quantity >= holding_quantity:
            # Selling entire position
            db.session.delete(holding)
            logger.info(f"Sold all of {holding.symbol} at ${price} for user {user_id}")
        elif quantity:
            # Partial sell
            holding.quantity = holding_quantity - sell_quantity
            logger.info(f"Sold {sell_quantity} shares of {holding.symbol} at ${price} for user {user_id}")
        
        db.session.commit()
        
        _resp = {'message': 'Transaction recorded successfully', 'proceeds': proceeds}
        if new_cash is not None:
            _resp['cash_balance'] = new_cash
        return jsonify(_resp), 200
    
    except Exception as e:
        logger.error(f"Error recording transaction: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/transfer', methods=['POST'])
@require_api_auth
def transfer_portfolio_holding():
    """Move part of a holding to another account, or off-platform entirely.

    A transfer is not a sale. No cash changes hands, so no account's cash balance
    moves and no gain is realised on the amount that arrives - it keeps the cost
    basis it already had. That matters because exchanges generally do not record a
    price at transfer time, and inventing one would restate the gain on a position
    that was only moved.

    The network fee is different. That quantity is gone, so it is a disposal:
    recorded at the transfer's unit price, realising whatever gain or loss it
    carried, but crediting no cash because none was received.

    Body:
        holding_id      source holding
        to_account_id   destination portfolio account, or null to withdraw off-platform
        quantity        units that arrive at the destination
        fee_quantity    units consumed by the network (optional, default 0)
        unit_price      price per unit, or omit and send total_value
        total_value     value of quantity + fee together; unit price is derived from it
    """
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Phase 2 not enabled'}), 503

    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401

        data = request.get_json() or {}
        holding = Portfolio.query.filter_by(id=data.get('holding_id'), user_id=user_id).first()
        if not holding:
            return jsonify({'error': 'Holding not found'}), 404

        try:
            quantity = float(data.get('quantity') or 0)
            fee_quantity = float(data.get('fee_quantity') or 0)
        except (TypeError, ValueError):
            return jsonify({'error': 'Quantity and fee must be numbers'}), 400

        if quantity <= 0:
            return jsonify({'error': 'Transfer quantity must be greater than zero'}), 400
        if fee_quantity < 0:
            return jsonify({'error': 'Fee cannot be negative'}), 400

        held = float(holding.quantity)
        leaving = quantity + fee_quantity
        # Guard against floating point making an exact "send everything" look short.
        if leaving - held > 1e-9:
            return jsonify({'error': f'Only {held} held; {leaving} would leave the account'}), 400

        # Unit price: given directly, derived from the total, or finally the last
        # known price. The total covers quantity AND fee, which is how an exchange
        # reports it - "sent 0.01, fee 0.000015, total $809.98".
        unit_price = data.get('unit_price')
        total_value = data.get('total_value')
        if unit_price not in (None, ''):
            unit_price = float(unit_price)
        elif total_value not in (None, '') and leaving > 0:
            unit_price = float(total_value) / leaving
        else:
            unit_price = float(holding.current_price or holding.average_cost or 0)

        source_cost = float(holding.average_cost or 0)
        symbol = holding.symbol
        asset_type = holding.asset_type or 'stock'
        source_account_id = holding.account_id

        destination = None
        to_account_id = data.get('to_account_id')
        if to_account_id not in (None, '', 'external'):
            to_account_id = int(to_account_id)
            if to_account_id == source_account_id:
                return jsonify({'error': 'Source and destination accounts are the same'}), 400
            if not PortfolioAccount.query.filter_by(id=to_account_id, user_id=user_id).first():
                return jsonify({'error': 'Destination account not found'}), 404

            destination = Portfolio.query.filter_by(
                user_id=user_id, symbol=symbol, asset_type=asset_type, account_id=to_account_id
            ).first()
        else:
            to_account_id = None

        # --- move the quantity -------------------------------------------------
        remaining = held - leaving
        if remaining <= 1e-9:
            db.session.delete(holding)
            remaining = 0.0
        else:
            holding.quantity = remaining
            holding.last_updated = datetime.utcnow()

        if to_account_id is not None:
            if destination:
                # Weighted average: the arriving units bring their own basis with
                # them rather than being marked to the transfer price.
                existing_qty = float(destination.quantity)
                existing_cost = float(destination.average_cost or 0)
                combined = existing_qty + quantity
                destination.average_cost = (
                    ((existing_qty * existing_cost) + (quantity * source_cost)) / combined
                    if combined else source_cost
                )
                destination.quantity = combined
                destination.last_updated = datetime.utcnow()
            else:
                destination = Portfolio(
                    user_id=user_id,
                    account_id=to_account_id,
                    symbol=symbol,
                    asset_type=asset_type,
                    quantity=quantity,
                    average_cost=source_cost,
                    current_price=holding.current_price,
                    purchase_date=datetime.utcnow(),
                    last_updated=datetime.utcnow(),
                )
                db.session.add(destination)

        # --- the paper trail ---------------------------------------------------
        now = datetime.utcnow()
        db.session.add(Transaction(
            user_id=user_id, account_id=source_account_id, symbol=symbol,
            asset_type=asset_type, transaction_type='transfer_out',
            quantity=quantity, price=unit_price, transaction_date=now,
            notes=f'Transfer out to account {to_account_id}' if to_account_id else 'Withdrawn off-platform',
        ))

        if to_account_id is not None:
            db.session.add(Transaction(
                user_id=user_id, account_id=to_account_id, symbol=symbol,
                asset_type=asset_type, transaction_type='transfer_in',
                quantity=quantity, price=unit_price, transaction_date=now,
                notes=f'Transfer in from account {source_account_id}',
            ))

        realised = None
        if fee_quantity > 0:
            # The fee is disposed of at the transfer price. Its gain or loss is
            # against the basis it carried; no cash is credited, because none came in.
            realised = round(fee_quantity * (unit_price - source_cost), 2)
            db.session.add(Transaction(
                user_id=user_id, account_id=source_account_id, symbol=symbol,
                asset_type=asset_type, transaction_type='fee',
                quantity=fee_quantity, price=unit_price, transaction_date=now,
                notes=f'Network fee on transfer; disposed at {unit_price:.8f}',
            ))

        db.session.commit()

        logger.info(
            "Transfer: user %s moved %s %s (fee %s) from account %s to %s at %s",
            user_id, quantity, symbol, fee_quantity, source_account_id, to_account_id, unit_price,
        )

        return jsonify({
            'message': 'Transfer recorded',
            'symbol': symbol,
            'quantity': quantity,
            'fee_quantity': fee_quantity,
            'unit_price': unit_price,
            'total_value': round(leaving * unit_price, 2),
            'cost_basis_carried': source_cost,
            'fee_realised_gain': realised,
            'source_remaining': remaining,
        }), 200

    except Exception as e:
        logger.error(f"Error recording transfer: {e}")
        logger.error(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/price-history', methods=['GET'])
@require_api_auth
def get_price_history():
    """Price history for one symbol over a selectable range (holding detail chart).

    Reuses the resilient FinancialDataFetcher (yfinance + DefeatBeta fallback).
    """
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        symbol = (request.args.get('symbol') or '').upper().strip()
        rng = (request.args.get('range') or '1w').lower()
        if not symbol:
            return jsonify({'empty': True, 'message': 'symbol required'}), 200

        # range -> (yfinance period, interval)
        RANGES = {
            '1d': ('1d', '5m'),
            '1w': ('5d', '30m'),
            '1m': ('1mo', '1d'),
            '3m': ('3mo', '1d'),
            '1y': ('1y', '1d'),
        }
        period, interval = RANGES.get(rng, RANGES['1w'])

        df = data_fetcher.fetch_stock_data(symbol, period=period, interval=interval)
        if df is None or getattr(df, 'empty', True):
            return jsonify({'symbol': symbol, 'range': rng, 'points': [], 'empty': True,
                            'message': f'No price data for {symbol} ({rng})'}), 200

        col = 'Close' if 'Close' in df.columns else ('close' if 'close' in df.columns else None)
        if col is None:
            return jsonify({'symbol': symbol, 'range': rng, 'points': [], 'empty': True,
                            'message': 'No close prices'}), 200

        series = df[col].dropna()
        points = []
        for ts, val in series.items():
            try:
                t = ts.isoformat()
            except Exception:
                t = str(ts)
            points.append({'t': t, 'c': round(float(val), 4)})

        # Downsample to keep the payload light (~300 points max)
        if len(points) > 300:
            step = (len(points) // 300) + 1
            last = points[-1]
            points = points[::step]
            if points[-1] is not last:
                points.append(last)

        return jsonify({'symbol': symbol, 'range': rng, 'points': points}), 200
    except Exception as e:
        logger.error(f"Error in price-history: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'Price history unavailable'}), 200

@app.route('/api/portfolio/rebalance', methods=['GET'])
@require_api_auth
def get_rebalancing_suggestions():
    """Get portfolio rebalancing suggestions"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        suggestions = portfolio_analyzer.get_rebalancing_suggestions(user_id)
        
        return jsonify({'suggestions': suggestions})
    
    except Exception as e:
        logger.error(f"Error generating rebalancing suggestions: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/portfolio/history', methods=['GET'])
@require_api_auth
def get_portfolio_history():
    """Get portfolio value history for charting"""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        period = request.args.get('period', '1m')
        
        period_map = {
            '1d': 1, '1w': 7, '1m': 30, '6m': 180,
            '1y': 365, '3y': 1095, '5y': 1825, 'max': 9999
        }
        days = period_map.get(period, 30)
        
        from datetime import datetime, timedelta
        since = datetime.utcnow() - timedelta(days=days)
        
        # Always build history from real price data
        history = _build_portfolio_history(user_id, days)
        
        # Fall back to snapshots only if price history is empty
        if not history:
            snapshots = PortfolioSnapshot.query.filter(
                PortfolioSnapshot.user_id == user_id,
                PortfolioSnapshot.timestamp >= since
            ).order_by(PortfolioSnapshot.timestamp.asc()).all()
            if snapshots:
                history = [s.to_dict() for s in snapshots]
        
        # Save a snapshot while we're here
        try:
            portfolio_analyzer.save_portfolio_snapshot(user_id)
        except Exception:
            pass
        
        return jsonify({'history': history, 'period': period})
    
    except Exception as e:
        logger.error(f"Error fetching portfolio history: {e}")
        return jsonify({'error': str(e)}), 500

def _build_portfolio_history(user_id, days):
    """Portfolio value history reconstructed from the transaction ledger.

    Walks actual position state over time (buys add, sells remove — avg-cost
    basis), valued with historical prices, so every period is accurate rather
    than applying today's positions to old prices. Holdings with no recorded
    transaction (e.g. a directly-added crypto position) get a synthesized
    opening lot at their purchase_date.
    """
    from datetime import datetime, timedelta
    from collections import defaultdict
    import yfinance as yf
    import pandas as pd
    from data_fetcher import normalize_crypto_symbol

    def _yf(sym, atype):
        sym = (sym or '').upper()
        return sym if '-' in sym else normalize_crypto_symbol(sym, atype)

    holdings = Portfolio.query.filter_by(user_id=user_id).all()
    if not holdings:
        return []

    end = datetime.now()
    period_start = (end - timedelta(days=days)).date()

    # Position-change events from the ledger: (date, yf_symbol, qty_delta, price)
    txns = Transaction.query.filter_by(user_id=user_id).order_by(Transaction.transaction_date.asc()).all()
    events = []
    seen = set()
    for t in txns:
        if (t.asset_type or 'stock') == 'option':
            continue
        d = t.transaction_date.date() if isinstance(t.transaction_date, datetime) else t.transaction_date
        if not d:
            continue
        ysym = _yf(t.symbol, t.asset_type or 'stock')
        q = float(t.quantity or 0)
        events.append((d, ysym, q if t.transaction_type == 'buy' else -q, float(t.price or 0)))
        seen.add((t.symbol or '').upper())

    # Holdings without any transaction → synthesize an opening lot at purchase_date
    for h in holdings:
        if (h.symbol or '').upper() not in seen:
            d = h.purchase_date.date() if isinstance(h.purchase_date, datetime) else (h.purchase_date or end.date())
            events.append((d, _yf(h.symbol, h.asset_type or 'stock'), float(h.quantity or 0), float(h.average_cost or 0)))

    if not events:
        return []
    events.sort(key=lambda e: e[0])
    earliest = events[0][0]
    start = earliest if days >= 9999 else max(period_start, earliest)
    if start > end.date():
        start = earliest

    # Historical prices for every symbol that ever appeared
    price_data = {}
    for ysym in sorted({e[1] for e in events}):
        try:
            hist = yf.Ticker(ysym).history(start=start, end=end + timedelta(days=1))
            if not hist.empty:
                s = hist['Close']
                s.index = [d.date() if hasattr(d, 'date') else d for d in s.index]
                price_data[ysym] = s[~pd.Index(s.index).duplicated(keep='last')]
        except Exception:
            continue
    if not price_data:
        return []

    all_dates = sorted({d for s in price_data.values() for d in s.index if d >= start})
    if not all_dates:
        return []
    date_index = pd.Index(all_dates)
    price_re = {ys: pd.Series(s.values, index=pd.Index(s.index)).sort_index().reindex(date_index, method='ffill')
                for ys, s in price_data.items()}

    # Walk dates, applying events, tracking (qty, cost) per symbol with avg cost
    state = defaultdict(lambda: [0.0, 0.0])
    ei, n = 0, len(events)
    history = []
    for i, date in enumerate(all_dates):
        while ei < n and events[ei][0] <= date:
            _, ysym, dq, px = events[ei]
            st = state[ysym]
            if dq >= 0:
                st[0] += dq
                st[1] += dq * px
            else:
                if st[0] > 0:
                    st[1] -= (min(-dq, st[0]) / st[0]) * st[1]
                st[0] += dq
                if st[0] < 1e-9:
                    st[0], st[1] = 0.0, 0.0
            ei += 1
        total_value = total_cost = 0.0
        for ysym, st in state.items():
            if st[0] <= 0:
                continue
            pr = price_re.get(ysym)
            if pr is None:
                continue
            price = pr.iloc[i]
            if price is not None and not pd.isna(price):
                total_value += st[0] * float(price)
                total_cost += st[1]
        if total_value > 0:
            pnl = total_value - total_cost
            history.append({
                'timestamp': datetime.combine(date, datetime.min.time()).isoformat(),
                'total_value': round(total_value, 2),
                'total_cost_basis': round(total_cost, 2),
                'total_pnl': round(pnl, 2),
                'total_pnl_pct': round((pnl / total_cost * 100) if total_cost > 0 else 0, 4),
            })
    return history

@app.route('/api/alerts', methods=['GET'])
@require_api_auth
def get_alerts():
    """Get all active alerts for user"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        
        from models import Alert
        alerts = Alert.query.filter_by(
            user_id=user_id,
            status='active'
        ).all()
        
        return jsonify({'alerts': [alert.to_dict() for alert in alerts]})
    
    except Exception as e:
        logger.error(f"Error fetching alerts: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alerts/triggered', methods=['GET'])
@require_api_auth
def get_triggered_alerts():
    """Get recently triggered alerts"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        triggered = smart_alerts.get_triggered_alerts(user_id)
        
        return jsonify({'alerts': triggered})
    
    except Exception as e:
        logger.error(f"Error fetching triggered alerts: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alerts', methods=['POST'])
@require_api_auth
def create_alert():
    """Create a new smart alert"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        data = request.get_json()
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        
        symbol = data.get('symbol')
        alert_type = data.get('alert_type')
        condition = data.get('condition')
        priority = data.get('priority', 'medium')
        
        if not all([symbol, alert_type, condition]):
            return jsonify({'error': 'Missing required parameters'}), 400
        
        alert = smart_alerts.create_alert(
            user_id=user_id,
            symbol=symbol,
            alert_type=alert_type,
            condition=condition,
            priority=priority
        )
        
        if alert:
            return jsonify(alert.to_dict()), 201
        else:
            return jsonify({'error': 'Failed to create alert'}), 500
    
    except Exception as e:
        logger.error(f"Error creating alert: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alerts/<int:alert_id>', methods=['DELETE'])
@require_api_auth
def delete_alert(alert_id):
    """Delete an alert"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        success = smart_alerts.delete_alert(alert_id)
        
        if success:
            return jsonify({'message': 'Alert deleted'}), 200
        else:
            return jsonify({'error': 'Alert not found'}), 404
    
    except Exception as e:
        logger.error(f"Error deleting alert: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alerts/<int:alert_id>/dismiss', methods=['PUT'])
@require_api_auth
def dismiss_alert(alert_id):
    """Dismiss/acknowledge an alert"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    
    try:
        success = smart_alerts.dismiss_alert(alert_id)
        
        if success:
            return jsonify({'message': 'Alert dismissed'}), 200
        else:
            return jsonify({'error': 'Alert not found'}), 404
    
    except Exception as e:
        logger.error(f"Error dismissing alert: {e}")
        return jsonify({'error': str(e)}), 500

# ===========================
# LIMIT-PRICE ALERT (convenience)
# ===========================

@app.route('/api/alerts/limit', methods=['POST'])
@require_api_auth
def create_limit_alert():
    """Create a buy/sell limit-price alert.

    Body: {symbol, price, side}. side='buy' fires when price drops to/below the
    limit; side='sell' fires when price rises to/above it. Thin wrapper over the
    smart-alerts price engine so 'notify me at my limit' is one call.
    """
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Phase 4 not enabled'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401

        data = request.get_json() or {}
        symbol = (data.get('symbol') or '').upper().strip()
        side = (data.get('side') or 'buy').lower().strip()
        try:
            price = float(data.get('price'))
        except (TypeError, ValueError):
            return jsonify({'error': 'A numeric price is required'}), 400

        if not symbol:
            return jsonify({'error': 'symbol is required'}), 400
        if side not in ('buy', 'sell'):
            return jsonify({'error': "side must be 'buy' or 'sell'"}), 400

        # buy limit -> alert when price falls to/below; sell limit -> rises to/above
        direction = 'below' if side == 'buy' else 'above'
        alert = smart_alerts.create_price_alert(
            user_id=user_id,
            symbol=symbol,
            target_price=price,
            direction=direction
        )

        if alert:
            return jsonify(alert.to_dict()), 201
        return jsonify({'error': 'Failed to create limit alert'}), 500

    except Exception as e:
        logger.error(f"Error creating limit alert: {e}")
        return jsonify({'error': str(e)}), 500


# ===========================
# NOTIFICATION FEED (durable history of fired alerts)
# ===========================

@app.route('/api/notifications', methods=['GET'])
@require_api_auth
def list_notifications():
    """List the user's notifications (fired alerts + system messages).

    Query params: unread=1 to only return unread; limit (default 50, max 200).
    """
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401

        q = Notification.query.filter_by(user_id=user_id)
        if request.args.get('unread') in ('1', 'true', 'yes'):
            q = q.filter_by(read=False)

        try:
            limit = min(int(request.args.get('limit', 50)), 200)
        except (TypeError, ValueError):
            limit = 50

        items = q.order_by(Notification.created_at.desc()).limit(limit).all()
        unread_count = Notification.query.filter_by(user_id=user_id, read=False).count()

        return jsonify({
            'notifications': [n.to_dict() for n in items],
            'unread_count': unread_count,
            'count': len(items)
        })
    except Exception as e:
        logger.error(f"Error listing notifications: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/notifications/unread-count', methods=['GET'])
@require_api_auth
def notifications_unread_count():
    """Lightweight badge count of unread notifications."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        count = Notification.query.filter_by(user_id=user_id, read=False).count()
        return jsonify({'unread_count': count})
    except Exception as e:
        logger.error(f"Error counting notifications: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/notifications/<int:notification_id>/read', methods=['PUT', 'POST'])
@require_api_auth
def mark_notification_read(notification_id):
    """Mark a single notification as read."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        note = Notification.query.filter_by(id=notification_id, user_id=user_id).first()
        if not note:
            return jsonify({'error': 'Notification not found'}), 404
        note.read = True
        db.session.commit()
        return jsonify({'message': 'marked read'})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error marking notification read: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/notifications/read-all', methods=['PUT', 'POST'])
@require_api_auth
def mark_all_notifications_read():
    """Mark every unread notification for the user as read."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        updated = Notification.query.filter_by(user_id=user_id, read=False).update({'read': True})
        db.session.commit()
        return jsonify({'message': 'all marked read', 'updated': updated})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error marking all notifications read: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/notifications/<int:notification_id>', methods=['DELETE'])
@require_api_auth
def delete_notification(notification_id):
    """Delete a notification from the feed."""
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        note = Notification.query.filter_by(id=notification_id, user_id=user_id).first()
        if not note:
            return jsonify({'error': 'Notification not found'}), 404
        db.session.delete(note)
        db.session.commit()
        return jsonify({'message': 'deleted'})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error deleting notification: {e}")
        return jsonify({'error': str(e)}), 500


# ===========================
# PHASE 5: AI ALERT SUGGESTIONS
# ===========================

@app.route('/api/alert-suggestions', methods=['GET'])
@require_api_auth
def get_alert_suggestions():
    """Get pending AI-generated alert suggestions"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Alert suggestions not available'}), 503
    
    try:
        # Get existing active alerts to filter out matching suggestions
        existing_alerts = []
        try:
            active_alerts = Alert.query.filter_by(
                user_id=current_user.id,
                status='active',
                enabled=True
            ).all()
            existing_alerts = [a.to_dict() for a in active_alerts]
            
            # Clean up suggestions that match existing alerts
            alert_suggestions.cleanup_matching_alerts(existing_alerts)
        except Exception as e:
            logger.warning(f"Could not filter existing alerts: {e}")
        
        suggestions = alert_suggestions.get_pending_suggestions(limit=20)
        return jsonify({
            'suggestions': [s.to_dict() for s in suggestions],
            'count': len(suggestions)
        }), 200
    
    except Exception as e:
        logger.error(f"Error fetching alert suggestions: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alert-suggestions/generate', methods=['POST'])
@require_api_auth
def generate_alert_suggestions():
    """Generate new alert suggestions for watchlist and portfolio"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Alert suggestions not available'}), 503
    
    try:
        data = request.get_json() or {}
        symbols = data.get('symbols', [])
        
        # Get portfolio holdings if available
        portfolio_holdings = []
        if PHASE2_ENABLED:
            holdings = Portfolio.query.filter_by(user_id=current_user.id).all()
            portfolio_holdings = [h.to_dict() for h in holdings]
            
            # Add portfolio symbols to watchlist
            for h in holdings:
                if h.symbol not in symbols:
                    symbols.append(h.symbol)
        
        # Get existing active alerts to avoid duplicates
        existing_alerts = []
        try:
            active_alerts = Alert.query.filter_by(
                user_id=current_user.id,
                status='active',
                enabled=True
            ).all()
            existing_alerts = [a.to_dict() for a in active_alerts]
        except Exception as e:
            logger.warning(f"Could not fetch existing alerts: {e}")
        
        # Generate suggestions
        new_suggestions = alert_suggestions.generate_suggestions(symbols, portfolio_holdings)
        
        # Save to database (filtering out ones matching existing alerts)
        saved_count = alert_suggestions.save_suggestions(new_suggestions, existing_alerts)
        
        return jsonify({
            'message': f'Generated {len(new_suggestions)} suggestions, saved {saved_count} new ones',
            'suggestions': new_suggestions
        }), 200
    
    except Exception as e:
        logger.error(f"Error generating alert suggestions: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/alert-suggestions/<int:suggestion_id>/accept', methods=['POST'])
@require_api_auth
def accept_alert_suggestion(suggestion_id):
    """Accept a suggestion and create an alert"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Alert suggestions not available'}), 503
    
    try:
        logger.info(f"User {current_user.id} accepting suggestion {suggestion_id}")
        
        # Accept the suggestion and get alert data
        alert_data = alert_suggestions.accept_suggestion(suggestion_id)
        
        if not alert_data:
            logger.error(f"Suggestion {suggestion_id} not found or already actioned")
            return jsonify({'error': 'Suggestion not found'}), 404
        
        logger.info(f"Creating alert from suggestion {suggestion_id}: {alert_data}")
        
        # Create condition dict for smart_alerts
        condition = {
            'metric': 'price',
            'operator': '>' if alert_data['type'] == 'high' else '<',
            'value': float(alert_data['price'])
        }
        
        # Create the actual alert
        alert = smart_alerts.create_alert(
            user_id=current_user.id,
            symbol=alert_data['symbol'],
            alert_type='price',
            condition=condition,
            priority='high'
        )
        
        if alert:
            logger.info(f"Alert created successfully: ID={alert.id} for {alert.symbol}")
            return jsonify({
                'message': 'Alert created successfully',
                'alert': alert.to_dict()
            }), 201
        else:
            logger.error("smart_alerts.create_alert returned None")
            return jsonify({'error': 'Failed to create alert - check server logs'}), 500
    
    except Exception as e:
        logger.error(f"Error accepting suggestion {suggestion_id}: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500

@app.route('/api/alert-suggestions/<int:suggestion_id>/dismiss', methods=['POST'])
@require_api_auth
def dismiss_alert_suggestion(suggestion_id):
    """Dismiss a suggestion"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Alert suggestions not available'}), 503
    
    try:
        success = alert_suggestions.dismiss_suggestion(suggestion_id)
        
        if success:
            return jsonify({'message': 'Suggestion dismissed'}), 200
        else:
            return jsonify({'error': 'Suggestion not found'}), 404
    
    except Exception as e:
        logger.error(f"Error dismissing suggestion: {e}")
        return jsonify({'error': str(e)}), 500

# ============================================================================
# Politician Trading Data API Endpoints
# ============================================================================

@app.route('/api/insider-clusters', methods=['GET'])
@require_api_auth
def get_insider_clusters():
    """Recent insider (SEC Form 4) cluster buys — multiple insiders buying the same
    stock in a tight window. Powers the copy-trading 'Pro Traders' tab."""
    try:
        from insider_trades import get_insider_tracker
        limit = request.args.get('limit', 30, type=int)
        clusters = get_insider_tracker().get_cluster_buys(limit=limit)
        return jsonify({'clusters': clusters, 'count': len(clusters)}), 200
    except Exception as e:
        logger.error(f"Error fetching insider clusters: {e}")
        return jsonify({'clusters': [], 'count': 0, 'error': str(e)}), 200


@app.route('/api/politician-trades', methods=['GET'])
@require_api_auth
def get_politician_trades():
    """Get recent politician trades"""
    try:
        days = request.args.get('days', 30, type=int)
        politician_tracker = PoliticianTradeTracker()
        trades = politician_tracker.get_recent_trades(days=days)
        
        return jsonify({
            'trades': trades,
            'count': len(trades)
        }), 200
    except Exception as e:
        logger.error(f"Error fetching politician trades: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/politician-trades/trending', methods=['GET'])
@require_api_auth
def get_trending_politician_stocks():
    """Get trending stocks among politicians"""
    try:
        politician_tracker = PoliticianTradeTracker()
        trending = politician_tracker.get_trending_symbols()
        
        return jsonify({
            'trending': trending
        }), 200
    except Exception as e:
        logger.error(f"Error fetching trending stocks: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/politician-trades/symbol/<symbol>', methods=['GET'])
@require_api_auth
def get_politician_trades_by_symbol(symbol):
    """Get politician trades for a specific symbol"""
    try:
        politician_tracker = PoliticianTradeTracker()
        trades = politician_tracker.search_by_symbol(symbol)
        
        return jsonify({
            'symbol': symbol,
            'trades': trades,
            'count': len(trades)
        }), 200
    except Exception as e:
        logger.error(f"Error fetching trades for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/politician-trades/performance', methods=['GET'])
@require_api_auth
def get_politician_performance():
    """Get performance metrics by politician"""
    try:
        politician_name = request.args.get('politician')
        politician_tracker = PoliticianTradeTracker()
        performance = politician_tracker.get_politician_performance(politician_name)
        
        return jsonify({
            'politicians': performance
        }), 200
    except Exception as e:
        logger.error(f"Error fetching politician performance: {e}")
        return jsonify({'error': str(e)}), 500

# ============================================================================
# Feature #3: News & Events Feed API Endpoints
# ============================================================================

@app.route('/api/news/market', methods=['GET'])
@require_api_auth
def get_market_news():
    """Get general market news"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'News feed not available'}), 503
    
    try:
        limit = request.args.get('limit', 20, type=int)
        news = news_fetcher.get_market_news(limit=limit)
        
        return jsonify({
            'news': news,
            'count': len(news)
        }), 200
    
    except Exception as e:
        logger.error(f"Error fetching market news: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/news/symbol/<symbol>', methods=['GET'])
@require_api_auth
def get_symbol_news(symbol):
    """Get news for a specific symbol"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'News feed not available'}), 503
    
    try:
        limit = request.args.get('limit', 10, type=int)
        news = news_fetcher.get_symbol_news(symbol.upper(), limit=limit)
        
        return jsonify({
            'symbol': symbol.upper(),
            'news': news,
            'count': len(news)
        }), 200
    
    except Exception as e:
        logger.error(f"Error fetching news for {symbol}: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/news/earnings', methods=['GET'])
@require_api_auth
def get_earnings_calendar():
    """Get upcoming earnings calendar"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Earnings calendar not available'}), 503
    
    try:
        days_ahead = request.args.get('days', 7, type=int)
        earnings = news_fetcher.get_earnings_calendar(days_ahead=days_ahead)
        
        return jsonify({
            'earnings': earnings,
            'count': len(earnings),
            'days_ahead': days_ahead
        }), 200
    
    except Exception as e:
        logger.error(f"Error fetching earnings calendar: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/news/trending', methods=['GET'])
@require_api_auth
def get_trending_tickers():
    """Get trending tickers with news"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Trending tickers not available'}), 503
    
    try:
        limit = request.args.get('limit', 10, type=int)
        trending = news_fetcher.get_trending_tickers(limit=limit)
        
        return jsonify({
            'trending': trending,
            'count': len(trending)
        }), 200
    
    except Exception as e:
        logger.error(f"Error fetching trending tickers: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/news/market-summary', methods=['GET'])
@require_api_auth
def get_market_summary():
    """Get market summary with news sentiment"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Market summary not available'}), 503
    
    try:
        summary = news_fetcher.get_market_summary()
        return jsonify(summary), 200
    
    except Exception as e:
        logger.error(f"Error fetching market summary: {e}")
        return jsonify({'error': str(e)}), 500


# ============================================================================
# Correlation & Heat Map API Endpoints (Feature #4)
# ============================================================================

@app.route('/api/correlation/matrix', methods=['GET'])
@require_api_auth
def get_correlation_matrix():
    """Get portfolio correlation matrix"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Correlation analysis not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            logger.warning("Correlation matrix requested without authentication")
            return jsonify({'error': 'Authentication required'}), 401
        
        period = request.args.get('period', '3mo')
        account_id = request.args.get('account_id', type=int)
        logger.debug(f"Fetching correlation matrix for user {user_id}, period={period}, account_id={account_id}")
        result = correlation_analyzer.get_portfolio_correlation_matrix(user_id, period, account_id=account_id)
        
        if 'error' in result:
            logger.info(f"Correlation matrix error for user {user_id}: {result['error']}")
            result.setdefault('empty', True)
            result.setdefault('message', result['error'])
            return jsonify(result), 200
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error fetching correlation matrix: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'Correlation analysis temporarily unavailable'}), 200

@app.route('/api/correlation/diversification', methods=['GET'])
@require_api_auth
def get_diversification():
    """Get portfolio diversification metrics"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Diversification analysis not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            logger.warning("Diversification metrics requested without authentication")
            return jsonify({'error': 'Authentication required'}), 401
        
        account_id = request.args.get('account_id', type=int)
        logger.debug(f"Fetching diversification metrics for user {user_id}, account_id={account_id}")
        result = correlation_analyzer.get_diversification_metrics(user_id, account_id=account_id)
        
        if 'error' in result:
            logger.info(f"Diversification metrics error for user {user_id}: {result['error']}")
            result.setdefault('empty', True)
            result.setdefault('message', result['error'])
            return jsonify(result), 200
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error fetching diversification metrics: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'Diversification analysis temporarily unavailable'}), 200

@app.route('/api/correlation/ai-read', methods=['GET'])
@require_api_auth
@require_ai_permission
def get_correlation_ai_read():
    """Plain-English AI read of the diversification metrics.

    Claude (Anthropic API) is the primary engine; falls back to the local LLM
    (Ollama/RKLLM) when Claude is unavailable (no key / package / API error).
    """
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Not available'}), 503
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401

        account_id = request.args.get('account_id', type=int)
        metrics = correlation_analyzer.get_diversification_metrics(user_id, account_id=account_id)
        if 'error' in metrics:
            return jsonify({'empty': True, 'message': metrics.get('message', metrics['error'])}), 200

        label = 'all accounts'
        if account_id:
            acc = PortfolioAccount.query.filter_by(id=account_id, user_id=user_id).first()
            if acc:
                label = acc.name

        system = claude_analyzer.SYSTEM_PROMPT
        facts = claude_analyzer.format_facts(metrics, label)

        # 1) Claude (primary)
        read = claude_analyzer.read(system, facts)
        engine = 'claude' if read else None

        # 2) Local LLM (fallback)
        if not read:
            try:
                local_prompt = f"{system}\n\n{facts}\nWrite the 3-4 sentence read now."
                read = llm_analyzer._call_llm([{'role': 'user', 'content': local_prompt}], timeout=60)
                # Guard: never surface a raw/empty local-LLM envelope as if it were the read
                if read and (read.lstrip().startswith("{'") or "'choices'" in read or 'rkllm_chat' in read):
                    read = None
                engine = 'local' if read else None
            except Exception as e:
                logger.warning(f"Local LLM fallback failed for ai-read: {e}")

        if not read:
            return jsonify({'empty': True, 'message': 'AI read unavailable right now.'}), 200
        return jsonify({'read': read.strip(), 'engine': engine, 'account_label': label}), 200

    except Exception as e:
        logger.error(f"Error in correlation ai-read: {e}", exc_info=True)
        return jsonify({'error': str(e), 'empty': True, 'message': 'AI read temporarily unavailable'}), 200

@app.route('/api/correlation/time-series', methods=['GET'])
@require_api_auth
def get_correlation_time_series():
    """Get correlation over different time periods"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Correlation time series not available'}), 503
    
    try:
        symbols = request.args.get('symbols', '').split(',')
        if len(symbols) != 2:
            return jsonify({'error': 'Provide exactly 2 symbols separated by comma'}), 400
        
        result = correlation_analyzer.get_correlation_over_time(symbols)
        
        if 'error' in result:
            return jsonify(result), 400
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error fetching correlation time series: {e}")
        return jsonify({'error': str(e)}), 500


# ============================================================================
# Trade Journal & Analytics API Endpoints (Feature #5)
# ============================================================================

@app.route('/api/journal/history', methods=['GET'])
@require_api_auth
def get_journal_history():
    """Get trade history with summary metrics"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Trade journal not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            logger.warning("Journal history requested without authentication")
            return jsonify({'error': 'Authentication required'}), 401
        
        days = int(request.args.get('days', 90))
        logger.debug(f"Fetching trade history for user {user_id}, days={days}")
        result = trade_journal.get_trade_history(user_id, days)
        
        if 'error' in result:
            logger.info(f"Trade history error for user {user_id}: {result['error']}")
            # Return 200 for empty trades (not an error condition)
            if 'No trades found' in result['error'] or 'No transaction' in result['error']:
                return jsonify({
                    'error': result['error'],
                    'empty': True,
                    'message': 'Your trade history will appear here once you record trades',
                    'trades': []
                }), 200
            return jsonify(result), 400
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error fetching trade history: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/journal/performance', methods=['GET'])
@require_api_auth
def get_journal_performance():
    """Get trading performance analysis"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Trade journal not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            logger.warning("Journal performance requested without authentication")
            return jsonify({'error': 'Authentication required'}), 401
        
        days = int(request.args.get('days', 90))
        logger.debug(f"Fetching journal performance for user {user_id}, days={days}")
        result = trade_journal.analyze_performance(user_id, days)
        
        if 'error' in result:
            logger.info(f"Journal performance error for user {user_id}: {result['error']}")
            # Return 200 for empty trades (not an error condition)
            if 'No trades found' in result['error'] or 'No transaction' in result['error']:
                return jsonify({
                    'error': result['error'],
                    'empty': True,
                    'message': 'Record your trades to see performance analytics'
                }), 200
            return jsonify(result), 400
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error analyzing performance: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/journal/insights', methods=['GET'])
@require_api_auth
def get_journal_insights():
    """Get AI-powered trading insights"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Trade journal not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            logger.warning("Journal insights requested without authentication")
            return jsonify({'error': 'Authentication required'}), 401
        
        days = int(request.args.get('days', 90))
        logger.debug(f"Generating AI insights for user {user_id}, days={days}")
        result = trade_journal.get_ai_insights(user_id, days)
        
        if 'error' in result:
            logger.info(f"Journal insights error for user {user_id}: {result['error']}")
            # Return 200 for empty trades (not an error condition)
            if 'No trades found' in result['error'] or 'No transaction' in result['error']:
                return jsonify({
                    'error': result['error'],
                    'empty': True,
                    'message': 'Record your trades to get AI-powered insights'
                }), 200
            return jsonify(result), 400
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error generating AI insights: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/journal/note', methods=['POST'])
@require_api_auth
def save_trade_note():
    """Add or update note for a transaction"""
    if not PHASE4_ENABLED:
        return jsonify({'error': 'Trade journal not available'}), 503
    
    try:
        user_id = _get_current_user_id()
        if not user_id:
            return jsonify({'error': 'Authentication required'}), 401
        
        data = request.get_json()
        transaction_id = data.get('transaction_id')
        note = data.get('note', '')
        
        if not transaction_id:
            return jsonify({'error': 'transaction_id required'}), 400
        
        result = trade_journal.add_trade_note(transaction_id, user_id, note)
        
        if 'error' in result:
            return jsonify(result), 400
        
        return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error saving trade note: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/export', methods=['GET'])
@require_api_auth
def export_user_data():
    """Export current user's financial data as JSON or CSV."""
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Database not available'}), 503

    fmt = request.args.get('format', 'json').lower()
    if fmt not in ('json', 'csv'):
        return jsonify({'error': 'Invalid format. Use json or csv'}), 400

    user_id = _get_current_user_id()
    if not user_id:
        return jsonify({'error': 'Authentication required'}), 401

    from flask import make_response
    import csv
    import io as _io

    watchlist = [w.to_dict() for w in Watchlist.query.filter_by(user_id=user_id).all()]
    portfolio = [p.to_dict() for p in Portfolio.query.filter_by(user_id=user_id).all()]
    transactions = [t.to_dict() for t in Transaction.query.filter_by(user_id=user_id).all()]
    options = [o.to_dict() for o in OptionsPosition.query.filter_by(user_id=user_id).all()]
    alerts = [a.to_dict() for a in Alert.query.filter_by(user_id=user_id).all()]
    dividends = [d.to_dict() for d in Dividend.query.filter_by(user_id=user_id).all()]

    timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')

    if fmt == 'json':
        payload = {
            'exported_at': datetime.utcnow().isoformat(),
            'watchlist': watchlist,
            'portfolio': portfolio,
            'transactions': transactions,
            'options_positions': options,
            'alerts': alerts,
            'dividends': dividends,
        }
        resp = make_response(json.dumps(payload, indent=2))
        resp.headers['Content-Type'] = 'application/json'
        resp.headers['Content-Disposition'] = f'attachment; filename=tradertools_export_{timestamp}.json'
        return resp

    # CSV: one sheet per section, separated by blank lines
    buf = _io.StringIO()
    writer = csv.writer(buf)

    sections = [
        ('Watchlist', watchlist),
        ('Portfolio', portfolio),
        ('Transactions', transactions),
        ('Options Positions', options),
        ('Alerts', alerts),
        ('Dividends', dividends),
    ]

    for name, rows in sections:
        writer.writerow([f'=== {name} ==='])
        if rows:
            writer.writerow(list(rows[0].keys()))
            for row in rows:
                writer.writerow(list(row.values()))
        else:
            writer.writerow(['No data'])
        writer.writerow([])

    resp = make_response(buf.getvalue())
    resp.headers['Content-Type'] = 'text/csv'
    resp.headers['Content-Disposition'] = f'attachment; filename=tradertools_export_{timestamp}.csv'
    return resp


@app.route('/api/import', methods=['POST'])
@require_api_auth
def import_user_data():
    """Restore data from an /api/export JSON dump for the current user.

    De-duplicates every section by natural keys, so re-importing the same file
    never creates duplicate records (existing rows are skipped, never clobbered).
    Returns per-section imported/skipped counts.
    """
    if not PHASE2_ENABLED:
        return jsonify({'error': 'Database not available'}), 503
    user_id = _get_current_user_id()
    if not user_id:
        return jsonify({'error': 'Authentication required'}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Expected a JSON export body'}), 400

    from datetime import datetime as _dt

    def _pdt(v):
        if not v:
            return None
        try:
            return _dt.fromisoformat(str(v).replace('Z', '+00:00'))
        except Exception:
            return None

    def _pdate(v):
        if not v:
            return None
        try:
            return _dt.fromisoformat(str(v)[:10]).date()
        except Exception:
            return None

    acct_by_name = {a.name: a.id for a in PortfolioAccount.query.filter_by(user_id=user_id).all()}
    def _acct(row):
        return acct_by_name.get(row.get('account_name')) if row.get('account_name') else None

    result = {}
    try:
        # Watchlist — unique (user_id, symbol)
        imp = skip = 0
        seen = {w.symbol.upper() for w in Watchlist.query.filter_by(user_id=user_id).all()}
        for r in (data.get('watchlist') or []):
            sym = (r.get('symbol') or '').upper()
            if not sym or sym in seen:
                skip += 1; continue
            db.session.add(Watchlist(user_id=user_id, symbol=sym, notes=r.get('notes')))
            seen.add(sym); imp += 1
        result['watchlist'] = {'imported': imp, 'skipped': skip}

        # Portfolio — dedupe (symbol, asset_type)
        imp = skip = 0
        seen = {(p.symbol.upper(), p.asset_type) for p in Portfolio.query.filter_by(user_id=user_id).all()}
        for r in (data.get('portfolio') or []):
            sym = (r.get('symbol') or '').upper(); at = r.get('asset_type') or 'stock'
            if not sym or (sym, at) in seen:
                skip += 1; continue
            db.session.add(Portfolio(
                user_id=user_id, symbol=sym, asset_type=at,
                quantity=r.get('quantity') or 0, average_cost=r.get('average_cost') or 0,
                current_price=r.get('current_price'), purchase_date=_pdt(r.get('purchase_date')) or _dt.utcnow(),
                account_id=_acct(r),
                intent=r.get('intent') if r.get('intent') in ('core', 'lottery', 'signal') else None,
                ipo_lock_until=_pdate(r.get('ipo_lock_until'))))
            seen.add((sym, at)); imp += 1
        result['portfolio'] = {'imported': imp, 'skipped': skip}

        # Transactions — dedupe (symbol, type, qty, price, date)
        imp = skip = 0
        seen = {(t.symbol.upper(), t.transaction_type, float(t.quantity), float(t.price),
                 t.transaction_date.isoformat() if t.transaction_date else None)
                for t in Transaction.query.filter_by(user_id=user_id).all()}
        for r in (data.get('transactions') or []):
            sym = (r.get('symbol') or '').upper(); d = _pdt(r.get('transaction_date'))
            key = (sym, r.get('transaction_type'), float(r.get('quantity') or 0),
                   float(r.get('price') or 0), d.isoformat() if d else None)
            if not sym or key in seen:
                skip += 1; continue
            db.session.add(Transaction(
                user_id=user_id, symbol=sym, asset_type=r.get('asset_type') or 'stock',
                transaction_type=r.get('transaction_type'), quantity=r.get('quantity') or 0,
                price=r.get('price') or 0, commission=r.get('commission') or 0,
                transaction_date=d or _dt.utcnow(), notes=r.get('notes'), account_id=_acct(r)))
            seen.add(key); imp += 1
        result['transactions'] = {'imported': imp, 'skipped': skip}

        # Options — dedupe (underlying, type, strike, expiration)
        imp = skip = 0
        seen = {(o.underlying_symbol.upper(), o.option_type, float(o.strike_price),
                 o.expiration_date.isoformat() if o.expiration_date else None)
                for o in OptionsPosition.query.filter_by(user_id=user_id).all()}
        for r in (data.get('options_positions') or []):
            us = (r.get('underlying_symbol') or '').upper(); ed = _pdate(r.get('expiration_date'))
            key = (us, r.get('option_type'), float(r.get('strike_price') or 0), ed.isoformat() if ed else None)
            if not us or key in seen:
                skip += 1; continue
            db.session.add(OptionsPosition(
                user_id=user_id, underlying_symbol=us, option_type=r.get('option_type'),
                strike_price=r.get('strike_price') or 0, expiration_date=ed,
                quantity=r.get('quantity') or 0, premium_paid=r.get('premium_paid') or 0,
                current_premium=r.get('current_premium'), status=r.get('status') or 'open'))
            seen.add(key); imp += 1
        result['options_positions'] = {'imported': imp, 'skipped': skip}

        # Alerts — dedupe (symbol, alert_type, condition, target_price)
        imp = skip = 0
        seen = {(a.symbol.upper(), a.alert_type, a.condition, float(a.target_price) if a.target_price else None)
                for a in Alert.query.filter_by(user_id=user_id).all()}
        for r in (data.get('alerts') or []):
            sym = (r.get('symbol') or '').upper(); tp = r.get('target_price') or r.get('targetPrice')
            key = (sym, r.get('alert_type') or r.get('type'), r.get('condition'), float(tp) if tp else None)
            if not sym or key in seen:
                skip += 1; continue
            db.session.add(Alert(
                user_id=user_id, symbol=sym, alert_type=r.get('alert_type') or r.get('type') or 'price',
                condition=r.get('condition'), target_price=tp, priority=r.get('priority') or 'medium',
                message=r.get('message'), enabled=r.get('enabled', True)))
            seen.add(key); imp += 1
        result['alerts'] = {'imported': imp, 'skipped': skip}

        # Dividends — dedupe (symbol, ex_date, total_amount)
        imp = skip = 0
        seen = {(d.symbol.upper(), d.ex_date.isoformat() if d.ex_date else None, float(d.total_amount))
                for d in Dividend.query.filter_by(user_id=user_id).all()}
        for r in (data.get('dividends') or []):
            sym = (r.get('symbol') or '').upper(); ex = _pdate(r.get('ex_date'))
            key = (sym, ex.isoformat() if ex else None, float(r.get('total_amount') or 0))
            if not sym or key in seen:
                skip += 1; continue
            db.session.add(Dividend(
                user_id=user_id, symbol=sym, amount_per_share=r.get('amount_per_share') or 0,
                shares=r.get('shares') or 0, total_amount=r.get('total_amount') or 0,
                ex_date=ex, pay_date=_pdate(r.get('pay_date')),
                reinvested=r.get('reinvested', False),
                income_type=(r.get('income_type') or 'dividend'),
                qualified=r.get('qualified', (r.get('income_type') or 'dividend') == 'dividend'),
                notes=r.get('notes'), account_id=_acct(r)))
            seen.add(key); imp += 1
        result['dividends'] = {'imported': imp, 'skipped': skip}

        db.session.commit()
        total_imp = sum(v['imported'] for v in result.values())
        total_skip = sum(v['skipped'] for v in result.values())
        return jsonify({
            'message': f'Restore complete: {total_imp} record(s) imported, {total_skip} duplicate(s) skipped',
            'sections': result
        })
    except Exception as e:
        db.session.rollback()
        logger.error(f"Import failed: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.errorhandler(500)
def handle_500(e):
    """Clear stale sessions and redirect on internal server errors"""
    try:
        session.clear()
        if db:
            db.session.rollback()
    except Exception:
        pass
    return redirect(url_for('login') if PHASE2_ENABLED else url_for('index'))


@app.errorhandler(Exception)
def handle_unhandled_exception(e):
    """Catch-all for unhandled exceptions to avoid raw 500 pages"""
    logger.error(f"Unhandled exception: {e}", exc_info=True)
    try:
        session.clear()
        if db:
            db.session.rollback()
    except Exception:
        pass
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    return redirect(url_for('login') if PHASE2_ENABLED else url_for('index'))


# Seed built-in permission groups at import time (runs under gunicorn too, not just
# __main__). Idempotent — skips if any group already exists.
if PHASE2_ENABLED:
    try:
        with app.app_context():
            _seed_default_groups()
    except Exception as _seed_err:
        logger.warning(f"Default-group seed skipped: {_seed_err}")


if __name__ == '__main__':
    print("="*70)
    print("🚀 Financial Chart Analyzer with Local LLM")
    print("="*70)
    print(f"📊 Main Dashboard: http://localhost:{app.config['FLASK_PORT']}")
    print(f"💼 Portfolio: http://localhost:{app.config['FLASK_PORT']}/portfolio")
    print(f"🎯 Copy Trading: http://localhost:{app.config['FLASK_PORT']}/copytrading")
    print(f"🤖 LLM Model: {app.config['OLLAMA_MODEL']}")
    
    if PHASE2_ENABLED:
        print("="*70)
        print("✅ PHASE 2 FEATURES ENABLED")
        print("="*70)
        print("🔐 Authentication: Google OAuth")
        print("💾 Database: SQLite (local)")
        print("📈 Portfolio Tracking: Enabled")
        print("🧠 ML Patterns: Enabled")
    
    if PHASE3_ENABLED:
        print("="*70)
        print("✅ PHASE 3 FEATURES ENABLED")
        print("="*70)
        print("📊 Options Analysis with Greeks")
        print("⏰ Trading Time Intelligence")
        print("💭 Multi-Source Sentiment Analysis")
        print("⚠️  Advanced Risk Assessment")
    
    if PHASE4_ENABLED:
        print("="*70)
        print("✅ PHASE 4 FEATURES ENABLED")
        print("="*70)
        print("📈 Portfolio Analytics & P&L Tracking")
        print("🔔 Smart Alerts System")
        print("📉 VIX & Volatility Monitoring")
        print("💰 Position-Specific Recommendations")
    
    if not PHASE2_ENABLED:
        print("="*70)
        print("ℹ️  PHASE 1 MODE (No Authentication)")
        print("="*70)
        print("   Run 'install_phase2.bat' to enable Phase 2 features")
    elif PHASE2_ENABLED and not PHASE3_ENABLED:
        print("")
        print("⚠️  Phase 3 not enabled - run 'install_phase3.bat'")
    elif PHASE3_ENABLED and not PHASE4_ENABLED:
        print("")
        print("⚠️  Phase 4 not enabled - modules may not be installed")
    else:
        print("")
        print("✅ ALL FEATURES ENABLED - Full Trading Intelligence Platform")
    
    if PHASE2_ENABLED and not os.path.exists('.env'):
        print("")
        print("⚠️  SETUP REQUIRED:")
        print("   1. Create .env file with Google OAuth credentials")
        print("   2. See PHASE2_SETUP.md for instructions")
    
    print("="*70)
    
    app.run(
        host='0.0.0.0',
        port=app.config['FLASK_PORT'],
        debug=app.config['FLASK_DEBUG']
    )
