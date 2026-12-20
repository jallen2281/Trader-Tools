"""
Database Models for Financial Analysis System
Phase 2: SQLAlchemy ORM Models
"""

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, date, timedelta
from sqlalchemy import JSON


def _last_day_of_month(y, m):
    """Day number of the last day in that month, without importing calendar."""
    nxt = date(y + (m // 12), m % 12 + 1, 1)
    return (nxt - timedelta(days=1)).day


# A payday that lands on a weekend is not paid on the weekend. Payroll either pulls it
# forward to the Friday or pushes it to the Monday, and which one is an employer's policy,
# not something that can be inferred from the date.
WEEKEND_RULES = ('none', 'before', 'after')


def _roll_off_weekend(d, rule):
    """Move a date off Saturday/Sunday per the employer's rule.

    Applied to the date that is REPORTED, never to the date the schedule steps from.
    Rolling the anchor itself would compound: pay the 25th on Friday the 23rd, step a
    fortnight from the 23rd, and the schedule walks away from the 10th and 25th it is
    supposed to be anchored to.
    """
    if rule == 'before':
        while d.weekday() >= 5:
            d -= timedelta(days=1)
    elif rule == 'after':
        while d.weekday() >= 5:
            d += timedelta(days=1)
    return d


def _add_one_month(d):
    """d + 1 calendar month, clamping the day to the target month's length."""
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    # days in target month
    nm_y, nm_m = (y + 1, 1) if m == 12 else (y, m + 1)
    last_day = (date(nm_y, nm_m, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last_day))


def _month_add(y, m, n):
    """(year, month) advanced by n whole months."""
    t = (y * 12 + m - 1) + n
    return t // 12, t % 12 + 1


def _on_day(y, m, day):
    """date(y, m, day), with the day clamped to that month's length.

    Clamping belongs here, applied once per month from the day the bill is really due,
    rather than to the result of the previous step -- see RecurringBill._step, where
    carrying a clamped day forward walked a bill's due date earlier for good.
    """
    return date(y, m, min(int(day), _last_day_of_month(y, m)))

db = SQLAlchemy()

class User(UserMixin, db.Model):
    """User account model"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    google_id = db.Column(db.String(255), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255))
    picture_url = db.Column(db.Text)
    role = db.Column(db.String(20), default='user', index=True)  # user, moderator, admin
    is_active = db.Column(db.Boolean, default=True)
    bio = db.Column(db.Text)
    copy_trading_enabled = db.Column(db.Boolean, default=False)
    # How often (seconds) the monitor checks this user's alerts. Floor is gated
    # by tier/role at set-time; the monitor just honors whatever is stored.
    alert_check_interval = db.Column(db.Integer, default=900)
    # How often (seconds) the watchlist auto-refreshes prices. Also tier-gated.
    watchlist_refresh_interval = db.Column(db.Integer, default=60)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    last_active = db.Column(db.DateTime)
    preferences = db.Column(JSON, default={})
    # Soft-delete: when set, the account is deleted — login is blocked and PII is
    # scrubbed, but rows are retained (anonymized) until an admin hard-purges.
    deleted_at = db.Column(db.DateTime, index=True)
    deleted_by = db.Column(db.Integer)  # admin user id, or the user's own id for self-serve

    # Privacy-policy consent. `privacy_consent_version` stores the policy version the user
    # actually accepted, not a boolean — bumping PRIVACY_POLICY_VERSION in app.py therefore
    # re-prompts everyone on their next request instead of silently grandfathering them in.
    privacy_consent_at = db.Column(db.DateTime)
    privacy_consent_version = db.Column(db.String(20))

    # Relationships
    # NOTE: lazy='select' (not selectin) is deliberate — verify_session_token loads a
    # User on every authed request and does NOT need groups; eager-loading them here
    # added an extra query to the hot auth path and measurably raised transient 401s.
    # Groups load lazily only when actually accessed (to_dict / permission checks).
    groups = db.relationship('Group', secondary='user_groups', back_populates='members', lazy='select')
    watchlist = db.relationship('Watchlist', backref='user', lazy=True, cascade='all, delete-orphan')
    alerts = db.relationship('Alert', backref='user', lazy=True, cascade='all, delete-orphan')
    portfolio = db.relationship('Portfolio', backref='user', lazy=True, cascade='all, delete-orphan')
    portfolio_accounts = db.relationship('PortfolioAccount', backref='user', lazy=True, cascade='all, delete-orphan')
    transactions = db.relationship('Transaction', backref='user', lazy=True, cascade='all, delete-orphan')
    options_positions = db.relationship('OptionsPosition', backref='user', lazy=True, cascade='all, delete-orphan')
    analysis_history = db.relationship('AnalysisHistory', backref='user', lazy=True, cascade='all, delete-orphan')
    sessions = db.relationship('UserSession', backref='user', lazy=True, cascade='all, delete-orphan')
    portfolio_snapshots = db.relationship('PortfolioSnapshot', backref='user', lazy=True, cascade='all, delete-orphan')  # Phase 4
    dividends = db.relationship('Dividend', backref='user', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'email': self.email,
            'name': self.name,
            'picture_url': self.picture_url,
            'role': self.role or 'user',
            'is_active': self.is_active if self.is_active is not None else True,
            'bio': self.bio,
            'copy_trading_enabled': self.copy_trading_enabled or False,
            'alert_check_interval': self.alert_check_interval or 900,
            'watchlist_refresh_interval': self.watchlist_refresh_interval or 60,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_login': self.last_login.isoformat() if self.last_login else None,
            'last_active': self.last_active.isoformat() if self.last_active else None,
            'deleted_at': self.deleted_at.isoformat() if self.deleted_at else None,
            'groups': [{'id': g.id, 'name': g.name} for g in (self.groups or [])],
        }

    def is_admin(self):
        return self.role == 'admin'

    def is_moderator(self):
        return self.role in ('admin', 'moderator')

    def is_deleted(self):
        return self.deleted_at is not None

    def group_permissions(self):
        """Union of permission keys granted by this user's groups (excludes admin bypass)."""
        perms = set()
        for g in (self.groups or []):
            perms.update(g.permissions or [])
        return perms

    def __repr__(self):
        return f'<User {self.email}>'

class Watchlist(db.Model):
    """User's watchlist stocks"""
    __tablename__ = 'watchlist'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    added_at = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text)
    
    __table_args__ = (
        db.UniqueConstraint('user_id', 'symbol', name='unique_user_symbol'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'added_at': self.added_at.isoformat() if self.added_at else None,
            'notes': self.notes
        }

class Alert(db.Model):
    """Smart alerts for portfolio monitoring (Phase 4)"""
    __tablename__ = 'alerts'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    
    # Phase 4: Enhanced alert types
    alert_type = db.Column(db.String(50), nullable=False)  # 'price', 'technical', 'sentiment', 'risk', 'greeks', 'pnl'
    
    # Price alerts (legacy)
    target_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    current_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    
    # Phase 4: Smart alert conditions
    condition = db.Column(db.String(200))  # "rsi < 30", "sentiment == 'Very Bearish'", "pnl_pct > 20"
    condition_params = db.Column(JSON)  # Structured condition data
    
    # Alert status
    triggered = db.Column(db.Boolean, default=False)
    triggered_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='active')  # 'active', 'triggered', 'dismissed', 'expired'
    
    # Alert metadata
    priority = db.Column(db.String(20), default='medium')  # 'low', 'medium', 'high', 'critical'
    message = db.Column(db.Text)  # Alert message when triggered
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    enabled = db.Column(db.Boolean, default=True)
    
    # Portfolio position reference (optional)
    portfolio_id = db.Column(db.Integer, db.ForeignKey('portfolio.id'))
    options_position_id = db.Column(db.Integer, db.ForeignKey('options_positions.id'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'alert_type': self.alert_type,
            'condition': self.condition,
            'condition_params': self.condition_params,
            'priority': self.priority,
            'status': self.status,
            'triggered': self.triggered,
            'triggered_at': self.triggered_at.isoformat() if self.triggered_at else None,
            'message': self.message,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'enabled': self.enabled,
            # Legacy fields
            'type': self.alert_type,
            'target_price': float(self.target_price) if self.target_price else None,
            'targetPrice': float(self.target_price) if self.target_price else None,
            'currentPrice': float(self.current_price) if self.current_price else None
        }

class PortfolioAccount(db.Model):
    """Portfolio account for grouping holdings (e.g., different brokerage accounts)"""
    __tablename__ = 'portfolio_accounts'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    investment_style = db.Column(db.String(30), default='moderate')  # 'aggressive', 'moderate', 'conservative', 'balanced'
    description = db.Column(db.Text)
    cash_balance = db.Column(db.Numeric(15, 2, asdecimal=False), default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    holdings = db.relationship('Portfolio', backref='account', lazy=True)
    
    __table_args__ = (
        db.UniqueConstraint('user_id', 'name', name='unique_user_account_name'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'investment_style': self.investment_style,
            'description': self.description,
            'cash_balance': float(self.cash_balance) if self.cash_balance else 0,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'holdings_count': len(self.holdings) if self.holdings else 0
        }

class Portfolio(db.Model):
    """User's portfolio holdings"""
    __tablename__ = 'portfolio'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('portfolio_accounts.id'), nullable=True, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    asset_type = db.Column(db.String(20), nullable=False)  # 'stock', 'option', 'etf'
    # 8 decimals because crypto needs them: at 6, a 0.0000015 BTC network fee
    # rounds to nothing and the position silently drifts. Price carries 8 too -
    # a unit price derived from a transfer total is rarely round, and 10,4 also
    # capped a single unit at $999,999.
    quantity = db.Column(db.Numeric(20, 8, asdecimal=False), nullable=False)
    average_cost = db.Column(db.Numeric(18, 8, asdecimal=False), nullable=False)
    current_price = db.Column(db.Numeric(18, 8, asdecimal=False))
    purchase_date = db.Column(db.DateTime, default=datetime.utcnow)
    last_updated = db.Column(db.DateTime, default=datetime.utcnow)
    # Position context (Phase 4b): so the recommendation engine doesn't mis-flag
    # a deliberate lottery bet or an IPO-restricted hold.
    intent = db.Column(db.String(20))       # 'core' | 'lottery' | 'signal' | None
    ipo_lock_until = db.Column(db.Date)     # if set and in the future, can't be sold yet
    # Per-position take-profit / stop-loss targets, as % of average cost. When
    # set, they override the engine's default TP/SL rules for this holding.
    take_profit_pct = db.Column(db.Numeric(6, 2, asdecimal=False))   # e.g. 50 -> +50% from cost
    stop_loss_pct = db.Column(db.Numeric(6, 2, asdecimal=False))     # e.g. 10 -> -10% from cost

    __table_args__ = (
        db.UniqueConstraint('user_id', 'symbol', 'asset_type', 'account_id', name='unique_user_position'),
    )
    
    def to_dict(self):
        quantity = float(self.quantity)
        avg_cost = float(self.average_cost)
        current = float(self.current_price) if self.current_price else avg_cost
        
        cost_basis = quantity * avg_cost
        market_value = quantity * current
        gain_loss = market_value - cost_basis
        gain_loss_pct = (gain_loss / cost_basis * 100) if cost_basis != 0 else 0
        
        return {
            'id': self.id,
            'symbol': self.symbol,
            'asset_type': self.asset_type,
            'quantity': quantity,
            'average_cost': avg_cost,
            'current_price': current,
            'cost_basis': round(cost_basis, 2),
            'market_value': round(market_value, 2),
            'gain_loss': round(gain_loss, 2),
            'gain_loss_pct': round(gain_loss_pct, 2),
            'purchase_date': self.purchase_date.isoformat() if self.purchase_date else None,
            'last_updated': self.last_updated.isoformat() if self.last_updated else None,
            'account_id': self.account_id,
            'account_name': self.account.name if self.account else None,
            'intent': self.intent,
            'ipo_lock_until': self.ipo_lock_until.isoformat() if self.ipo_lock_until else None,
            'take_profit_pct': float(self.take_profit_pct) if self.take_profit_pct is not None else None,
            'stop_loss_pct': float(self.stop_loss_pct) if self.stop_loss_pct is not None else None
        }

class Transaction(db.Model):
    """Transaction history for cost basis tracking"""
    __tablename__ = 'transactions'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('portfolio_accounts.id'), nullable=True, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    asset_type = db.Column(db.String(20), nullable=False)  # 'stock', 'option', 'etf'
    # 'buy' | 'sell' | 'transfer_out' | 'transfer_in' | 'fee'
    # transfer_out/in move a position between accounts without touching cash;
    # 'fee' is a disposal of the asset itself, as a crypto network fee is.
    transaction_type = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Numeric(20, 8, asdecimal=False), nullable=False)
    price = db.Column(db.Numeric(18, 8, asdecimal=False), nullable=False)
    commission = db.Column(db.Numeric(10, 2, asdecimal=False), default=0)
    transaction_date = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    notes = db.Column(db.Text)
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'asset_type': self.asset_type,
            'transaction_type': self.transaction_type,
            'quantity': float(self.quantity),
            'price': float(self.price),
            'commission': float(self.commission),
            'total': float(self.quantity * self.price + self.commission),
            'transaction_date': self.transaction_date.isoformat() if self.transaction_date else None,
            'account_id': self.account_id,
            'notes': self.notes
        }

class OptionsPosition(db.Model):
    """Options positions tracking"""
    __tablename__ = 'options_positions'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    underlying_symbol = db.Column(db.String(10), nullable=False, index=True)
    option_type = db.Column(db.String(10), nullable=False)  # 'call' or 'put'
    strike_price = db.Column(db.Numeric(10, 2, asdecimal=False), nullable=False)
    expiration_date = db.Column(db.Date, nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False)
    premium_paid = db.Column(db.Numeric(10, 4, asdecimal=False), nullable=False)
    current_premium = db.Column(db.Numeric(10, 4, asdecimal=False))
    purchase_date = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='open')  # 'open', 'closed', 'exercised', 'expired'
    
    def to_dict(self):
        premium_paid = float(self.premium_paid)
        current = float(self.current_premium) if self.current_premium else premium_paid
        
        cost_basis = self.quantity * premium_paid * 100  # Options are per 100 shares
        market_value = self.quantity * current * 100
        gain_loss = market_value - cost_basis
        gain_loss_pct = (gain_loss / cost_basis * 100) if cost_basis != 0 else 0
        
        return {
            'id': self.id,
            'underlying_symbol': self.underlying_symbol,
            'option_type': self.option_type,
            'strike_price': float(self.strike_price),
            'expiration_date': self.expiration_date.isoformat() if self.expiration_date else None,
            'quantity': self.quantity,
            'premium_paid': premium_paid,
            'current_premium': current,
            'cost_basis': round(cost_basis, 2),
            'market_value': round(market_value, 2),
            'gain_loss': round(gain_loss, 2),
            'gain_loss_pct': round(gain_loss_pct, 2),
            'purchase_date': self.purchase_date.isoformat() if self.purchase_date else None,
            'status': self.status
        }

class AnalysisHistory(db.Model):
    """AI analysis history"""
    __tablename__ = 'analysis_history'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    period = db.Column(db.String(10), nullable=False)
    chart_type = db.Column(db.String(20), nullable=False)
    analysis_text = db.Column(db.Text)
    chart_path = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'period': self.period,
            'chart_type': self.chart_type,
            'analysis_text': self.analysis_text,
            'chart_path': self.chart_path,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class MLPattern(db.Model):
    """ML detected patterns"""
    __tablename__ = 'ml_patterns'
    
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    pattern_type = db.Column(db.String(50), nullable=False, index=True)
    confidence = db.Column(db.Numeric(5, 4, asdecimal=False), nullable=False)
    prediction = db.Column(db.String(20), nullable=False)  # 'bullish', 'bearish', 'neutral'
    time_horizon = db.Column(db.String(20))
    detected_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    pattern_data = db.Column(JSON)
    price_at_detection = db.Column(db.Numeric(10, 4, asdecimal=False))
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'pattern_type': self.pattern_type,
            'confidence': float(self.confidence),
            'prediction': self.prediction,
            'time_horizon': self.time_horizon,
            'detected_at': self.detected_at.isoformat() if self.detected_at else None,
            'pattern_data': self.pattern_data,
            'price_at_detection': float(self.price_at_detection) if self.price_at_detection else None
        }

class MLPrediction(db.Model):
    """ML predictions tracking"""
    __tablename__ = 'ml_predictions'
    
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    prediction_type = db.Column(db.String(50), nullable=False)
    predicted_direction = db.Column(db.String(20), nullable=False)  # 'up', 'down', 'sideways'
    predicted_price = db.Column(db.Numeric(10, 4, asdecimal=False))
    confidence = db.Column(db.Numeric(5, 4, asdecimal=False), nullable=False)
    time_horizon = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    target_date = db.Column(db.DateTime, index=True)
    actual_price = db.Column(db.Numeric(10, 4, asdecimal=False))
    actual_direction = db.Column(db.String(20))
    accuracy_score = db.Column(db.Numeric(5, 4, asdecimal=False))
    model_version = db.Column(db.String(50))
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'prediction_type': self.prediction_type,
            'predicted_direction': self.predicted_direction,
            'predicted_price': float(self.predicted_price) if self.predicted_price else None,
            'confidence': float(self.confidence),
            'time_horizon': self.time_horizon,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'target_date': self.target_date.isoformat() if self.target_date else None,
            'actual_price': float(self.actual_price) if self.actual_price else None,
            'actual_direction': self.actual_direction,
            'accuracy_score': float(self.accuracy_score) if self.accuracy_score else None,
            'model_version': self.model_version
        }

class MonitoringLog(db.Model):
    """System monitoring log"""
    __tablename__ = 'monitoring_log'
    
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    check_type = db.Column(db.String(50), nullable=False)
    result = db.Column(JSON)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'check_type': self.check_type,
            'result': self.result,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class UserSession(db.Model):
    """User authentication sessions"""
    __tablename__ = 'user_sessions'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    session_token = db.Column(db.String(255), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_activity = db.Column(db.DateTime, default=datetime.utcnow)
    
    def is_expired(self):
        return datetime.utcnow() > self.expires_at

class MarketCondition(db.Model):
    """Market conditions and volatility indices (Phase 4)"""
    __tablename__ = 'market_conditions'
    
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    # Volatility Indices
    vix = db.Column(db.Numeric(10, 2, asdecimal=False))  # S&P 500 volatility (^VIX)
    vxn = db.Column(db.Numeric(10, 2, asdecimal=False))  # Nasdaq 100 volatility (^VXN)
    rvx = db.Column(db.Numeric(10, 2, asdecimal=False))  # Russell 2000 volatility (^RVX)
    vix_change = db.Column(db.Numeric(10, 2, asdecimal=False))  # Today's VIX change
    vix_percentile = db.Column(db.Numeric(5, 2, asdecimal=False))  # Historical percentile (0-100)
    
    # Market Sentiment
    market_sentiment = db.Column(db.String(20))  # 'fear', 'greed', 'neutral', 'extreme_fear', 'extreme_greed'
    fear_greed_index = db.Column(db.Integer)  # 0-100
    volatility_regime = db.Column(db.String(20))  # 'low', 'normal', 'elevated', 'high', 'extreme'
    
    # Major Indices
    spx_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    spx_change = db.Column(db.Numeric(10, 2, asdecimal=False))
    spx_change_pct = db.Column(db.Numeric(5, 2, asdecimal=False))
    ndx_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    ndx_change = db.Column(db.Numeric(10, 2, asdecimal=False))
    ndx_change_pct = db.Column(db.Numeric(5, 2, asdecimal=False))
    
    # VIX Term Structure
    vix_futures_contango = db.Column(db.Boolean)  # True if contango, False if backwardation
    
    def to_dict(self):
        return {
            'id': self.id,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None,
            'vix': float(self.vix) if self.vix else None,
            'vxn': float(self.vxn) if self.vxn else None,
            'rvx': float(self.rvx) if self.rvx else None,
            'vix_change': float(self.vix_change) if self.vix_change else None,
            'vix_percentile': float(self.vix_percentile) if self.vix_percentile else None,
            'market_sentiment': self.market_sentiment,
            'fear_greed_index': self.fear_greed_index,
            'volatility_regime': self.volatility_regime,
            'spx_price': float(self.spx_price) if self.spx_price else None,
            'spx_change': float(self.spx_change) if self.spx_change else None,
            'spx_change_pct': float(self.spx_change_pct) if self.spx_change_pct else None,
            'ndx_price': float(self.ndx_price) if self.ndx_price else None,
            'ndx_change': float(self.ndx_change) if self.ndx_change else None,
            'ndx_change_pct': float(self.ndx_change_pct) if self.ndx_change_pct else None,
            'vix_futures_contango': self.vix_futures_contango
        }

class PortfolioSnapshot(db.Model):
    """Historical portfolio value snapshots (Phase 4)"""
    __tablename__ = 'portfolio_snapshots'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    # Portfolio values
    total_value = db.Column(db.Numeric(15, 2, asdecimal=False), nullable=False)
    total_cost_basis = db.Column(db.Numeric(15, 2, asdecimal=False), nullable=False)
    total_pnl = db.Column(db.Numeric(15, 2, asdecimal=False), nullable=False)
    total_pnl_pct = db.Column(db.Numeric(10, 4, asdecimal=False), nullable=False)
    
    # Daily changes
    daily_change = db.Column(db.Numeric(15, 2, asdecimal=False))
    daily_change_pct = db.Column(db.Numeric(10, 4, asdecimal=False))
    
    # Allocation breakdown
    stock_value = db.Column(db.Numeric(15, 2, asdecimal=False))
    options_value = db.Column(db.Numeric(15, 2, asdecimal=False))
    cash_value = db.Column(db.Numeric(15, 2, asdecimal=False))
    
    # Risk metrics
    portfolio_beta = db.Column(db.Numeric(10, 4, asdecimal=False))
    portfolio_var = db.Column(db.Numeric(15, 2, asdecimal=False))
    portfolio_sharpe = db.Column(db.Numeric(10, 4, asdecimal=False))
    
    # Market context
    spx_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    vix_level = db.Column(db.Numeric(10, 2, asdecimal=False))
    
    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None,
            'total_value': float(self.total_value),
            'total_cost_basis': float(self.total_cost_basis),
            'total_pnl': float(self.total_pnl),
            'total_pnl_pct': float(self.total_pnl_pct),
            'daily_change': float(self.daily_change) if self.daily_change else None,
            'daily_change_pct': float(self.daily_change_pct) if self.daily_change_pct else None,
            'stock_value': float(self.stock_value) if self.stock_value else None,
            'options_value': float(self.options_value) if self.options_value else None,
            'cash_value': float(self.cash_value) if self.cash_value else None,
            'portfolio_beta': float(self.portfolio_beta) if self.portfolio_beta else None,
            'portfolio_var': float(self.portfolio_var) if self.portfolio_var else None,
            'portfolio_sharpe': float(self.portfolio_sharpe) if self.portfolio_sharpe else None,
            'spx_price': float(self.spx_price) if self.spx_price else None,
            'vix_level': float(self.vix_level) if self.vix_level else None
        }

class AlertSuggestion(db.Model):
    """AI-generated alert suggestions (Phase 5)"""
    __tablename__ = 'alert_suggestions'
    
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    type = db.Column(db.String(50), nullable=False, index=True)  # 'pattern', 'resistance', 'volume', 'profit_taking', etc.
    message = db.Column(db.Text, nullable=False)
    trigger_price = db.Column(db.Numeric(10, 2, asdecimal=False))
    direction = db.Column(db.String(10))  # 'above', 'below', 'cross'
    priority = db.Column(db.Integer, default=2)  # 1-3, higher is more important
    reason = db.Column(db.Text)
    icon = db.Column(db.String(10), default='🔔')
    
    # Status tracking
    status = db.Column(db.String(20), default='pending', index=True)  # 'pending', 'accepted', 'dismissed'
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    actioned_at = db.Column(db.DateTime)
    
    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'type': self.type,
            'message': self.message,
            'trigger_price': float(self.trigger_price) if self.trigger_price else None,
            'direction': self.direction,
            'priority': self.priority,
            'reason': self.reason,
            'icon': self.icon,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'actioned_at': self.actioned_at.isoformat() if self.actioned_at else None
        }

class Notification(db.Model):
    """Durable feed of fired alerts / system messages so the user can always
    see what triggered and when (Phase 6)."""
    __tablename__ = 'notifications'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    alert_id = db.Column(db.Integer, db.ForeignKey('alerts.id', ondelete='SET NULL'), nullable=True)  # source alert, if any
    category = db.Column(db.String(20), default='alert', index=True)  # 'alert', 'system'
    symbol = db.Column(db.String(10), index=True)
    title = db.Column(db.String(200))
    message = db.Column(db.Text)
    priority = db.Column(db.String(20), default='medium')  # 'low','medium','high','critical'
    read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            'id': self.id,
            'alert_id': self.alert_id,
            'category': self.category,
            'symbol': self.symbol,
            'title': self.title,
            'message': self.message,
            'priority': self.priority,
            'read': self.read,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class Dividend(db.Model):
    """Dividend payments tracking"""
    __tablename__ = 'dividends'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('portfolio_accounts.id'), nullable=True, index=True)
    symbol = db.Column(db.String(10), nullable=False, index=True)
    amount_per_share = db.Column(db.Numeric(10, 4, asdecimal=False), nullable=False)
    shares = db.Column(db.Numeric(15, 6, asdecimal=False), nullable=False)
    total_amount = db.Column(db.Numeric(15, 2, asdecimal=False), nullable=False)
    ex_date = db.Column(db.Date, index=True)
    pay_date = db.Column(db.Date)
    recorded_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    reinvested = db.Column(db.Boolean, default=False)
    # Income category: dividend (regular/qualified) | special (special distribution)
    # | lending (share-lending income) | interest
    income_type = db.Column(db.String(20), default='dividend', index=True)
    # Qualified dividends are taxed at long-term rates (0/15/20%); everything
    # else (non-qualified dividends, special distributions, share-lending
    # substitute payments, interest) is ordinary income. Only regular dividends
    # can be qualified — the other income types are inherently ordinary.
    qualified = db.Column(db.Boolean, default=True)
    notes = db.Column(db.Text)

    def to_dict(self):
        return {
            'id': self.id,
            'symbol': self.symbol,
            'amount_per_share': float(self.amount_per_share),
            'shares': float(self.shares),
            'total_amount': float(self.total_amount),
            'ex_date': self.ex_date.isoformat() if self.ex_date else None,
            'pay_date': self.pay_date.isoformat() if self.pay_date else None,
            'recorded_at': self.recorded_at.isoformat() if self.recorded_at else None,
            'reinvested': self.reinvested,
            'income_type': self.income_type or 'dividend',
            'qualified': bool(self.qualified) if self.qualified is not None else True,
            'account_id': self.account_id,
            'notes': self.notes
        }


class PaperTrade(db.Model):
    """Simulated (paper) trades for risk-free strategy testing + expectancy."""
    __tablename__ = 'paper_trades'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    symbol = db.Column(db.String(20), nullable=False)
    strategy = db.Column(db.String(60), default='default', index=True)  # tag for grouping
    kind = db.Column(db.String(10), default='option')      # option | stock
    direction = db.Column(db.String(10), default='call')   # call | put | long | short
    contracts = db.Column(db.Numeric(15, 4, asdecimal=False), default=1)
    entry_price = db.Column(db.Numeric(15, 4, asdecimal=False), nullable=False)
    entry_at = db.Column(db.DateTime, default=datetime.utcnow)
    target_price = db.Column(db.Numeric(15, 4, asdecimal=False))
    stop_price = db.Column(db.Numeric(15, 4, asdecimal=False))
    exit_price = db.Column(db.Numeric(15, 4, asdecimal=False))
    exit_at = db.Column(db.DateTime)
    fees = db.Column(db.Numeric(15, 2, asdecimal=False), default=0)
    status = db.Column(db.String(10), default='open', index=True)  # pending | open | closed
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Pending limit order: fills into an open position when the symbol's price crosses
    # limit_price in the trigger direction (set at creation from limit vs. market price).
    limit_price = db.Column(db.Numeric(15, 4, asdecimal=False))
    trigger_side = db.Column(db.String(6))  # 'above' | 'below'

    def fills_at(self, market_price):
        """True if a pending order should fill at the given market price."""
        if self.status != 'pending' or self.limit_price is None or market_price is None:
            return False
        lp = float(self.limit_price)
        return market_price <= lp if self.trigger_side == 'below' else market_price >= lp

    def fill(self):
        """Convert a pending order into an open position. For stock, the fill price IS
        the trigger level (limit_price). For options, limit_price is the UNDERLYING
        trigger and entry_price already holds the premium set at creation — keep it."""
        if (self.kind or 'stock') != 'option':
            self.entry_price = self.limit_price
        self.entry_at = datetime.utcnow()
        self.status = 'open'

    def _mult(self):
        return 100 if (self.kind or 'option') == 'option' else 1

    def pnl(self):
        if self.exit_price is None:
            return None
        sign = -1 if self.direction == 'short' else 1  # bought call/put/long profit if price rises
        gross = sign * (float(self.exit_price) - float(self.entry_price)) * self._mult() * float(self.contracts or 0)
        return round(gross - float(self.fees or 0), 2)

    def pnl_pct(self):
        if self.exit_price is None or not self.entry_price:
            return None
        sign = -1 if self.direction == 'short' else 1
        return round(sign * (float(self.exit_price) - float(self.entry_price)) / float(self.entry_price) * 100, 2)

    def hold_minutes(self):
        if self.exit_at and self.entry_at:
            return round((self.exit_at - self.entry_at).total_seconds() / 60, 1)
        return None

    def to_dict(self):
        return {
            'id': self.id, 'symbol': self.symbol, 'strategy': self.strategy,
            'kind': self.kind, 'direction': self.direction,
            'contracts': float(self.contracts or 0),
            'entry_price': float(self.entry_price) if self.entry_price is not None else None,
            'entry_at': self.entry_at.isoformat() if self.entry_at else None,
            'target_price': float(self.target_price) if self.target_price is not None else None,
            'stop_price': float(self.stop_price) if self.stop_price is not None else None,
            'exit_price': float(self.exit_price) if self.exit_price is not None else None,
            'exit_at': self.exit_at.isoformat() if self.exit_at else None,
            'fees': float(self.fees or 0),
            'status': self.status,
            'notes': self.notes,
            'limit_price': float(self.limit_price) if self.limit_price is not None else None,
            'trigger_side': self.trigger_side,
            'pnl': self.pnl(),
            'pnl_pct': self.pnl_pct(),
            'hold_minutes': self.hold_minutes(),
        }


# Many-to-many: users <-> groups. Referenced by string name in both relationships
# (secondary='user_groups') so class-definition order doesn't matter.
user_groups = db.Table(
    'user_groups',
    db.Column('user_id', db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
    db.Column('group_id', db.Integer, db.ForeignKey('groups.id', ondelete='CASCADE'), primary_key=True),
)


class Group(db.Model):
    """A permission group (RBAC). Admins define groups, grant each a set of permission
    keys, and assign users. A user's effective permissions = the union across their
    groups (admins bypass and have every permission)."""
    __tablename__ = 'groups'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False, index=True)
    description = db.Column(db.Text)
    permissions = db.Column(JSON, default=list)   # list of permission-key strings
    is_system = db.Column(db.Boolean, default=False)  # seeded/built-in groups can't be deleted
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    members = db.relationship('User', secondary='user_groups', back_populates='groups', lazy='selectin')

    def to_dict(self, member_count=None):
        d = {
            'id': self.id,
            'name': self.name,
            'description': self.description or '',
            'permissions': self.permissions or [],
            'is_system': bool(self.is_system),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
        if member_count is not None:
            d['member_count'] = member_count
        return d


class TradingSOP(db.Model):
    """A user's Standard Operating Procedure — their codified trading policy.

    Versioned: each save is a row. Exactly one row per user is `active`; approving a
    draft archives the prior active one and bumps the version. `rules` is an
    engine-readable JSON of structured knobs (position sizing, filters, blackout);
    `style` holds the questionnaire answers an AI draft was generated from; `doc` is
    the freeform human-readable policy text.
    """
    __tablename__ = 'trading_sops'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    version = db.Column(db.Integer, default=1)
    status = db.Column(db.String(10), default='draft', index=True)  # draft | active | archived
    name = db.Column(db.String(120), default='My Trading SOP')
    rules = db.Column(JSON, default={})    # structured, engine-readable knobs
    style = db.Column(JSON, default={})    # questionnaire answers (if AI-generated)
    doc = db.Column(db.Text)               # freeform policy text (markdown)
    source = db.Column(db.String(20), default='manual')  # manual | ai_generated
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    activated_at = db.Column(db.DateTime)

    def to_dict(self):
        return {
            'id': self.id,
            'version': self.version,
            'status': self.status,
            'name': self.name,
            'rules': self.rules or {},
            'style': self.style or {},
            'doc': self.doc or '',
            'source': self.source,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'activated_at': self.activated_at.isoformat() if self.activated_at else None,
        }


class Household(db.Model):
    """A household — two or more people who share some of their finances.

    Deliberately separate from Group (RBAC): Group answers "what features may this person
    use", Household answers "whose data may this person see". Conflating them would mean a
    permission grant could leak someone's bank balances.
    """
    __tablename__ = 'households'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, default='Our household')
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self, members=None):
        d = {'id': self.id, 'name': self.name, 'created_by': self.created_by,
             'created_at': self.created_at.isoformat() if self.created_at else None}
        if members is not None:
            d['members'] = [m.to_dict() for m in members]
        return d


class HouseholdMember(db.Model):
    """Membership, including invitations that have not been accepted yet.

    An invite is stored against the email address rather than a user id, because the person
    being invited may not have an account. It is claimed on their first sign-in, matched by
    the email Google returns — so nobody can join a household by guessing an id.
    """
    __tablename__ = 'household_members'

    ROLES = ('owner', 'member')
    STATUSES = ('invited', 'active', 'declined')

    id = db.Column(db.Integer, primary_key=True)
    household_id = db.Column(db.Integer, db.ForeignKey('households.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)   # null until accepted
    invited_email = db.Column(db.String(255), index=True)
    role = db.Column(db.String(10), default='member')
    status = db.Column(db.String(10), default='invited')
    relationship = db.Column(db.String(30))       # spouse | partner | family | other
    invited_at = db.Column(db.DateTime, default=datetime.utcnow)
    joined_at = db.Column(db.DateTime)

    __table_args__ = (
        db.UniqueConstraint('household_id', 'user_id', name='uq_household_user'),
        db.Index('ix_household_invite', 'household_id', 'invited_email'),
    )

    def to_dict(self, user=None):
        return {
            'id': self.id, 'household_id': self.household_id, 'user_id': self.user_id,
            'invited_email': self.invited_email, 'role': self.role, 'status': self.status,
            'relationship': self.relationship,
            'name': (user.name if user else None),
            'email': (user.email if user else self.invited_email),
            'invited_at': self.invited_at.isoformat() if self.invited_at else None,
            'joined_at': self.joined_at.isoformat() if self.joined_at else None,
        }


class Entity(db.Model):
    """A set of books a record belongs to — personal, the household, or a business such as
    the farm.

    Created now, ahead of the reporting that will use it, so `entity_id` on the shareable
    models is a real foreign key from day one rather than a loose integer to be migrated
    later. Sharing (who may SEE a record) and entity (whose BOOKS it belongs to) are
    orthogonal: a farm receipt can be visible to a spouse and still belong to the farm's
    Schedule F, and collapsing them would make per-entity totals impossible to compute.
    """
    __tablename__ = 'entities'

    KINDS = ('personal', 'household', 'business', 'farm', 'rental', 'other')

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    household_id = db.Column(db.Integer, db.ForeignKey('households.id'), index=True)
    name = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(20), default='personal')
    tax_form = db.Column(db.String(20))    # e.g. 'Schedule F', 'Schedule C'
    active = db.Column(db.Boolean, default=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {'id': self.id, 'name': self.name, 'kind': self.kind,
                'tax_form': self.tax_form, 'household_id': self.household_id,
                'active': bool(self.active), 'notes': self.notes}


class FinanceAccount(db.Model):
    """A manually-tracked ASSET account for the net-worth / finances module — bank,
    cash, property, vehicle, etc. Investment accounts are tracked separately
    (PortfolioAccount) and folded into the outlook alongside these."""
    __tablename__ = 'finance_accounts'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    name = db.Column(db.String(120), nullable=False)
    type = db.Column(db.String(30), default='cash')  # checking|savings|cash|brokerage|retirement|property|vehicle|other
    balance = db.Column(db.Numeric(15, 2, asdecimal=False), default=0)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'name': self.name, 'type': self.type,
            'balance': float(self.balance or 0), 'notes': self.notes,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class Debt(db.Model):
    """A liability (mortgage, HELOC, credit card, auto/personal/student loan, etc.) for
    the finances module. `secured` marks debts backed by collateral (a lien on the
    home/car), which matters for borrowing-capacity math."""
    __tablename__ = 'debts'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    name = db.Column(db.String(120), nullable=False)
    type = db.Column(db.String(30), default='other')  # mortgage|heloc|home_equity|credit_card|auto|personal|student|home_improvement|other
    lender = db.Column(db.String(120))
    balance = db.Column(db.Numeric(15, 2, asdecimal=False), default=0)
    apr = db.Column(db.Numeric(6, 3, asdecimal=False), default=0)   # annual %, e.g. 24.490
    min_payment = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    secured = db.Column(db.Boolean, default=False)  # backed by collateral (lien)
    # Revolving credit line. Only meaningful on a card, and the reason it is here rather
    # than derived: utilization is roughly a third of a credit score and cannot be computed
    # from a balance alone. NULL means "not recorded" and is treated as unknown rather than
    # as zero — see credit.utilization, where the difference is the whole point.
    credit_limit = db.Column(db.Numeric(15, 2, asdecimal=False))
    # The part of a payment that is neither principal nor interest: escrowed taxes and
    # insurance, and PMI. Without it, payment minus interest is taken as principal --
    # which on a mortgage carrying $66 of PMI overstates the paydown by that much every
    # month, and quietly flatters the largest number on the balance sheet.
    escrow_monthly = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    # The date the stored balance was last known true.
    #
    # Without it nothing can tell which payments a hand-entered figure already includes,
    # and _apply_debt_payments applied the whole ledger to it. Three debts on this install
    # were created 2026-08-21 at round opening figures; a backfill on 13 October then
    # subtracted the June, July and August payments those figures already reflected,
    # retiring $3,395.30 of principal twice -- $1,452.54 of it on one truck loan, which
    # read $23,595.26 against a real $25,767.33.
    #
    # Understating a debt flatters net worth, which is the direction that does damage, so
    # the floor errs the other way: a payment posted ON this date is treated as already
    # counted. NULL means never stated, and created_at stands in -- see _payment_floor.
    balance_as_of = db.Column(db.Date)
    # The date the stored APR was last known true.
    #
    # A rate is not a constant. The roof loan on this install is a variable line: it was
    # recorded at 11.900% and that was CORRECT when entered -- the lender's own
    # "interest paid YTD" proves it. By 2026-11-12 the rate was 10.950%, and nothing in
    # the app had any way to notice. An APR that has silently drifted is worse than a
    # missing one, because every payoff date, every interest projection and the blended
    # APR across the book are all built on it and all look confident.
    #
    # Same lesson as balance_as_of one column over: a number read off a statement is only
    # true as of a date, so store the date with the number. NULL means never stated.
    apr_as_of = db.Column(db.Date)
    # When a promotional rate ends, and what the debt costs after it.
    #
    # `apr` is the rate charged NOW -- that is what Plaid writes (apr_for_card picks the
    # slice of the balance actually accruing) and what every current-cost figure reads. A
    # 0% balance transfer is therefore stored as apr 0, which is true today and false in
    # month 22: on its own it makes the payoff plan treat the transferred balance as free
    # forever, and send nothing to it until every other debt is gone. These two columns are
    # the rest of the contract. Both NULL means no promo is known.
    promo_ends_on = db.Column(db.Date)
    apr_after_promo = db.Column(db.Numeric(6, 3, asdecimal=False))
    # Charges that are not interest. A tuition payment plan is the case that forced this:
    # 0% APR, but an enrolment fee each semester and a service charge on every instalment.
    # With only an APR field such a debt looks free, when it can easily cost more than a
    # low-rate loan of the same size.
    #   [{"label": "Payment plan fee", "amount": 35, "frequency": "semester"}, ...]
    # frequency: one_time | monthly | quarterly | semester | annual
    fee_lines = db.Column(JSON)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Times a year each fee cadence is charged. A semester fee is billed twice for a
    # standard two-semester year; a summer term is entered as its own line.
    FEE_PER_YEAR = {'monthly': 12, 'quarterly': 4, 'semester': 2, 'annual': 1, 'one_time': 0}

    def fee_lines_list(self):
        """The fee rows, normalised. Bad entries are dropped rather than trusted."""
        out = []
        for row in (self.fee_lines or []):
            try:
                amt = float(row.get('amount') or 0)
            except (AttributeError, TypeError, ValueError):
                continue
            if amt <= 0:
                continue
            f = (row.get('frequency') or 'one_time').lower()
            out.append({'label': str(row.get('label') or 'Fee')[:60],
                        'amount': round(amt, 2),
                        'frequency': f if f in self.FEE_PER_YEAR else 'one_time'})
        return out

    def annual_fees(self):
        """Fees charged every year. One-off charges are deliberately excluded — they are a
        cost of taking the debt on, not of carrying it, and annualising them would overstate
        what it costs to keep."""
        return round(sum(r['amount'] * self.FEE_PER_YEAR[r['frequency']]
                         for r in self.fee_lines_list()), 2)

    def one_time_fees(self):
        return round(sum(r['amount'] for r in self.fee_lines_list()
                         if r['frequency'] == 'one_time'), 2)

    def promo_active(self, today=None):
        """True while a recorded promotional rate still applies."""
        return bool(self.promo_ends_on and self.apr_after_promo is not None
                    and (today or date.today()) <= self.promo_ends_on)

    def current_apr(self, today=None):
        """The rate being charged today.

        The stored APR, except once a recorded promo has ended: then the stored 0% is a
        figure from before the end date and the after-promo rate is the better reading --
        unless the APR was re-read AFTER the promo ended (a Plaid refresh, an edit), in
        which case that newer reading wins. Without this a card whose 0% ran out in March
        would go on reporting no interest until someone noticed.
        """
        today = today or date.today()
        if (self.promo_ends_on and self.apr_after_promo is not None
                and today > self.promo_ends_on
                and not (self.apr_as_of and self.apr_as_of > self.promo_ends_on)):
            return float(self.apr_after_promo)
        return float(self.apr or 0)

    def effective_apr(self):
        """What the debt actually costs a year, as a rate, fees included.

        This is the number that makes a 0% plan comparable to a real loan: $150 of annual
        fees on a $2,000 balance is 7.5%, whatever the APR field says. Expressed against the
        CURRENT balance, so it rises as the balance falls — which is true, and is exactly why
        a small fee-bearing balance is worth clearing early.
        """
        bal = float(self.balance or 0)
        if bal <= 0:
            return self.current_apr()
        return round(self.current_apr() + self.annual_fees() / bal * 100.0, 2)

    def monthly_interest(self):
        return round(float(self.balance or 0) * self.current_apr() / 100.0 / 12.0, 2)

    def monthly_cost(self):
        """Interest plus the fees, which is what actually leaves each month."""
        return round(self.monthly_interest() + self.annual_fees() / 12.0, 2)

    def apr_age_days(self, today=None):
        """How many days old the stored APR is, or None if it was never stated.

        None rather than a large number: "never recorded" and "recorded long ago" are
        different problems and the caller should be able to tell them apart. A fixed-rate
        loan can legitimately carry an old date; a variable line cannot.
        """
        if not self.apr_as_of:
            return None
        return ((today or date.today()) - self.apr_as_of).days

    def utilization_pct(self):
        """Percent of this line in use, or None when there is no line to measure against.
        None rather than 0 so a card with no limit recorded never reads as a healthy one."""
        limit = float(self.credit_limit or 0)
        if limit <= 0:
            return None
        return round(max(float(self.balance or 0), 0.0) / limit * 100, 1)

    def to_dict(self):
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'name': self.name, 'type': self.type, 'lender': self.lender,
            # The rate charged today (see current_apr), which is what every reader of this
            # dict -- the debts table, the advisor, the planner -- means by "apr".
            'balance': float(self.balance or 0), 'apr': self.current_apr(),
            'balance_as_of': self.balance_as_of.isoformat() if self.balance_as_of else None,
            'apr_as_of': self.apr_as_of.isoformat() if self.apr_as_of else None,
            'promo_ends_on': self.promo_ends_on.isoformat() if self.promo_ends_on else None,
            'apr_after_promo': (float(self.apr_after_promo)
                                if self.apr_after_promo is not None else None),
            'promo_active': self.promo_active(),
            'apr_age_days': self.apr_age_days(),
            'min_payment': float(self.min_payment or 0), 'secured': bool(self.secured),
            'credit_limit': float(self.credit_limit) if self.credit_limit is not None else None,
            'utilization_pct': self.utilization_pct(),
            'monthly_interest': self.monthly_interest(),
            'fee_lines': self.fee_lines_list(),
            'annual_fees': self.annual_fees(),
            'one_time_fees': self.one_time_fees(),
            'effective_apr': self.effective_apr(),
            'monthly_cost': self.monthly_cost(),
            'notes': self.notes,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class CreditScore(db.Model):
    """One credit score reading, as reported by one bureau on one scale.

    Stored as a reading rather than a current value, because a single number says almost
    nothing: the useful questions are which way it is moving and how far. Bureau and scale
    are part of the identity of the reading — a VantageScore 3.0 from a free app and a
    FICO 8 from a card issuer routinely differ by tens of points for the same person on the
    same day, so trends are only ever computed within a (bureau, scale) series. See
    credit.series, which enforces that.
    """
    __tablename__ = 'credit_scores'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    as_of = db.Column(db.Date, nullable=False, index=True)
    score = db.Column(db.Integer, nullable=False)
    bureau = db.Column(db.String(15), default='other')   # equifax|experian|transunion|other
    scale = db.Column(db.String(12), default='other')    # fico8|fico9|fico2|vantage3|...
    source = db.Column(db.String(80))                    # where it was read: issuer, app
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # One reading per bureau/scale per day. Re-checking the same score twice in an
    # afternoon should not create a second point on the chart.
    __table_args__ = (
        db.UniqueConstraint('user_id', 'as_of', 'bureau', 'scale', name='uq_score_reading'),
        db.Index('ix_score_user_date', 'user_id', 'as_of'),
    )

    def to_dict(self):
        return {
            'id': self.id, 'share_level': self.share_level or 'none',
            'as_of': self.as_of.isoformat() if self.as_of else None,
            'score': self.score, 'bureau': self.bureau, 'scale': self.scale,
            'source': self.source, 'notes': self.notes,
        }


class PayrollDeferralMixin(object):
    """Retirement deferral and employer-match arithmetic, against whatever gross the caller
    supplies.

    Shared because these figures belong to a JOB, not to a household: withholding and a
    401(k) deferral come off a paycheck, and a spouse's paycheck has its own percentages,
    its own match schedule and its own withholding. They lived only on TaxProfile — one row
    per user — so a second income had nowhere to put any of it, and the match was computed
    as though a single employer matched the couple's combined wages.

    TaxProfile keeps these methods as a fallback for a profile filled in before the fields
    existed on the income itself; IncomeSource is where they belong now.
    """

    def match_tiers(self):
        """The effective match schedule, as an ordered list of (employee_pct, match_pct).

        Falls back to the legacy flat rate/limit pair as a single band, so anything saved
        before tiers existed keeps producing the same numbers.
        """
        raw = self.employer_match_tiers
        if isinstance(raw, list) and raw:
            out = []
            for t in raw:
                try:
                    w = float(t.get('employee_pct') or 0)
                    m = float(t.get('match_pct') or 0)
                except (AttributeError, TypeError, ValueError):
                    continue
                if w > 0:
                    out.append((w, m))
            if out:
                return out
        rate = float(self.employer_match_rate_pct or 0)
        cap = float(self.employer_match_limit_pct or 0)
        return [(cap, rate)] if (rate and cap) else []

    def full_match_pct(self):
        """Employer contribution, as a percent of pay, when every band is filled."""
        return round(sum(w * m / 100.0 for w, m in self.match_tiers()), 4)

    def deferral_for_full_match(self):
        """Employee deferral percent needed to fill every band."""
        return round(sum(w for w, _ in self.match_tiers()), 4)

    def matched_pct(self, gross):
        """Employer contribution as a percent of pay at the CURRENT deferral.

        Bands are consumed in order, which is what makes a tiered schedule work: the first
        3% is matched at 100% before any of it counts toward the 20% band.
        """
        remaining = self.total_deferral_pct(gross)
        matched = 0.0
        for width, rate in self.match_tiers():
            if remaining <= 0:
                break
            take = min(remaining, width)
            matched += take * rate / 100.0
            remaining -= take
        return round(matched, 4)

    def employer_match_annual(self, gross):
        if not gross:
            return 0.0
        return round(float(gross) * self.matched_pct(gross) / 100.0, 2)

    def unclaimed_match_annual(self, gross):
        """Employer money left behind by not filling every band.

        Measured against the full schedule rather than a single cap, so a plan whose top
        band matches at 10% is not reported as if that last percent were worth 100%.
        """
        if not gross:
            return 0.0
        shortfall = max(0.0, self.full_match_pct() - self.matched_pct(gross))
        return round(float(gross) * shortfall / 100.0, 2)

    def retirement_annual(self, gross, limit=None):
        """Annual pre-tax retirement contribution in dollars.

        In percent mode the figure resolves against gross wages, which is what a payroll
        deferral percentage actually applies to. `limit` caps it at the IRS
        elective-deferral maximum — without that, entering 50% would deduct an amount nobody
        is allowed to contribute and quietly understate the tax.
        """
        return self._deferral(gross, self.pretax_retirement_pct,
                              self.pretax_retirement_annual, limit)

    def roth_annual(self, gross, limit=None):
        """Annual Roth contribution. Tracked, but deliberately NOT deducted anywhere in the
        tax estimate — Roth money is taxed now and withdrawn tax-free later."""
        return self._deferral(gross, self.roth_retirement_pct,
                              self.roth_retirement_annual, limit)

    def _deferral(self, gross, pct, amount, limit=None):
        if (self.pretax_retirement_mode or 'amount') == 'percent':
            amt = float(gross or 0) * float(pct or 0) / 100.0
        else:
            amt = float(amount or 0)
        if limit is not None:
            amt = min(amt, float(limit))
        return round(amt, 2)

    def total_deferral_pct(self, gross):
        """Combined traditional + Roth deferral as a percent of wages — the figure an
        employer match is actually measured against."""
        if (self.pretax_retirement_mode or 'amount') == 'percent':
            return round(float(self.pretax_retirement_pct or 0)
                         + float(self.roth_retirement_pct or 0), 2)
        if not gross:
            return 0.0
        total = float(self.pretax_retirement_annual or 0) + float(self.roth_retirement_annual or 0)
        return round(total / float(gross) * 100.0, 2)

    def deduction_lines(self):
        """The stub's line items, normalised. Bad rows are dropped rather than trusted."""
        out = []
        for row in (getattr(self, 'payroll_deductions', None) or []):
            try:
                amt = float(row.get('per_check') or 0)
            except (AttributeError, TypeError, ValueError):
                continue
            if amt <= 0:
                continue
            t = (row.get('treatment') or 'posttax').lower()
            out.append({'label': str(row.get('label') or 'Deduction')[:60],
                        'per_check': round(amt, 2),
                        'treatment': t if t in ('section125', 'posttax') else 'posttax'})
        return out

    def _periods_per_year(self):
        return self.PAY_PERIODS.get(self.pay_frequency, 26) if hasattr(self, 'PAY_PERIODS') else 26

    def _lines_annual(self, treatment):
        n = self._periods_per_year()
        return round(sum(r['per_check'] for r in self.deduction_lines()
                         if r['treatment'] == treatment) * n, 2)

    def section125_annual(self):
        """Deductions that escape FICA as well as income tax.

        Line items WIN when there are any. The scalar columns were only ever a fallback for
        a record filled in before line items existed, and summing the two double-counts
        whatever was migrated — a leftover $30 catch-all silently inflated Section 125 by
        exactly that much on top of the itemised HSA it had been replaced by.

        Judged per treatment rather than wholesale, so itemising only the pre-tax half does
        not quietly discard a post-tax scalar that has not been itemised yet.

        The getattrs keep this mixin usable from TaxProfile too, which only ever had one
        catch-all and no health/HSA columns of its own.
        """
        if any(r['treatment'] == 'section125' for r in self.deduction_lines()):
            return self._lines_annual('section125')
        return round(float(getattr(self, 'pretax_health_annual', 0) or 0)
                     + float(getattr(self, 'pretax_hsa_annual', 0) or 0)
                     + float(self.pretax_other_annual or 0), 2)

    def posttax_annual(self):
        """Deductions that reduce take-home and nothing else. Line items win, as above."""
        if any(r['treatment'] == 'posttax' for r in self.deduction_lines()):
            return self._lines_annual('posttax')
        return round(float(getattr(self, 'posttax_deductions_annual', 0) or 0), 2)

    def has_payroll_detail(self):
        """Whether anything payroll-specific has actually been entered here.

        Used to decide whether to fall back to the household profile: a source with nothing
        set must not silently contribute zero and dilute an estimate that used to work.
        """
        return any([
            float(self.pretax_retirement_pct or 0), float(self.pretax_retirement_annual or 0),
            float(self.roth_retirement_pct or 0), float(self.roth_retirement_annual or 0),
            float(self.employer_match_rate_pct or 0), bool(self.employer_match_tiers),
            float(self.ytd_federal_withheld or 0), float(self.ytd_state_withheld or 0),
            self.section125_annual(), self.posttax_annual(),
        ])


class IncomeSource(PayrollDeferralMixin, db.Model):
    """One income stream for the finances module — a salaried or hourly job (per person).
    Hourly folds overtime at ot_multiplier for hours beyond ot_threshold_hours. Feeds the
    net-worth/DTI outlook, the pay-date calendar, and (Phase 3) the income-tax estimate."""
    __tablename__ = 'income_sources'

    PAY_PERIODS = {'weekly': 52, 'biweekly': 26, 'semimonthly': 24, 'monthly': 12}

    # Semimonthly pay is two fixed days of the month, and which two is the employer's
    # choice: the 1st and 15th, the 15th and last, the 10th and 25th. The schedule used to
    # assume the 1st and 15th, so anyone paid on any other pair had every future payday
    # wrong -- and on a biweekly setting instead, the dates drifted a day further out
    # every month. pay_day_2 is the OTHER day; the first comes from next_pay_date.
    pay_day_2 = db.Column(db.Integer)
    # none | before | after -- what happens when a payday falls on a weekend.
    weekend_rule = db.Column(db.String(10), default='none')

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    name = db.Column(db.String(120), nullable=False)
    owner = db.Column(db.String(20), default='me')     # me|spouse|joint|other
    type = db.Column(db.String(20), default='salary')  # salary|hourly|self_employed|other
    annual_salary = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    hourly_rate = db.Column(db.Numeric(9, 2, asdecimal=False), default=0)
    hours_per_week = db.Column(db.Numeric(6, 2, asdecimal=False), default=40)
    ot_multiplier = db.Column(db.Numeric(4, 2, asdecimal=False), default=1.5)
    ot_threshold_hours = db.Column(db.Numeric(6, 2, asdecimal=False), default=40)
    pay_frequency = db.Column(db.String(15), default='biweekly')
    next_pay_date = db.Column(db.Date)
    # Tax character + irregular (commission/1099) handling.
    #  tax_form: 'W2' (withheld at source) | '1099' (no withholding; income + self-employment
    #            tax owed by the earner) | 'none' (untaxed, e.g. gift/reimbursement).
    #  irregular: True for lumpy per-deal income (realty commissions) — no fixed schedule or
    #            amount; annualized from logged IncomeEvents (trailing 12mo) or estimated_annual.
    #  est_tax_rate: % of gross to reserve for taxes on un-withheld (1099) income; the module
    #            surfaces the set-aside so a big commission check isn't mistaken for spendable cash.
    tax_form = db.Column(db.String(6), default='W2')
    irregular = db.Column(db.Boolean, default=False)
    estimated_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    est_tax_rate = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)  # e.g. 28.00

    # ---- payroll detail, per job. Withholding comes off a paycheck, so it belongs to the
    # paycheck: a spouse's job has its own deferral percentages, its own match schedule and
    # its own withholding. These lived on TaxProfile, one row per user, which left a second
    # income with nowhere to record any of it.
    pretax_retirement_mode = db.Column(db.String(10), default='percent')   # amount | percent
    pretax_retirement_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    pretax_retirement_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    roth_retirement_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    roth_retirement_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    employer_match_tiers = db.Column(JSON)     # [{"employee_pct": 3, "match_pct": 100}, ...]
    employer_match_rate_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    employer_match_limit_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    # ---- the rest of the paycheck.
    #
    # The pre-tax/post-tax split is not cosmetic. Section 125 deductions — medical, dental,
    # vision, HSA/FSA — come out before BOTH income tax and FICA. A traditional 401(k)
    # deferral comes out before income tax but is STILL fully subject to FICA, which is the
    # single most commonly missed thing about a payslip. Post-tax items (group life over
    # $50k, disability premiums paid post-tax so the benefit is not taxed, union dues)
    # reduce take-home and nothing else.
    pretax_health_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    pretax_hsa_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    pretax_other_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    posttax_deductions_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    # The line items as they appear on the stub, entered PER CHECK because that is how a
    # payslip states them and converting in your head is how transcription errors happen.
    # A real stub has nine or ten of these — medical, dental, vision, HSA, voluntary life,
    # short- and long-term disability, accident — and four fixed buckets cannot hold them
    # with their names intact. The buckets above remain as the totals, and as what a
    # profile entered before this keeps using.
    #   [{"label": "Medical", "per_check": 19.71, "treatment": "section125"}, ...]
    # treatment: section125 (escapes income tax AND FICA) | posttax (escapes neither)
    payroll_deductions = db.Column(JSON)
    # Withheld so far this year, from a recent paystub. Per job, because each employer
    # withholds against its own wages on its own W-4.
    ytd_federal_withheld = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    ytd_state_withheld = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    ytd_as_of = db.Column(db.Date)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    events = db.relationship('IncomeEvent', backref='source', lazy=True,
                             cascade='all, delete-orphan', order_by='IncomeEvent.date.desc()')

    def _deposits_received_between(self, start, end=None):
        """Money attributed to this source that reached a connected account in a window.

        Irregular income can be recorded two ways and only one of them was ever counted:
        logged by hand as an IncomeEvent, or attributed to this source from a bank deposit.
        The farm records egg money the second way, so Chicken Tales reported 19 tagged
        expenses against an income side of exactly zero -- every set of books that takes its
        income from deposits read as a pure loss.

        Only `income` kinds count. A transfer_in or a card_payment is the household moving
        its own money between its own accounts, so counting those would turn a $3,500 Chase
        -> SoFi transfer into farm revenue.

        A deposit tied to an IncomeEvent is skipped, because that event is already counted
        and the two are one piece of money -- see PlaidDeposit.income_event_id. The event is
        the side that counts, so money can never go missing by tying; on a year boundary
        that means a cheque earned in December and banked in January is recognised in
        December, which is the date the household actually recorded.
        """
        # An unsaved source has no id, and `income_source_id == None` compiles to IS NULL --
        # which would sum every unattributed deposit in the household into this one source.
        if not self.id:
            return 0.0
        # A bank deposit that settles a hand entry is skipped for the same reason: the hand
        # entry is already counted here. See PlaidDeposit.settles_deposit_id.
        q = PlaidDeposit.query.filter(
            PlaidDeposit.income_source_id == self.id,
            PlaidDeposit.kind == 'income',
            PlaidDeposit.income_event_id.is_(None),
            PlaidDeposit.settles_deposit_id.is_(None),
            PlaidDeposit.posted_at >= start)
        if end is not None:
            q = q.filter(PlaidDeposit.posted_at <= end)
        return sum(float(d.amount or 0) for d in q.all())

    def _events_received_between(self, start, end=None):
        return sum(float(e.gross_amount or 0) for e in (self.events or [])
                   if e.date and e.date >= start and (end is None or e.date <= end))

    def received_between(self, start, end=None):
        """Everything this source actually paid out inside a window: logged income events
        plus the deposits attributed to it. An open `end` means "up to whenever"."""
        return round(self._events_received_between(start, end)
                     + self._deposits_received_between(start, end), 2)

    def trailing_12mo_received(self):
        """Everything this source actually paid out over the last 365 days."""
        return self.received_between(date.today() - timedelta(days=365))

    def ytd_received(self):
        """The same, counted from Jan 1 of the current year."""
        return self.received_between(date(date.today().year, 1, 1))

    def received_split_between(self, start, end=None):
        """What arrived in a window, split by the kind of record it came from: (events,
        deposits).

        The two are not the same kind of money and must never be set against the same
        projection. An IncomeEvent records GROSS -- the commission as it was earned -- while
        a bank deposit is NET, whatever survived withholding and retirement and landed in
        the account. Measuring net deposits against a gross salary reports the entire tax
        and deduction wedge, about a quarter of pay, as an income shortfall: $153k of
        projected salary against $42k of deposits reads as 29.5% behind when nothing is
        wrong at all. The cash-flow ledger learned this the hard way; see
        _net_paycheck_estimates.
        """
        return (round(self._events_received_between(start, end), 2),
                round(self._deposits_received_between(start, end), 2))

    def received_in_year(self, yr):
        """What actually arrived inside one calendar year.

        Distinct from ytd_received, which runs open-ended from Jan 1: a set of books can be
        asked for a year that has already closed, and 2025's income must not pick up the
        deposits that landed in 2026.
        """
        return self.received_between(date(int(yr), 1, 1), date(int(yr), 12, 31))

    def first_received_on(self, start=None):
        """The date of the earliest actual income record for this source, or None.

        The pace comparison needs this. A bank feed that only reaches back two months makes
        a year-to-date actual look like a catastrophic shortfall against a full year of
        salary, when all it really means is that the feed is young -- the two W2 sources
        here project $153k between them off nine synced deposits each. Comparing like with
        like means measuring the projection over the SAME span the records actually cover,
        so that span has to start where the records do.
        """
        dates = [e.date for e in (self.events or []) if e.date
                 and (start is None or e.date >= start)]
        if self.id:
            q = PlaidDeposit.query.filter(
                PlaidDeposit.income_source_id == self.id,
                PlaidDeposit.kind == 'income',
                PlaidDeposit.income_event_id.is_(None),
                PlaidDeposit.settles_deposit_id.is_(None))
            if start is not None:
                q = q.filter(PlaidDeposit.posted_at >= start)
            row = q.order_by(PlaidDeposit.posted_at.asc()).first()
            if row and row.posted_at:
                dates.append(row.posted_at)
        return min(dates) if dates else None

    def pay_period_days(self):
        """The length of the stretch one payment covers, in days; 0 with no fixed cadence.

        A payment is earned over the period BEFORE it lands: the first cheque of the year
        arrives on the 15th but covers the 1st onward. The pace comparison measures a
        projection over the span the records cover, so without this a salary paid exactly
        on target reads as ahead of pace -- 24 cheques of a 24-cheque year, credited against
        a window that started two weeks late.
        """
        if self.irregular:
            return 0
        periods = self.PAY_PERIODS.get(self.pay_frequency)
        return int(round(365.0 / periods)) if periods else 0

    def last_received_on(self, start=None, end=None):
        """The date of the most recent actual income record in a window, or None.

        The pace comparison needs both ends of its window bounded by the records, not by
        the calendar. Pay arrives on paydays, so measuring expectation out to today charges
        a source for the part-period since its last one: $59,000 of salary paid exactly on
        schedule read as $1,043 behind because today was a week past the last payday, and
        a biweekly job whose cheque had not synced yet read as $3,155 behind. Between them
        that was the whole of a reported 8.7% shortfall on income that was paid in full.

        Ending the window here does mean a stream that genuinely STOPS stops moving the
        window rather than showing a deficit, so _income_view reports how stale the records
        are alongside. Pay that dried up is a fact about the records, not a variance.
        """
        dates = [e.date for e in (self.events or []) if e.date
                 and (start is None or e.date >= start)
                 and (end is None or e.date <= end)]
        if self.id:
            q = PlaidDeposit.query.filter(
                PlaidDeposit.income_source_id == self.id,
                PlaidDeposit.kind == 'income',
                PlaidDeposit.income_event_id.is_(None),
                PlaidDeposit.settles_deposit_id.is_(None))
            if start is not None:
                q = q.filter(PlaidDeposit.posted_at >= start)
            if end is not None:
                q = q.filter(PlaidDeposit.posted_at <= end)
            row = q.order_by(PlaidDeposit.posted_at.desc()).first()
            if row and row.posted_at:
                dates.append(row.posted_at)
        return max(dates) if dates else None

    def projection_basis(self):
        """Where gross_annual() gets its number -- which decides whether holding it up
        against actuals means anything at all.

        'actuals'   an irregular source with money on record: the projection IS its
                    trailing 12 months of receipts, so measuring its actuals against its
                    projection compares a figure to itself. Any "on pace" verdict there is
                    a tautology wearing the clothes of a finding, so these are reported as
                    measured rather than entered into the comparison.
        'estimate'  an irregular source with nothing received yet, running on the number
                    the household typed in.
        'schedule'  a salary or an hourly rate. Independent of whatever landed, so the gap
                    between the two is real information.
        """
        if self.irregular:
            return 'actuals' if self.trailing_12mo_received() > 0 else 'estimate'
        return 'schedule'

    def weekly_gross(self):
        """Hourly weekly gross incl. overtime; others → their equivalent weekly slice."""
        if self.type == 'hourly' and not self.irregular:
            rate = float(self.hourly_rate or 0)
            hrs = float(self.hours_per_week or 0)
            thr = float(self.ot_threshold_hours or 40)
            reg = min(hrs, thr)
            ot = max(0.0, hrs - thr)
            return round(reg * rate + ot * rate * float(self.ot_multiplier or 1.5), 2)
        return round(self.gross_annual() / 52.0, 2)

    def gross_annual(self):
        # Irregular (commission/1099): annualize from actuals — trailing 12mo of logged events;
        # fall back to the user's estimated_annual when there aren't events yet.
        if self.irregular:
            t12 = self.trailing_12mo_received()
            return t12 if t12 > 0 else round(float(self.estimated_annual or 0), 2)
        if self.type == 'hourly':
            rate = float(self.hourly_rate or 0)
            hrs = float(self.hours_per_week or 0)
            thr = float(self.ot_threshold_hours or 40)
            reg = min(hrs, thr)
            ot = max(0.0, hrs - thr)
            return round((reg * rate + ot * rate * float(self.ot_multiplier or 1.5)) * 52.0, 2)
        return round(float(self.annual_salary or 0), 2)

    def gross_monthly(self):
        return round(self.gross_annual() / 12.0, 2)

    def tax_setaside_monthly(self):
        """Est. monthly dollars to reserve for taxes on un-withheld (1099) income."""
        if self.tax_form != '1099':
            return 0.0
        return round(self.gross_monthly() * float(self.est_tax_rate or 0) / 100.0, 2)

    def net_monthly(self):
        """Gross monthly less the tax set-aside (for 1099); == gross for withheld/none."""
        return round(self.gross_monthly() - self.tax_setaside_monthly(), 2)

    def paycheck_estimate(self):
        """Gross per paycheck for a scheduled source; N/A (0) for irregular income."""
        if self.irregular:
            return 0.0
        periods = self.PAY_PERIODS.get(self.pay_frequency, 26)
        return round(self.gross_annual() / periods, 2)

    def semimonthly_days(self):
        """The two days of the month this source pays on, low first, or None."""
        if not self.next_pay_date or not self.pay_day_2:
            return None
        a, b = int(self.next_pay_date.day), int(self.pay_day_2)
        return (min(a, b), max(a, b)) if a != b else None

    def _step_payday(self, d, pair):
        """One cadence step from the NOMINAL payday `d`.

        The weekend roll belongs to the reported date, never to `d`: rolling the anchor
        too makes the rhythm compound, so a Friday-paid 10th becomes the 8th next time
        round. test_paydates pins that distinction.
        """
        freq = self.pay_frequency
        if freq == 'weekly':
            return d + timedelta(days=7)
        if freq == 'biweekly':
            return d + timedelta(days=14)
        if freq == 'semimonthly':
            if pair:
                lo, hi = pair
                if d.day < hi:
                    return date(d.year, d.month, min(hi, _last_day_of_month(d.year, d.month)))
                nxt = _add_one_month(date(d.year, d.month, 1))
                return date(nxt.year, nxt.month,
                            min(lo, _last_day_of_month(nxt.year, nxt.month)))
            # No second day declared: the old 1st-and-15th assumption.
            return (date(d.year, d.month, 15) if d.day < 15
                    else _add_one_month(date(d.year, d.month, 1)))
        return _add_one_month(d)                      # monthly

    def _pay_anchor(self, today=None):
        """The next payday to project from.

        A stored next_pay_date that has already passed is rolled forward by this source's
        own cadence until it is no longer behind. Nothing advances the field when a
        paycheck simply arrives -- the edit form is its only writer -- so it falls
        steadily further behind.

        That is not a display problem, it is a missing paycheck. The projection asks for a
        bounded number of occurrences (_occurrences_for), and an anchor far enough in the
        past spends all of them before reaching today, so the INCOME drops out of the
        forecast while every bill keeps arriving. On this install a semimonthly salary
        anchored to 2026-10-09 was asked for three paydates over a 30-day horizon, got
        9 Oct, 23 Oct and 10 Nov -- all behind -- and $1,956.03 of real pay silently left
        the projection. The 60-day horizon asked for five, reached 25 Nov, and included
        her: that is how the two horizons came to disagree about the same income.

        RecurringBill._anchor has done exactly this for bills since the bill side was
        found stale by up to 56 days. The income side was simply never given the same
        treatment.
        """
        if self.irregular or not self.next_pay_date:
            return None                     # irregular income has no schedule to project
        today = today or date.today()
        d, pair = self.next_pay_date, self.semimonthly_days()
        # Bounded. A weekly source a decade stale is ~520 steps; a nonsense date far in
        # the past must not spin forever.
        for _ in range(1200):
            if d >= today:
                break
            d = self._step_payday(d, pair)
        return d

    def upcoming_paydates(self, n=6, today=None):
        d = self._pay_anchor(today=today)
        if d is None:
            return []
        rule = self.weekend_rule or 'none'
        pair = self.semimonthly_days()
        out = []
        for _ in range(n):
            # The reported date is rolled off the weekend; `d` keeps the nominal schedule.
            out.append(_roll_off_weekend(d, rule))
            d = self._step_payday(d, pair)
        return out

    def to_dict(self, include_events=False):
        d = {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'name': self.name, 'owner': self.owner, 'type': self.type,
            'annual_salary': float(self.annual_salary or 0), 'hourly_rate': float(self.hourly_rate or 0),
            'hours_per_week': float(self.hours_per_week or 0), 'ot_multiplier': float(self.ot_multiplier or 1.5),
            'ot_threshold_hours': float(self.ot_threshold_hours or 40), 'pay_frequency': self.pay_frequency,
            'next_pay_date': self.next_pay_date.isoformat() if self.next_pay_date else None,
            'tax_form': self.tax_form, 'irregular': bool(self.irregular),
            'estimated_annual': float(self.estimated_annual or 0), 'est_tax_rate': float(self.est_tax_rate or 0),
            'pretax_retirement_mode': self.pretax_retirement_mode or 'percent',
            'pretax_retirement_pct': float(self.pretax_retirement_pct or 0),
            'pretax_retirement_annual': float(self.pretax_retirement_annual or 0),
            'roth_retirement_pct': float(self.roth_retirement_pct or 0),
            'roth_retirement_annual': float(self.roth_retirement_annual or 0),
            'employer_match_tiers': [{'employee_pct': w, 'match_pct': m}
                                     for w, m in self.match_tiers()],
            'full_match_pct': self.full_match_pct(),
            'deferral_for_full_match': self.deferral_for_full_match(),
            'pretax_health_annual': float(self.pretax_health_annual or 0),
            'pretax_hsa_annual': float(self.pretax_hsa_annual or 0),
            'pretax_other_annual': float(self.pretax_other_annual or 0),
            'posttax_deductions_annual': float(self.posttax_deductions_annual or 0),
            'payroll_deductions': self.deduction_lines(),
            'section125_annual': self.section125_annual(),
            'posttax_annual': self.posttax_annual(),
            'ytd_federal_withheld': float(self.ytd_federal_withheld or 0),
            'ytd_state_withheld': float(self.ytd_state_withheld or 0),
            'ytd_as_of': self.ytd_as_of.isoformat() if self.ytd_as_of else None,
            'has_payroll_detail': self.has_payroll_detail(),
            'active': bool(self.active),
            'weekly_gross': self.weekly_gross(), 'gross_monthly': self.gross_monthly(),
            'gross_annual': self.gross_annual(), 'paycheck_estimate': self.paycheck_estimate(),
            'net_monthly': self.net_monthly(), 'tax_setaside_monthly': self.tax_setaside_monthly(),
            'ytd_received': self.ytd_received(), 'trailing_12mo_received': self.trailing_12mo_received(),
            # So a figure that IS the actuals is never captioned as a forecast to beat.
            'projection_basis': self.projection_basis(),
            'pay_day_2': self.pay_day_2, 'weekend_rule': self.weekend_rule or 'none',
            'upcoming_paydates': [pd.isoformat() for pd in self.upcoming_paydates(4)],
        }
        if include_events:
            d['events'] = [e.to_dict() for e in (self.events or [])]
            # Income this source has had ENTERED BY HAND, which a bank deposit can settle
            # just as it settles an event -- see PlaidDeposit.settles_deposit_id. The newest
            # sixty: a deposit settles something recorded around the time it landed.
            if self.id:
                logged = (PlaidDeposit.query
                          .filter(PlaidDeposit.income_source_id == self.id,
                                  db.or_(PlaidDeposit.source == 'manual',
                                         PlaidDeposit.external_id.startswith(
                                             PlaidDeposit.MANUAL_DEPOSIT_PREFIX)))
                          .order_by(PlaidDeposit.posted_at.desc()).limit(60).all())
                ids = [x.id for x in logged]
                by = {}
                for sid, tid in (db.session.query(PlaidDeposit.id, PlaidDeposit.settles_deposit_id)
                                 .filter(PlaidDeposit.settles_deposit_id.in_(ids or [-1])).all()):
                    by.setdefault(tid, []).append(sid)
                d['logged_deposits'] = [{
                    'id': x.id, 'date': x.posted_at.isoformat() if x.posted_at else None,
                    'amount': float(x.amount or 0), 'description': x.description,
                    'settled_by': sorted(by.get(x.id, [])),
                } for x in logged]
        return d


class IncomeEvent(db.Model):
    """One actual payment received against an irregular income source — e.g. a realty
    commission check. Logged as it lands (variable amount, irregular date); the parent
    IncomeSource annualizes from the trailing 12 months of these."""
    __tablename__ = 'income_events'

    id = db.Column(db.Integer, primary_key=True)
    income_source_id = db.Column(db.Integer, db.ForeignKey('income_sources.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    gross_amount = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    description = db.Column(db.String(200))   # e.g. "123 Main St closing"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # The bank deposit(s) that settled this payment, if the money also arrived in a
    # connected account. No delete cascade on purpose: an event is a hand-written note and
    # a deposit is a bank record, so removing the note must not remove the record -- on
    # delete SQLAlchemy simply clears the link.
    deposits = db.relationship('PlaidDeposit', backref='income_event', lazy=True,
                               foreign_keys='PlaidDeposit.income_event_id')

    def settled_amount(self):
        """What of this payment has been matched to an actual deposit."""
        return round(sum(float(d.amount or 0) for d in (self.deposits or [])), 2)

    def to_dict(self):
        return {
            'id': self.id, 'income_source_id': self.income_source_id,
            'date': self.date.isoformat() if self.date else None,
            'gross_amount': float(self.gross_amount or 0), 'description': self.description,
            # So the UI can show a logged commission as reconciled against the cheque that
            # cleared, rather than as a second, unexplained copy of the same money.
            'deposit_ids': sorted(d.id for d in (self.deposits or []) if d.id),
            'settled_amount': self.settled_amount(),
        }


class RecurringBill(db.Model):
    """A recurring outflow (rent/mortgage, utilities, subscriptions, loan payments) for
    the budgeting module. Feeds the cash-flow calendar (bill-outs vs pay-ins) and the
    budget-vs-plan rollup. May link to a Debt (its minimum payment) or the account it's
    paid from."""
    __tablename__ = 'recurring_bills'

    # occurrences per year, for normalizing any frequency to a monthly figure.
    #
    # 'one_time' is 0 on purpose. A planned lump -- a card payoff, Christmas, a deductible --
    # is not part of the recurring monthly floor and must not raise it; it earns its place in
    # the cash-flow projection by falling on a date, not by pretending to be a monthly cost.
    FREQ_PER_YEAR = {'weekly': 52, 'biweekly': 26, 'semimonthly': 24, 'monthly': 12,
                     'quarterly': 4, 'semiannual': 2, 'annual': 1, 'one_time': 0}

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    name = db.Column(db.String(120), nullable=False)
    payee = db.Column(db.String(120))
    category = db.Column(db.String(50), default='other', index=True)
    amount = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    frequency = db.Column(db.String(15), default='monthly')
    next_due_date = db.Column(db.Date)
    due_day = db.Column(db.Integer)          # day-of-month convenience for monthly bills
    autopay = db.Column(db.Boolean, default=False)
    linked_debt_id = db.Column(db.Integer, db.ForeignKey('debts.id'))
    from_account_id = db.Column(db.Integer, db.ForeignKey('finance_accounts.id'))
    # The CARD this bill is charged to, when it is not paid from a bank account.
    #
    # Deliberately distinct from linked_debt_id, which they are easy to confuse:
    #   linked_debt_id  -- this bill IS the payment on that debt (the Amex bill -> Amex)
    #   paid_by_debt_id -- this bill is CHARGED TO that card (property tax -> Discover)
    # Opposite directions. Charging a bill to a card raises that card's balance; it is not
    # a payment against it. Conflating the two would book a new charge as debt service and
    # quietly shrink the balance it actually grew.
    paid_by_debt_id = db.Column(db.Integer, db.ForeignKey('debts.id'))
    active = db.Column(db.Boolean, default=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def monthly_amount(self):
        per_year = self.FREQ_PER_YEAR.get(self.frequency, 12)
        return round(float(self.amount or 0) * per_year / 12.0, 2)

    def paid_from(self):
        """'debt:<id>' | 'account:<id>' | None -- same shape SpendTransaction uses, because
        a FinanceAccount and a Debt can share an id and a bare number cannot say which."""
        if self.paid_by_debt_id:
            return 'debt:%d' % self.paid_by_debt_id
        if self.from_account_id:
            return 'account:%d' % self.from_account_id
        return None

    # Cadences that advance by whole calendar months, and how many months one step is.
    MONTH_STEPS = {'monthly': 1, 'quarterly': 3, 'semiannual': 6, 'annual': 12}

    def _intended_day(self, d):
        """The day of the month this bill is really due, taking `d` as its anchor.

        Normally `d`'s own day. The anchor is the date the bill is actually scheduled for
        and the more specific of the two, so it wins; due_day is consulted only to undo a
        CLAMP. If the anchor sits on the last day of its month and due_day falls later,
        the stored date is a short month's rendering of a later day, and stepping from it
        would hold the bill at the earlier day for good.

        due_day is deliberately NOT preferred outright. The two disagree on real data -- an
        Amex anchored to the 28th carrying a stale due_day of 2 -- and letting due_day win
        drew the first occurrence from the anchor and every later one from a different day,
        putting two payments five days apart in the projection. It also rewrote correct
        stored dates: a bill on the 17th with a stale due_day of 16 was moved to the 16th.

        Computed once from the anchor and then carried, never recomputed mid-sequence: a
        bill due on the 31st passes through a clamped 28th, and re-deriving the day there
        would read 28 as the intention and never return to 31.
        """
        if self.due_day:
            dd = min(int(self.due_day), 31)
            if dd > d.day and d.day == _last_day_of_month(d.year, d.month):
                return dd
        return d.day

    def _step(self, d, day=None):
        """One cadence step on from `d`.

        `day` is the day of the month the bill is really due, passed separately from `d`
        so that clamping cannot accumulate. Stepping a bill due on the 31st through a
        30-day month yields the 30th, and the old code took THAT as the base for the next
        step -- so one short month moved the bill a day earlier permanently, and February
        moved it three. The day is re-derived from `day` on every step instead.
        """
        freq = self.frequency
        if freq == 'weekly':
            return d + timedelta(days=7)
        if freq == 'biweekly':
            return d + timedelta(days=14)
        if freq == 'semimonthly':
            # Twice a month, on the 1st and the 15th.
            return (date(d.year, d.month, 15) if d.day < 15
                    else _add_one_month(date(d.year, d.month, 1)))
        y, m = _month_add(d.year, d.month, self.MONTH_STEPS.get(freq, 1))
        return _on_day(y, m, day or d.day)

    def _anchor(self, today=None):
        """The next due date to project from.

        A stored next_due_date that has already passed is rolled forward by the bill's own
        cadence until it is no longer behind. Nothing advances that field when a bill is
        simply paid on time, so it falls steadily behind -- every one of the sixteen bills
        on the household this was found on was stale, the worst by 56 days.

        That mattered for more than presentation. The projection asks for a bounded number
        of occurrences (`_occurrences_for`), and a date far enough in the past spends all
        of them before reaching today -- so the bill drops out of the forecast altogether
        rather than merely displaying an old date.

        A one-off is never rolled. A past one-off is finished, not overdue, and advancing
        it would resurrect a payoff that has already happened.
        """
        today = today or date.today()
        d = self.next_due_date
        if d is None:
            if not self.due_day:
                return None
            day = min(int(self.due_day), 31)
            d = _on_day(today.year, today.month, day)
            return d if d >= today else self._step(d, day)
        if self.frequency == 'one_time' or d >= today:
            return d
        day = self._intended_day(d)
        # Bounded. A weekly bill a decade stale is ~520 steps; a nonsense date far in the
        # past must not spin forever.
        for _ in range(1200):
            d = self._step(d, day)
            if d >= today:
                break
        return d

    def upcoming_due_dates(self, n=6, today=None):
        d = self._anchor(today=today)
        if not d:
            return []
        # A one-off happens once. Stepping it like a cadence would put a $2,800 card payoff
        # in every month of the projection and make the running balance fiction.
        if self.frequency == 'one_time':
            return [d]
        day = self._intended_day(d)
        out = []
        for _ in range(n):
            out.append(d)
            d = self._step(d, day)
        return out

    def to_dict(self):
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'name': self.name, 'payee': self.payee, 'category': self.category,
            'amount': float(self.amount or 0), 'frequency': self.frequency,
            'monthly_amount': self.monthly_amount(),
            'next_due_date': self.next_due_date.isoformat() if self.next_due_date else None,
            'due_day': self.due_day, 'autopay': bool(self.autopay),
            'linked_debt_id': self.linked_debt_id, 'from_account_id': self.from_account_id,
            'paid_by_debt_id': self.paid_by_debt_id, 'paid_from': self.paid_from(),
            'active': bool(self.active), 'notes': self.notes,
            'upcoming_due_dates': [d.isoformat() for d in self.upcoming_due_dates(3)],
        }


class BudgetCategory(db.Model):
    """A monthly budget limit for a spending category (or a savings target). Budget-vs-plan
    compares the limit against the recurring bills mapped to the same category (and, later,
    actual spend from receipts / bank sync)."""
    __tablename__ = 'budget_categories'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    category = db.Column(db.String(50), nullable=False)
    monthly_limit = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    kind = db.Column(db.String(15), default='expense')  # expense | savings | income
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'category': self.category, 'monthly_limit': float(self.monthly_limit or 0),
            'kind': self.kind, 'notes': self.notes,
        }


class EverydayTarget(db.Model):
    """What the household means to spend a month on one everyday line of the monthly budget.

    Not a BudgetCategory, because the two limits cover different things. A category limit is
    measured against everything in the category, bills included: 'transportation 1000' has a
    $650 truck payment inside it. An everyday target is only the part a person decides week
    to week, with the bills taken out. Keys are household_budget.GROUP_KEYS."""
    __tablename__ = 'everyday_targets'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    group_key = db.Column(db.String(20), nullable=False)
    monthly_target = db.Column(db.Numeric(12, 2, asdecimal=False), nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'group_key', name='uq_everyday_target'),
    )


class SpendTransaction(db.Model):
    """One actual spend (or refund). This is what turns the Budget card from
    limit-vs-committed into limit-vs-actual: _budget_rollup sums these per category for the
    month. Rows arrive three ways today — typed in by hand, imported from a bank CSV export,
    or pulled from a Phase 3 receipt (TaxDocument) — and a bank sync is the obvious fourth,
    which is why `source` and `external_id` exist now rather than later: external_id is the
    provider's own id (or, for CSV, a hash of the row) and is what stops a re-import from
    double-counting. Amount is positive for money out and negative for a refund/credit, so a
    category total is just a sum."""
    __tablename__ = 'spend_transactions'

    SOURCES = ('manual', 'csv', 'receipt', 'plaid')

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    posted_at = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.String(200), nullable=False)
    merchant = db.Column(db.String(160))
    category = db.Column(db.String(50), default='other', index=True)
    amount = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)  # + = out, - = refund
    account_id = db.Column(db.Integer, db.ForeignKey('finance_accounts.id'))
    # A purchase on a credit card draws from the CARD, not from a bank account, and a card
    # is a Debt rather than a FinanceAccount. With only account_id to point at, every card
    # transaction had a blank "from" — two thirds of an imported ledger. Exactly one of the
    # two is set.
    debt_id = db.Column(db.Integer, db.ForeignKey('debts.id'), index=True)
    source = db.Column(db.String(10), default='manual')     # manual|csv|receipt|plaid
    external_id = db.Column(db.String(120), index=True)     # dedupe key; NULL for manual rows
    # Plaid's own account id. Kept as the raw string rather than a foreign key so a
    # transaction stays attributed even if the PlaidAccount row is rebuilt on a re-sync —
    # the same reasoning as external_id. NULL for anything not from Plaid.
    plaid_account_id = db.Column(db.String(80), index=True)
    tax_document_id = db.Column(db.Integer, db.ForeignKey('tax_documents.id'))
    # Where a TRANSFER landed. account_id/debt_id say where the money left; these say where
    # it arrived, and only a row in the 'transfer' category sets them.
    #
    # Without a destination a transfer is indistinguishable from a purchase, and the totals
    # showed it: moving savings to checking and then paying a card read as tens of thousands
    # of spending in a month, because the same dollars were counted on the way out of every
    # account they passed through. A transfer is not spending -- it is the same money in a
    # different place -- so these rows are excluded from category totals entirely.
    to_account_id = db.Column(db.Integer, db.ForeignKey('finance_accounts.id'))
    to_debt_id = db.Column(db.Integer, db.ForeignKey('debts.id'))
    pending = db.Column(db.Boolean, default=False)
    # A purchase paid once and used up over months: a propane prebuy for the winter, a bulk
    # feed order that lasts a season. Counted in full against the month it cleared, it spikes
    # that month's budget and leaves the months it actually feeds looking cheap. With a spread
    # the BUDGET takes an equal share in each month covered. The cash-flow ledger and the tax
    # books keep the payment date -- the money really left that day, and the return is on the
    # cash method.
    #   spread_months -- NULL (or 1) counts in the month paid
    #   spread_start  -- first month covered, stored as the 1st; NULL = the month paid.
    #                    A prebuy paid in September for October-March starts in October.
    spread_months = db.Column(db.Integer)
    spread_start = db.Column(db.Date)
    # The inbound half this outflow was matched to when it was recognised as a transfer. Kept
    # after the match rather than only used during it: it is what lets a user's undo stick --
    # a row that was paired and then put back to spending is never paired again -- and what
    # stops one deposit being claimed by two outflows.
    paired_deposit_id = db.Column(db.Integer, db.ForeignKey('plaid_deposits.id'), index=True)
    # The card's own row for this same purchase, when a PayPal row repeats it -- see
    # _file_wallet_repeats. No foreign key: the bank retires a pending row and sends the
    # posted one under a new id, and a constraint would fail the whole sync over it.
    # repeat_category is what the row was filed under before, so letting go restores it.
    # full_amount is set when the card paid only PART of it: the price PayPal reported,
    # while `amount` holds the share that came out of the PayPal balance.
    repeat_of_id = db.Column(db.Integer, index=True)
    repeat_category = db.Column(db.String(50))
    full_amount = db.Column(db.Numeric(12, 2, asdecimal=False))
    # When this payment was taken off the balance of a hand-tracked debt. The marker is
    # what makes it idempotent: a re-sync re-reads the same transaction, and without it
    # every sync would pay the loan down again.
    debt_applied_at = db.Column(db.DateTime)
    # Set the moment a person chooses the category themselves. The sync overwrites
    # category on every `modified` transaction Plaid sends -- and it sends one whenever a
    # charge goes from pending to posted or the merchant name gets enriched -- so without
    # this a hand-correction survives only until the next routine update, silently.
    category_locked = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Postgres treats NULLs as distinct, so hand-entered rows (external_id NULL) never collide
    # with each other while an imported row can only land once per user.
    __table_args__ = (
        db.UniqueConstraint('user_id', 'external_id', name='uq_spend_user_external'),
        db.Index('ix_spend_user_posted', 'user_id', 'posted_at'),
    )

    def transfer_to(self):
        """'debt:<id>' | 'account:<id>' | None -- the destination, in the same shape
        paid_from uses for the source."""
        if self.to_debt_id:
            return 'debt:%d' % self.to_debt_id
        if self.to_account_id:
            return 'account:%d' % self.to_account_id
        return None

    def spread_first_month(self):
        d = self.spread_start or self.posted_at
        return date(d.year, d.month, 1)

    def spread_last_month(self):
        first = self.spread_first_month()
        idx = first.year * 12 + first.month - 1 + int(self.spread_months or 1) - 1
        return date(idx // 12, idx % 12 + 1, 1)

    def spread_share(self, month_start):
        """This purchase's share of the budget for the month beginning `month_start`.

        Equal shares, with the last month taking the rounding so the shares always add back
        to exactly what was paid -- $1,000 over three months is 333.33, 333.33, 333.34, not
        three 333.33s that quietly lose a cent.
        """
        amt = float(self.amount or 0)
        n = int(self.spread_months or 1)
        if n <= 1:
            p = self.posted_at
            return amt if (p.year, p.month) == (month_start.year, month_start.month) else 0.0
        first = self.spread_first_month()
        idx = (month_start.year * 12 + month_start.month) - (first.year * 12 + first.month)
        if idx < 0 or idx >= n:
            return 0.0
        base = round(amt / n, 2)
        return round(amt - base * (n - 1), 2) if idx == n - 1 else base

    def to_dict(self):
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id,
            'posted_at': self.posted_at.isoformat() if self.posted_at else None,
            'description': self.description, 'merchant': self.merchant,
            'category': self.category, 'amount': float(self.amount or 0),
            'account_id': self.account_id, 'debt_id': self.debt_id,
            'paid_from': ('debt:%d' % self.debt_id) if self.debt_id
                         else (('account:%d' % self.account_id) if self.account_id else ''),
            'source': self.source,
            'external_id': self.external_id, 'plaid_account_id': self.plaid_account_id,
            'tax_document_id': self.tax_document_id,
            'pending': bool(self.pending), 'notes': self.notes,
            'paired_deposit_id': self.paired_deposit_id,
            'repeat_of_id': self.repeat_of_id,
            'full_amount': self.full_amount,
            'spread_months': int(self.spread_months) if (self.spread_months or 1) > 1 else None,
            'spread_start': self.spread_first_month().strftime('%Y-%m') if (self.spread_months or 1) > 1 else None,
            'spread_end': self.spread_last_month().strftime('%Y-%m') if (self.spread_months or 1) > 1 else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'to_account_id': self.to_account_id, 'to_debt_id': self.to_debt_id,
            'transfer_to': self.transfer_to(),
        }


class RecurringDecision(db.Model):
    """What the user decided about a DETECTED recurring charge.

    Detections themselves are deliberately not stored. They are recomputed from the ledger
    on every request, because a saved detection goes stale the moment a transaction is
    added, recategorized or deleted — and a stale "you have an undeclared subscription" is
    worse than saying nothing. What IS worth keeping is the judgement: dismissed, or already
    covered by a bill the matcher could not see. Keyed by merchant_key rather than by a
    detection id, since the key is precisely the part that survives a recompute.

    Per-user, not per-household: one partner deciding a charge is fine should not silence
    it in the other's overview.
    """
    __tablename__ = 'recurring_decisions'

    DECISIONS = ('dismissed', 'linked')

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    merchant_key = db.Column(db.String(120), nullable=False)
    decision = db.Column(db.String(12), nullable=False)       # dismissed | linked
    bill_id = db.Column(db.Integer, db.ForeignKey('recurring_bills.id'))
    note = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id', 'merchant_key',
                                          name='uq_recurring_decision'),)

    def to_dict(self):
        return {'id': self.id, 'merchant_key': self.merchant_key,
                'decision': self.decision, 'bill_id': self.bill_id, 'note': self.note}


class PlaidItem(db.Model):
    """A financial institution the user has connected through Plaid.

    The access_token is a long-lived bearer credential for someone's bank account, so it is
    stored ONLY as ciphertext (plaid_client.encrypt_token) with the key held in the
    environment rather than the database — losing a dump therefore does not hand over
    anyone's bank connection. `to_dict` never returns it in any form.

    `cursor` is the /transactions/sync cursor. It is what makes syncing incremental: Plaid
    returns only what changed since the cursor, so a re-sync is cheap and cannot
    double-count.
    """
    __tablename__ = 'plaid_items'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    item_id = db.Column(db.String(80), nullable=False, index=True)      # Plaid's item id
    institution_id = db.Column(db.String(60))
    institution_name = db.Column(db.String(160))
    # What the INSTITUTION offers, from /institutions/get_by_id. Cached because it answers
    # a question no error message can: Plaid returns PRODUCTS_NOT_SUPPORTED both when an
    # institution genuinely cannot do something and when the Item was simply linked
    # without asking for it, and only the second is fixable by the user. Plaid's own
    # guidance is to consult the institution directory to tell them apart.
    #
    # Without it, Kraken -- which offers investments but no liabilities -- would be
    # reported as "needs re-authentication" for liabilities every six hours forever, a
    # signal that can never clear. That is how a warning becomes noise.
    #
    # It is a directory lookup, not a billed product, and 338 bytes without the optional
    # metadata against 6,221 with it, so it is refreshed freely.
    institution_products = db.Column(JSON)
    institution_products_at = db.Column(db.DateTime)
    # Deleting a connection has to take its accounts with it. PlaidAccount.item_id is a
    # NOT NULL foreign key with no cascade, so `db.session.delete(item)` raised
    # ForeignKeyViolation on plaid_accounts_item_id_fkey -- which meant NO institution
    # holding any account could ever be disconnected. Latent since the feature was
    # written, and only found when a duplicate SoFi connection needed removing.
    #
    # An account has no meaning apart from its connection, so delete-orphan is the honest
    # relationship. Imported transactions are deliberately NOT swept up: they are the
    # user's spending history and plaid_account_id is a plain string, not a foreign key,
    # so they survive the disconnect exactly as plaid_disconnect promises.
    accounts = db.relationship('PlaidAccount', lazy=True, cascade='all, delete-orphan',
                               passive_deletes=False)
    access_token_enc = db.Column(db.LargeBinary, nullable=False)        # Fernet ciphertext
    cursor = db.Column(db.Text)                                         # transactions/sync
    status = db.Column(db.String(30), default='active')  # active | login_required | error
    last_error = db.Column(db.String(255))
    # Plaid's error_code, not just its prose. Five call sites in app.py and one in the
    # sync job all stored str(e) and threw e.code away, which left nothing to branch on:
    # the UI could only test status == 'login_required', so an Item broken any other way
    # offered no way to fix it. That is how a healthy connection came to be re-linked from
    # scratch -- the only button on offer was "+ Connect a bank".
    last_error_code = db.Column(db.String(60))
    # Set when this connection replaced a dead one and took over its records. Plaid's
    # transaction ids are per Item, so the replacement's first full replay delivers the
    # whole history again under ids the ledger has never seen -- 47 rows and 31 deposits
    # the first time it happened. _plaid_sync_item uses this to know that history dated
    # before what the account already holds is not new.
    adopted_at = db.Column(db.DateTime)
    last_synced_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id', 'item_id', name='uq_plaid_user_item'),)

    def recovery(self):
        """What the user can do about this connection: 'reconnect', 'relink' or None.

        'reconnect' means Plaid Link in update mode, which repairs this very Item and
        keeps its token, its transaction ids and therefore its history. 'relink' means
        the Item is gone and only a new connection will do -- which duplicates the ledger
        unless the exchange adopts the old records, so the two belong together.

        A healthy Item returns None here. Wanting to ADD a product to a working
        connection is also an update-mode job, but it is an intention rather than a
        fault, so the UI offers that separately instead of dressing it up as an error.
        """
        if self.status not in ('error', 'login_required'):
            return None
        from plaid_client import item_recovery
        rec = item_recovery(self.last_error_code)
        if rec:
            return rec
        # Rows that predate last_error_code, and the sync job's own shorthand, both
        # express "needs re-authentication" as the status alone.
        return 'reconnect' if self.status == 'login_required' else None

    def supports(self, product):
        """Does the institution offer this product? True, False, or None for unknown.

        None is a real answer and not a convenience. An Item linked before this column
        existed carries no capability list, and treating that as False would silently
        stop asking for data the institution may well have. Unknown means "try it and
        find out", which is the only one of the three that cannot lose data.
        """
        prods = self.institution_products
        if not prods:
            return None
        return product in prods

    def to_dict(self):
        """Metadata only — the access token never leaves the server in any form."""
        return {
            'id': self.id, 'item_id': self.item_id,
            'institution_id': self.institution_id,
            'institution_name': self.institution_name or 'Connected account',
            'status': self.status, 'last_error': self.last_error,
            'last_error_code': self.last_error_code,
            'recovery': self.recovery(),
            'has_cursor': bool(self.cursor),
            'adopted_at': self.adopted_at.isoformat() if self.adopted_at else None,
            'institution_products': list(self.institution_products or []),
            'last_synced_at': self.last_synced_at.isoformat() if self.last_synced_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class PlaidAccount(db.Model):
    """One account inside a connected institution.

    A PlaidItem is a login, not an account: connecting Chase can bring back a checking
    account and two credit cards at once. Without this row they collapse into a single
    "connection" and every transaction from all three lands in one undifferentiated pile.

    It deliberately does NOT become a FinanceAccount or a Debt on its own. People have
    usually already entered those by hand, and auto-creating would duplicate the card they
    are already tracking — with a different balance. Instead each row can be LINKED to an
    existing record, and once linked the balance and credit limit are refreshed from the
    bank, which is the point: a hand-typed balance is stale the moment it is saved.
    """
    __tablename__ = 'plaid_accounts'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    item_id = db.Column(db.Integer, db.ForeignKey('plaid_items.id'), nullable=False, index=True)
    account_id = db.Column(db.String(80), nullable=False, index=True)   # Plaid's id
    name = db.Column(db.String(160))
    official_name = db.Column(db.String(200))
    mask = db.Column(db.String(10))              # last 4, the only way to tell two cards apart
    type = db.Column(db.String(30))              # depository | credit | loan | investment
    subtype = db.Column(db.String(40))           # checking | savings | credit card | ...
    current_balance = db.Column(db.Numeric(15, 2, asdecimal=False))
    available_balance = db.Column(db.Numeric(15, 2, asdecimal=False))
    credit_limit = db.Column(db.Numeric(15, 2, asdecimal=False))
    currency = db.Column(db.String(5))
    # Where this account's figures should land, if anywhere. At most one is set; all NULL
    # simply means "seen but not linked to anything yet".
    linked_account_id = db.Column(db.Integer, db.ForeignKey('finance_accounts.id'))
    linked_debt_id = db.Column(db.Integer, db.ForeignKey('debts.id'))
    # An investment account belongs to the portfolio module, not to FinanceAccount, so
    # offering only the latter left the account actually being managed missing from the
    # list. Linking one never OVERWRITES it: a PortfolioAccount's value is holdings times
    # price, and a single bank balance cannot express that. It is compared instead — a gap
    # means a position or some cash is untracked, which is worth knowing.
    linked_portfolio_id = db.Column(db.Integer, db.ForeignKey('portfolio_accounts.id'))
    last_refreshed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'account_id', name='uq_plaid_account'),
    )

    def display_name(self):
        base = self.official_name or self.name or 'Account'
        return '%s ...%s' % (base, self.mask) if self.mask else base

    def is_credit(self):
        return (self.type or '') == 'credit'

    def is_debt(self):
        """Money owed: a card or a loan. A Plaid mortgage is type 'loan', not 'credit', so
        is_credit alone offered it a pool of bank accounts to link to and no debts at all."""
        return (self.type or '') in ('credit', 'loan')

    def is_investment(self):
        return (self.type or '') in ('investment', 'brokerage')

    def to_dict(self):
        return {
            'id': self.id, 'item_id': self.item_id, 'account_id': self.account_id,
            'name': self.name, 'official_name': self.official_name, 'mask': self.mask,
            'display_name': self.display_name(),
            'type': self.type, 'subtype': self.subtype,
            'current_balance': float(self.current_balance) if self.current_balance is not None else None,
            'available_balance': float(self.available_balance) if self.available_balance is not None else None,
            'credit_limit': float(self.credit_limit) if self.credit_limit is not None else None,
            'currency': self.currency,
            'linked_account_id': self.linked_account_id,
            'linked_debt_id': self.linked_debt_id,
            'linked_portfolio_id': self.linked_portfolio_id,
            'is_credit': self.is_credit(),
            'is_debt': self.is_debt(),
            'is_investment': self.is_investment(),
            'last_refreshed_at': self.last_refreshed_at.isoformat() if self.last_refreshed_at else None,
        }


class MileageLog(db.Model):
    """One business drive, for the standard mileage deduction.

    The IRS wants a record kept at or near the time of the drive: the date, where, why, and
    how far. A year-end guess from memory is exactly what an audit throws out, so each trip
    is its own row with its purpose, not a monthly total.

    `miles` is the distance one way; `round_trip` doubles it. Odometer readings are optional
    -- when both are given the distance is taken from them rather than typed.
    """
    __tablename__ = 'mileage_logs'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    trip_date = db.Column(db.Date, nullable=False, index=True)
    miles = db.Column(db.Numeric(8, 1, asdecimal=False), nullable=False)
    round_trip = db.Column(db.Boolean, default=False)
    start_odometer = db.Column(db.Numeric(9, 1, asdecimal=False))
    end_odometer = db.Column(db.Numeric(9, 1, asdecimal=False))
    origin = db.Column(db.String(160))
    destination = db.Column(db.String(160))
    purpose = db.Column(db.String(200), nullable=False)
    vehicle = db.Column(db.String(80))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def total_miles(self):
        return round(float(self.miles or 0) * (2 if self.round_trip else 1), 1)

    def to_dict(self):
        return {
            'id': self.id, 'entity_id': self.entity_id, 'share_level': self.share_level or 'none',
            'trip_date': self.trip_date.isoformat() if self.trip_date else None,
            'miles': float(self.miles or 0), 'round_trip': bool(self.round_trip),
            'total_miles': self.total_miles(),
            'start_odometer': None if self.start_odometer is None else float(self.start_odometer),
            'end_odometer': None if self.end_odometer is None else float(self.end_odometer),
            'origin': self.origin, 'destination': self.destination, 'purpose': self.purpose,
            'vehicle': self.vehicle, 'notes': self.notes,
        }


class PlaidDeposit(db.Model):
    """Money arriving in a connected account.

    These used to be counted and thrown away — "7 deposits skipped (income is tracked
    separately)". That message is right for a paycheck and wrong for everything else, and on
    a CREDIT CARD it is exactly backwards: a credit there is a payment TO the card, the
    inward half of a transfer whose outward half was already imported as spending. Discarding
    them made the pairing impossible and left the income estimate with nothing to be checked
    against.

    So they are kept, in their own table rather than in the spending ledger, because they are
    not spending and must never be summed into it. `kind` records what the deposit looks
    like; the classification is deliberately re-derivable, since Plaid's category can change
    under us and a stored verdict would go stale.
    """
    __tablename__ = 'plaid_deposits'

    # own_account: money from another of the owner's accounts that this ledger does not
    # carry -- a brokerage sale swept to checking, a crypto withdrawal. It IS a transfer
    # between their own accounts, but its other half lives in a brokerage, never in the
    # spending ledger, so _pair_transfers can never find it and the arrivals queue would
    # list it forever as outside money. The only way out the queue offered was tying it
    # to an income source, which would have filed $2,852.16 of stock-sale proceeds as pay.
    KINDS = ('income', 'card_payment', 'transfer_in', 'own_account', 'refund', 'unknown')
    # external_id is NOT NULL and unique per user because it is Plaid's own id and is what
    # stops a re-sync double-counting. A hand-entered row has no such id, so it gets a
    # generated one under this prefix -- which also makes "did a person type this?" a
    # prefix test rather than a join.
    MANUAL_DEPOSIT_PREFIX = 'manual:'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    external_id = db.Column(db.String(120), nullable=False, index=True)   # plaid:<txn id>
    plaid_account_id = db.Column(db.String(80), index=True)
    posted_at = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.String(200))
    merchant = db.Column(db.String(160))
    amount = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)   # positive = money in
    pfc_primary = db.Column(db.String(40))
    pfc_detailed = db.Column(db.String(80))
    kind = db.Column(db.String(15), default='unknown', index=True)
    # Set when the user attributes a deposit to a declared income source, which is what
    # turns an estimate into a measured figure.
    income_source_id = db.Column(db.Integer, db.ForeignKey('income_sources.id'))
    # The IncomeEvent this deposit settles, when the same money was recorded twice.
    #
    # A commission is earned on one date and its cheque clears on another, so the household
    # records it both ways: "Hume blvd, $1,690.40" logged the day it was earned, and a
    # "Mobile Check Deposit" of $1,690.40 five days later. Both are worth keeping -- one is
    # when it was earned and for what, the other is when it landed and in which account --
    # but they are ONE piece of money, and nothing said so. The only thing stopping the
    # books counting it twice was the deposit being mislabelled `transfer_in`, which is a
    # lie about a commission cheque and would have come undone the moment anyone fixed it.
    #
    # Tying them records the relationship and makes the de-duplication explicit: a tied
    # deposit is not counted again, because its event already is. See
    # IncomeSource._deposits_received_between.
    income_event_id = db.Column(db.Integer, db.ForeignKey('income_events.id'), index=True)
    # Which book this income belongs to, when it is not simply the book of the income
    # source. Income used to take its book ENTIRELY from its source, so a deposit with no
    # source had no book and every one of them piled up as unassigned -- and there was no
    # way to say otherwise, because this column did not exist.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    # plaid | manual. Hand-entered income (a farm sale, a commission cheque) has no Plaid
    # transaction behind it and must not be deleted by a re-sync.
    source = db.Column(db.String(10), default='plaid')
    # The HAND-ENTERED deposit this bank deposit settles, when the same money was recorded
    # both ways. income_event_id covers a payment logged as an IncomeEvent, but the farm
    # logs egg money as hand-entered deposits, so a $36.00 bank transfer for eggs already
    # entered as "Egg sales" $36.00 had nothing to tie to. The only filing the deposit form
    # offered was naming the income source, and that would have counted the eggs twice.
    # As with an event, the hand entry is the side that counts. Deliberately not a foreign
    # key: it points into this same table, and deleting the hand entry clears the link
    # instead (finance_modify_deposit), so the bank deposit then counts in its place.
    settles_deposit_id = db.Column(db.Integer, index=True)
    # Set when a person chooses the kind. Every re-delivery of a transaction re-ran the
    # classifier over it, so 'refund' and 'own_account' -- which the classifier never
    # returns -- reverted on the next `modified` or backfill, and the deposit went back
    # into the arrivals queue as if nobody had ever said what it was.
    kind_locked = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def is_manual(self):
        """A person typed this in, rather than the bank feed delivering it."""
        return (self.source == 'manual'
                or (self.external_id or '').startswith(self.MANUAL_DEPOSIT_PREFIX))

    __table_args__ = (
        db.UniqueConstraint('user_id', 'external_id', name='uq_plaid_deposit'),
        db.Index('ix_deposit_user_date', 'user_id', 'posted_at'),
    )

    def to_dict(self):
        return {
            'id': self.id, 'external_id': self.external_id,
            'plaid_account_id': self.plaid_account_id,
            'posted_at': self.posted_at.isoformat() if self.posted_at else None,
            'description': self.description, 'merchant': self.merchant,
            'amount': float(self.amount or 0), 'kind': self.kind,
            'pfc_primary': self.pfc_primary, 'pfc_detailed': self.pfc_detailed,
            'income_source_id': self.income_source_id,
            'income_event_id': self.income_event_id,
            'settles_deposit_id': self.settles_deposit_id,
            'kind_locked': bool(self.kind_locked),
            'entity_id': self.entity_id, 'source': self.source or 'plaid',
        }


class TaxDocument(db.Model):
    """A stored tax document or receipt. File bytes live in Postgres (bytea) rather than a
    filesystem because the app's PVC is ReadWriteOnce — a shared disk across the 3 pods is
    unsafe, but a Postgres blob is multi-pod-correct for small PDFs/images. `extracted` holds
    the AI-read fields; wages/fed_withheld feed the income-tax estimate; amount/merchant/
    category/deductible are for receipts (which also feed budget actuals + deductions)."""
    __tablename__ = 'tax_documents'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Household sharing. 'none' keeps a record private to its owner; 'view' lets household
    # members see it; 'edit' lets them change it. Per-record rather than all-or-nothing,
    # because "my spouse sees the joint checking but not my personal card" is the normal
    # case, not the exotic one.
    share_level = db.Column(db.String(10), default='none')   # none | view | edit
    # Which set of books this belongs to (personal / household / the farm). Nullable and
    # unused by reporting yet — see Entity.
    entity_id = db.Column(db.Integer, db.ForeignKey('entities.id'), index=True)
    tax_year = db.Column(db.Integer, index=True)
    doc_type = db.Column(db.String(20), default='other')  # W2|1099-*|1098|receipt|other
    issuer = db.Column(db.String(160))       # employer / payer / merchant
    filename = db.Column(db.String(255))
    content_type = db.Column(db.String(80))
    size = db.Column(db.Integer)
    data = db.Column(db.LargeBinary)         # file bytes, encrypted at rest (see below)
    # False only for rows written before encryption existed. Kept rather than assumed so a
    # historical document stays readable during the backfill instead of failing to decrypt.
    data_encrypted = db.Column(db.Boolean, default=False)
    extracted = db.Column(JSON)              # AI-extracted structured fields (as read)
    # Key figures used by the income-tax estimate (W2/1099):
    wages = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    fed_withheld = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    # Receipt fields:
    amount = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    merchant = db.Column(db.String(160))
    # The last four digits of the card used, read off the receipt. This is what ties a
    # receipt to the ACCOUNT it was paid from: two connected Visas are indistinguishable by
    # amount alone, and a last4 matching no connected card is positive evidence that the
    # purchase is not in the bank feed at all, rather than a failure to find it.
    card_last4 = db.Column(db.String(4))
    # When the purchase happened, as opposed to when the photo was uploaded. The extractor
    # was already being asked for this and the answer was being discarded, so receipts were
    # dated by upload — which puts one photographed a week later well outside any sane
    # matching window for the transaction it belongs to.
    purchase_date = db.Column(db.Date)
    category = db.Column(db.String(50))
    deductible = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        """Metadata only — never ships the file bytes (download via the dedicated route)."""
        return {
            'share_level': self.share_level or 'none',
            'entity_id': self.entity_id,
            'id': self.id, 'tax_year': self.tax_year, 'doc_type': self.doc_type,
            'issuer': self.issuer, 'filename': self.filename, 'content_type': self.content_type,
            'size': self.size, 'extracted': self.extracted or {},
            'wages': float(self.wages or 0), 'fed_withheld': float(self.fed_withheld or 0),
            'amount': float(self.amount or 0), 'merchant': self.merchant,
            'card_last4': self.card_last4,
            'purchase_date': self.purchase_date.isoformat() if self.purchase_date else None,  # noqa
            'category': self.category, 'deductible': bool(self.deductible), 'notes': self.notes,
            'uploaded_at': self.uploaded_at.isoformat() if self.uploaded_at else None,
        }


class TaxProfile(PayrollDeferralMixin, db.Model):
    """The household facts a tax estimate needs and income alone cannot supply.

    Without this the estimator assumed married-filing-jointly, no dependents, no pre-tax
    retirement, no credits and no state tax — so it produced a number that was wrong for
    almost everyone. One row per user; absent means "assume the defaults below".

    `ytd_federal_withheld` + `ytd_as_of` exist because during the tax year there is no W-2:
    a September estimate has no document to read withholding from, so it reported $0
    withheld and claimed the entire year's tax was owed. A YTD figure off a recent paystub
    is the only ground truth available mid-year.
    """
    __tablename__ = 'tax_profiles'

    FILING_STATUSES = ('single', 'mfj', 'mfs', 'hoh', 'qss')

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False,
                        unique=True, index=True)
    filing_status = db.Column(db.String(10), default='single')

    # Dependents drive the child tax credit ($2k+ each) and the other-dependent credit
    # ($500 each) — between them the single largest omission in the old estimate.
    dependents_under_17 = db.Column(db.Integer, default=0)
    dependents_other = db.Column(db.Integer, default=0)

    # Pre-tax payroll deductions reduce taxable wages before any bracket applies.
    # Retirement can be entered either way because payroll works in percentages — people
    # know "6% of my paycheck", not "$9,240 a year" — and a percentage stays correct when
    # their salary changes, where a dollar figure silently goes stale.
    #
    # Traditional and Roth are stored separately because only TRADITIONAL reduces taxable
    # wages. Roth is post-tax: it comes out of the same paycheck and feels identical to the
    # employee, but treating a 6% deferral as fully pre-tax when half of it is Roth
    # understates the tax bill by thousands.
    pretax_retirement_mode = db.Column(db.String(10), default='amount')   # amount | percent
    pretax_retirement_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    pretax_retirement_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    roth_retirement_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    roth_retirement_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    # Employer match. Has NO effect on the tax estimate — it was never part of the
    # employee's wages — but it is real compensation, and contributing below the match
    # threshold is free money left behind, which is worth flagging.
    #
    # Real plans are tiered, not a single rate up to a cap: "100% of the first 3%, 20% of
    # the next 2%, 10% of the next 1%" is an ordinary schedule and cannot be expressed as
    # one rate. Stored as an ordered list of {employee_pct, match_pct} bands, which is how
    # the plan document reads ("First 3%", "Next 2%") so it can be transcribed directly.
    # A simple "100% of the first 6%" is just a single-band schedule.
    # Money paid above the debt minimums each month. It lives on the tax profile because
    # that is already the per-user financial-settings record; a second settings table for
    # one number would be worse than the slightly odd home.
    debt_extra_monthly = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    employer_match_tiers = db.Column(JSON)      # [{"employee_pct": 3, "match_pct": 100}, ...]
    # Legacy flat fields. Retained so existing rows keep working and are treated as a
    # one-band schedule; the tier list wins when present.
    employer_match_rate_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    employer_match_limit_pct = db.Column(db.Numeric(5, 2, asdecimal=False), default=0)
    pretax_other_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)

    # A full itemized TOTAL, when someone would rather type the Schedule A bottom line. Zero
    # means "compute it" from the pieces below, which is the normal case now.
    itemized_deductions = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    other_credits_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)

    # The pieces of a return the ledger cannot see. Each maps to one line people can copy
    # off last year's forms, which is how they will actually be filled in.
    #   mortgage_interest_annual   -- Form 1098 box 1. Zero = estimate from the mortgage.
    #   other_taxes_annual         -- vehicle registration and other state/local taxes;
    #                                 property tax comes from the tax bills.
    #   charitable_annual          -- cash gifts.
    #   qualified_overtime_annual  -- the premium half of overtime (Schedule 1-A).
    #   car_loan_interest_annual   -- new, US-assembled vehicle financed after 2024 only.
    mortgage_interest_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    other_taxes_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    charitable_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    qualified_overtime_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    car_loan_interest_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    # Farm / business (Schedule F and C). business_net_annual is NULL until someone sets it,
    # and NULL means "use the books" -- a stated loss of zero is a real figure and must not
    # be mistaken for "not entered".
    #
    # business_mortgage_interest_annual is the share of home mortgage interest claimed on a
    # farm or business schedule. It exists because a 2025 return deducted the same $11,890
    # on BOTH Schedule A and Schedule F: the carve-out is subtracted from the personal
    # mortgage interest so the one payment can only ever be deducted once.
    business_net_annual = db.Column(db.Numeric(12, 2, asdecimal=False))
    business_mortgage_interest_annual = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)

    state = db.Column(db.String(2), default='MI')
    state_tax_rate = db.Column(db.Numeric(5, 3, asdecimal=False), default=4.25)
    state_exemption_per_person = db.Column(db.Numeric(10, 2, asdecimal=False), default=5600)

    # Mid-year ground truth, read off a paystub.
    ytd_federal_withheld = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    ytd_state_withheld = db.Column(db.Numeric(12, 2, asdecimal=False), default=0)
    ytd_as_of = db.Column(db.Date)

    notes = db.Column(db.Text)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # retirement_annual / roth_annual / match_tiers and the rest now come from
    # PayrollDeferralMixin, shared with IncomeSource. They remain here as the FALLBACK for a
    # profile filled in before those fields existed on the income itself.

    def household_size(self):
        filers = 2 if self.filing_status in ('mfj', 'qss') else 1
        return filers + int(self.dependents_under_17 or 0) + int(self.dependents_other or 0)

    def to_dict(self):
        return {
            'filing_status': self.filing_status or 'single',
            'dependents_under_17': int(self.dependents_under_17 or 0),
            'dependents_other': int(self.dependents_other or 0),
            'pretax_retirement_mode': self.pretax_retirement_mode or 'amount',
            'pretax_retirement_annual': float(self.pretax_retirement_annual or 0),
            'pretax_retirement_pct': float(self.pretax_retirement_pct or 0),
            'roth_retirement_annual': float(self.roth_retirement_annual or 0),
            'roth_retirement_pct': float(self.roth_retirement_pct or 0),
            'debt_extra_monthly': float(self.debt_extra_monthly or 0),
            'employer_match_tiers': [{'employee_pct': w, 'match_pct': m}
                                     for w, m in self.match_tiers()],
            'full_match_pct': self.full_match_pct(),
            'deferral_for_full_match': self.deferral_for_full_match(),
            'employer_match_rate_pct': float(self.employer_match_rate_pct or 0),
            'employer_match_limit_pct': float(self.employer_match_limit_pct or 0),
            'pretax_other_annual': float(self.pretax_other_annual or 0),
            'itemized_deductions': float(self.itemized_deductions or 0),
            'other_credits_annual': float(self.other_credits_annual or 0),
            'mortgage_interest_annual': float(self.mortgage_interest_annual or 0),
            'other_taxes_annual': float(self.other_taxes_annual or 0),
            'charitable_annual': float(self.charitable_annual or 0),
            'qualified_overtime_annual': float(self.qualified_overtime_annual or 0),
            'car_loan_interest_annual': float(self.car_loan_interest_annual or 0),
            'business_net_annual': (None if self.business_net_annual is None
                                    else float(self.business_net_annual)),
            'business_mortgage_interest_annual': float(self.business_mortgage_interest_annual or 0),
            'state': self.state or 'MI',
            'state_tax_rate': float(self.state_tax_rate or 0),
            'state_exemption_per_person': float(self.state_exemption_per_person or 0),
            'ytd_federal_withheld': float(self.ytd_federal_withheld or 0),
            'ytd_state_withheld': float(self.ytd_state_withheld or 0),
            'ytd_as_of': self.ytd_as_of.isoformat() if self.ytd_as_of else None,
            'household_size': self.household_size(),
            'notes': self.notes,
        }


class AIInsight(db.Model):
    """Cached AI read. Keyed by (user_id, kind, input_hash) where input_hash covers the
    model + system + facts, so an unchanged request within its TTL is served from here
    instead of re-calling the (paid) model. This is the main AI cost control — most page
    views hit the cache and spend nothing."""
    __tablename__ = 'ai_insights'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    kind = db.Column(db.String(40), nullable=False, index=True)  # finance_outlook|tax|budget|portfolio|sop|...
    input_hash = db.Column(db.String(64), nullable=False, index=True)  # sha256(model|system|facts)
    engine = db.Column(db.String(20))   # claude|gemini|local
    model = db.Column(db.String(60))
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, index=True)

    __table_args__ = (db.Index('ix_ai_insights_lookup', 'user_id', 'kind', 'input_hash'),)

    def to_dict(self):
        return {
            'read': self.content, 'engine': self.engine, 'model': self.model,
            'cached': True, 'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class DiscussionThread(db.Model):
    """Community discussion threads"""
    __tablename__ = 'discussion_threads'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    symbol = db.Column(db.String(10), index=True)
    category = db.Column(db.String(30), default='general', index=True)  # general, analysis, news, options, crypto
    pinned = db.Column(db.Boolean, default=False)
    locked = db.Column(db.Boolean, default=False)
    upvotes = db.Column(db.Integer, default=0)
    views = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    author = db.relationship('User', backref='threads', lazy=True)
    replies = db.relationship('ThreadReply', backref='thread', lazy=True, cascade='all, delete-orphan',
                             order_by='ThreadReply.created_at.asc()')
    
    def to_dict(self, include_replies=False):
        d = {
            'id': self.id,
            'user_id': self.user_id,
            'author_name': self.author.name if self.author else 'Unknown',
            'author_picture': self.author.picture_url if self.author else None,
            'title': self.title,
            'body': self.body,
            'symbol': self.symbol,
            'category': self.category,
            'pinned': self.pinned,
            'locked': self.locked,
            'upvotes': self.upvotes,
            'views': self.views,
            'reply_count': len(self.replies) if self.replies else 0,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_replies:
            d['replies'] = [r.to_dict() for r in self.replies]
        return d


class ThreadReply(db.Model):
    """Replies to discussion threads"""
    __tablename__ = 'thread_replies'
    
    id = db.Column(db.Integer, primary_key=True)
    thread_id = db.Column(db.Integer, db.ForeignKey('discussion_threads.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    upvotes = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    author = db.relationship('User', backref='replies', lazy=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'thread_id': self.thread_id,
            'user_id': self.user_id,
            'author_name': self.author.name if self.author else 'Unknown',
            'author_picture': self.author.picture_url if self.author else None,
            'body': self.body,
            'upvotes': self.upvotes,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class ThreadVote(db.Model):
    """Track user votes on threads and replies"""
    __tablename__ = 'thread_votes'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    thread_id = db.Column(db.Integer, db.ForeignKey('discussion_threads.id'), nullable=True)
    reply_id = db.Column(db.Integer, db.ForeignKey('thread_replies.id'), nullable=True)
    vote = db.Column(db.Integer, nullable=False)  # 1 = upvote, -1 = downvote
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        db.UniqueConstraint('user_id', 'thread_id', 'reply_id', name='unique_user_vote'),
    )


class CopyTradingFollow(db.Model):
    """Member-based copy trading follows"""
    __tablename__ = 'copy_trading_follows'
    
    id = db.Column(db.Integer, primary_key=True)
    follower_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    leader_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    follower = db.relationship('User', foreign_keys=[follower_id], backref='following')
    leader = db.relationship('User', foreign_keys=[leader_id], backref='followers')
    
    __table_args__ = (
        db.UniqueConstraint('follower_id', 'leader_id', name='unique_follow'),
    )
