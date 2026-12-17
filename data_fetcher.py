"""Module for fetching financial data from various sources."""
import yfinance as yf
import pandas as pd
from typing import Optional, Tuple, Dict
from datetime import datetime, timedelta
import os
import time
import logging
import threading
import random

# Import defeatbeta as secondary source and fallback
try:
    from defeatbeta_fetcher import fetch_stock_data as defeatbeta_fetch, \
                                     get_latest_price as defeatbeta_price, \
                                     fetch_financial_metrics, \
                                     is_available as defeatbeta_available
    DEFEATBETA_ENABLED = True
    logger = logging.getLogger(__name__)
    if defeatbeta_available():
        logger.info("✓ DefeatBeta API available as secondary source")
except ImportError:
    DEFEATBETA_ENABLED = False
    defeatbeta_fetch = None
    defeatbeta_price = None
    fetch_financial_metrics = None

logger = logging.getLogger(__name__)

# Common crypto currency pair suffixes on yfinance
CRYPTO_PAIR_SUFFIXES = ('-USD', '-EUR', '-GBP', '-JPY', '-BTC', '-ETH', '-USDT', '-BUSD')


# Symbols that are NOT real tickers: hand-tracked placeholder lines, such as the
# Transamerica 401k entered as one lump lot. Yahoo answers them with "No data found, symbol
# may be delisted" after ~20s of retries, so every module that prices holdings checks this
# first and leaves the stored price (= cost) alone. One list, here, because the per-module
# copies are how the 1-day, 5-day, 1-month and 3-month lookups each kept asking.
NONQUOTABLE_SYMBOLS = frozenset({'TA401K'})


def is_quotable(symbol):
    return (symbol or '').upper().strip() not in NONQUOTABLE_SYMBOLS


def normalize_crypto_symbol(symbol, asset_type=None):
    """
    Normalize crypto symbols for yfinance compatibility.
    
    Crypto assets on yfinance use currency pair tickers (e.g., BTC-USD, AVAX-USD).
    This function appends '-USD' when asset_type is 'crypto' and the symbol
    doesn't already have a currency pair suffix.
    
    Important: BTC (an ETF) vs BTC-USD (Bitcoin) — the asset_type distinguishes them.
    """
    symbol = symbol.upper().strip()
    if asset_type == 'crypto' and not any(symbol.endswith(s) for s in CRYPTO_PAIR_SUFFIXES):
        return f'{symbol}-USD'
    return symbol


# Global rate limiter to prevent overwhelming Yahoo Finance API
_request_lock = threading.Lock()
_last_request_time = None
_min_request_interval = 5.0  # 5 seconds base interval (increased from 2s)

# Track 429 errors for adaptive backoff
_last_429_time = None
_consecutive_429s = 0


def _rate_limited_request():
    """
    Global rate limiter for all Yahoo Finance API requests.
    Simple delay with randomization - let yfinance handle its own session management.
    """
    global _last_request_time
    
    with _request_lock:
        # Add random jitter to look more human-like (1-3 seconds extra)
        jitter = random.uniform(1.0, 3.0)
        base_interval = _min_request_interval + jitter
        
        if _last_request_time is not None:
            elapsed = time.time() - _last_request_time
            if elapsed < base_interval:
                sleep_time = base_interval - elapsed
                logger.debug(f"Rate limiting: sleeping {sleep_time:.2f}s (base={_min_request_interval}, jitter={jitter:.2f})")
                time.sleep(sleep_time)
        _last_request_time = time.time()


class FinancialDataFetcher:
    """Fetches and processes financial market data."""
    
    def __init__(self):
        """Initialize the data fetcher."""
        self.cache = {}
        self.cache_ttl = timedelta(minutes=10)  # Cache for 10 minutes to reduce API load
        # How long fetch_multiple_symbols may spend on per-symbol fallbacks before giving up
        # and returning partial data. Each one costs a full rate-limit interval.
        self.fallback_budget_seconds = float(os.getenv('FETCH_FALLBACK_BUDGET', '25'))
        self.use_defeatbeta_fallback = DEFEATBETA_ENABLED
        self.defeatbeta_as_secondary = DEFEATBETA_ENABLED
        
        # Common index symbol mappings
        self.symbol_map = {
            'SPX': '^GSPC',
            'SP500': '^GSPC',
            'DJI': '^DJI',
            'DOW': '^DJI',
            'NASDAQ': '^IXIC',
            'NDX': '^NDX',
            'RUT': '^RUT',
            'VIX': '^VIX'
        }
    
    def _get_from_cache(self, cache_key: str) -> Optional[pd.DataFrame]:
        """Get data from cache if not expired."""
        if cache_key in self.cache:
            data, timestamp = self.cache[cache_key]
            if datetime.now() - timestamp < self.cache_ttl:
                logger.debug(f"Cache HIT for {cache_key}")
                return data
            else:
                logger.debug(f"Cache EXPIRED for {cache_key}")
                del self.cache[cache_key]
        return None
    
    def _save_to_cache(self, cache_key: str, data: pd.DataFrame):
        """Save data to cache with timestamp."""
        self.cache[cache_key] = (data, datetime.now())
        logger.debug(f"Cached data for {cache_key}")
    
    def normalize_symbol(self, symbol: str) -> str:
        """
        Normalize symbol for Yahoo Finance.
        
        Args:
            symbol: Original symbol
        
        Returns:
            Normalized symbol for Yahoo Finance
        """
        symbol = symbol.upper().strip()
        return self.symbol_map.get(symbol, symbol)
    
    def fetch_stock_data(
        self, 
        symbol: str, 
        period: str = "6mo",
        interval: str = "1d",
        max_retries: int = 2,  # Reduce retries since we have longer delays
        include_defeatbeta_metrics: bool = False  # Get extra metrics from DefeatBeta
    ) -> Optional[pd.DataFrame]:
        """
        Fetch stock data from Yahoo Finance with DefeatBeta as fallback and secondary source.
        
        Args:
            symbol: Stock ticker symbol (e.g., 'AAPL', 'MSFT', 'SPX')
            period: Data period (1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, 10y, ytd, max)
            interval: Data interval (1m, 2m, 5m, 15m, 30m, 60m, 90m, 1h, 1d, 5d, 1wk, 1mo, 3mo)
            max_retries: Maximum number of retry attempts for rate limiting
        
        Returns:
            DataFrame with OHLCV data or None if error
        """
        # Normalize symbol (e.g., SPX -> ^GSPC)
        normalized_symbol = self.normalize_symbol(symbol)
        
        global _consecutive_429s
        
        # Check cache first
        cache_key = f"{normalized_symbol}_{period}_{interval}"
        cached_data = self._get_from_cache(cache_key)
        if cached_data is not None:
            return cached_data
        
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    # Exponential backoff with randomization: 5-7s, 10-14s
                    wait_base = (2 ** attempt) * 5
                    wait_jitter = random.uniform(0, wait_base * 0.4)  # Up to 40% jitter
                    wait_time = wait_base + wait_jitter
                    logger.warning(f"⚠ Retry {attempt}/{max_retries} for {symbol} after {wait_time:.1f}s backoff...")
                    time.sleep(wait_time)
                
                # Rate limit requests
                _rate_limited_request()
                
                logger.info(f"Fetching data for {symbol} (as {normalized_symbol}, period={period}, interval={interval})...")
                
                # Use yfinance 1.2.0+ which has better bot detection handling
                try:
                    ticker = yf.Ticker(normalized_symbol)
                    data = ticker.history(
                        period=period,
                        interval=interval
                    )
                    logger.debug(f"yfinance returned: type={type(data)}, shape={data.shape if hasattr(data, 'shape') else 'N/A'}")
                    
                except Exception as fetch_error:
                    error_msg = str(fetch_error)
                    logger.error(f"yfinance fetch failed for {symbol}: {error_msg}")
                
                if data is None:
                    logger.warning(f"No data returned (None) for {symbol} (tried {normalized_symbol})")
                    if attempt < max_retries - 1:
                        logger.info(f"Will retry {symbol} (attempt {attempt + 2}/{max_retries})")
                        continue  # Retry
                    return None
                    
                if data.empty:
                    logger.warning(f"Empty DataFrame returned for {symbol} (tried {normalized_symbol})")
                    if attempt < max_retries - 1:
                        logger.info(f"Retrying empty response for {symbol} (attempt {attempt + 2}/{max_retries})...")
                        # Longer delays for empty responses: 10-15s, 20-30s
                        retry_base = 10 * (attempt + 1)
                        retry_jitter = random.uniform(0, 5)
                        retry_delay = retry_base + retry_jitter
                        logger.info(f"Waiting {retry_delay:.1f}s due to empty response...")
                        time.sleep(retry_delay)
                        continue
                    logger.error(f"❌ Failed to fetch {symbol} after {max_retries} attempts - all returned empty")
                    logger.error(f"⚠ Yahoo Finance is blocking this cluster's IP address")
                    return None
                
                logger.info(f"✓ Successfully fetched {len(data)} rows for {symbol}")
                
                # Add useful calculated fields
                data['Symbol'] = symbol
                data['Returns'] = data['Close'].pct_change()
                data['Cumulative_Returns'] = (1 + data['Returns']).cumprod()
                
                # Cache the result
                self._save_to_cache(cache_key, data)
                
                return data
                
            except Exception as e:
                error_msg = str(e).lower()
                # Check if it's a rate limiting error
                if "429" in error_msg or "too many requests" in error_msg or "rate limit" in error_msg:
                    if attempt < max_retries - 1:
                        logger.warning(f"⚠ Rate limit (429) hit for {symbol}, retrying...")
                        continue
                    else:
                        logger.error(f"❌ Rate limit persists for {symbol} after {max_retries} attempts")
                        return None
                
                logger.error(f"Error fetching data for {symbol}: {e}", exc_info=True)
                if attempt < max_retries - 1:
                    logger.info(f"Retrying {symbol} due to error: {e}")
                    continue
        
        # All retries exhausted - try DefeatBeta fallback
        if self.use_defeatbeta_fallback and defeatbeta_fetch:
            logger.warning(f"⚠ yfinance failed for {symbol}, falling back to DefeatBeta API...")
            try:
                df = defeatbeta_fetch(normalized_symbol, period)
                if df is not None and not df.empty:
                    logger.info(f"✓ DefeatBeta fallback succeeded for {symbol} ({len(df)} rows)")
                    df['Symbol'] = symbol
                    df['Returns'] = df['Close'].pct_change()
                    df['Cumulative_Returns'] = (1 + df['Returns']).cumprod()
                    self._save_to_cache(cache_key, df)
                    return df
                else:
                    logger.error(f"✗ DefeatBeta fallback also failed for {symbol}")
            except Exception as e:
                logger.error(f"✗ DefeatBeta fallback error for {symbol}: {e}")
        
        logger.error(f"✗ All data sources exhausted for {symbol}")
        return None
    
    @staticmethod
    def _split_batch_frame(df, requested):
        """Split a yf.download result into one DataFrame per requested symbol.

        yfinance returns two different shapes: a MultiIndex on the columns when several
        tickers were requested, and flat columns when only one was. Both orderings of the
        MultiIndex appear in the wild depending on group_by, so try ticker-first and fall
        back to field-first rather than assuming.
        """
        out = {}
        if df is None or getattr(df, 'empty', True):
            return out
        cols = df.columns
        if isinstance(cols, pd.MultiIndex):
            level0 = set(cols.get_level_values(0))
            for original, norm in requested.items():
                frame = None
                if norm in level0:                       # group_by='ticker'
                    frame = df[norm]
                elif norm in set(cols.get_level_values(1)):   # field-first
                    frame = df.xs(norm, axis=1, level=1)
                if frame is not None and not frame.empty:
                    out[original] = frame.dropna(how='all')
        else:
            # Single ticker: the frame IS that ticker's data.
            if len(requested) == 1:
                original = next(iter(requested))
                if not df.empty:
                    out[original] = df.dropna(how='all')
        return out

    def fetch_multiple_symbols(
        self,
        symbols: list,
        period: str = "6mo",
        interval: str = "1d"
    ) -> dict:
        """
        Fetch data for multiple symbols in ONE Yahoo request where possible.

        This used to loop fetch_stock_data, which meant paying the global rate limiter once
        per symbol — and that limiter sleeps 5s plus 1-3s of jitter while holding a lock, so
        a ten-symbol watchlist cost over a minute and blocked every other market-data
        request in the app for the duration. yfinance can fetch many tickers in a single
        HTTP call, which costs one rate-limit slot instead of ten.

        Cached symbols are served without any request at all; only the misses are batched,
        and anything the batch fails to return falls back to the per-symbol path so a single
        bad ticker cannot empty the whole response.

        Returns: {original_symbol: DataFrame}
        """
        results = {}
        if not symbols:
            return results

        wanted = {}          # original symbol -> normalized symbol
        for sym in symbols:
            if not sym:
                continue
            norm = self.normalize_symbol(sym)
            cached = self._get_from_cache(f"{norm}_{period}_{interval}")
            if cached is not None:
                results[sym] = cached
            else:
                wanted[sym] = norm

        if not wanted:
            return results

        # One request for every miss.
        if len(wanted) > 1:
            try:
                _rate_limited_request()
                # threads=True is yfinance's default and is what correlation_analyzer has
                # always used in production. Yahoo's history API is per-symbol, so download()
                # fans out to one request per ticker no matter what — threads=False made it
                # do them SERIALLY inside the call while this code took the pacing slot only
                # once, which is strictly worse than the per-symbol loop it replaced.
                batch = yf.download(
                    list(dict.fromkeys(wanted.values())),
                    period=period, interval=interval,
                    group_by='ticker', auto_adjust=False,
                    progress=False, threads=True,
                )
                for original, frame in self._split_batch_frame(batch, wanted).items():
                    if 'Close' not in frame.columns:
                        continue
                    frame = frame.copy()
                    frame['Returns'] = frame['Close'].pct_change()
                    frame['Cumulative_Returns'] = (1 + frame['Returns']).cumprod()
                    self._save_to_cache(f"{wanted[original]}_{period}_{interval}", frame)
                    results[original] = frame
                logger.info("Batch fetch: %d/%d symbols in one request",
                            len(results) - (len(symbols) - len(wanted)), len(wanted))
            except Exception as e:
                logger.warning("Batch fetch failed (%s); falling back to per-symbol", e)

        # Anything the batch did not produce — including the single-symbol case — goes
        # through the original path, which has the retry and DefeatBeta fallback logic.
        #
        # Bounded on purpose. Each fallback pays the global limiter (5s plus jitter) and may
        # retry on top, so falling back for a whole failed batch is how a page ends up
        # taking minutes. Past the budget we return what we have: a partial response that
        # renders is better than a complete one nobody waits for.
        deadline = time.monotonic() + self.fallback_budget_seconds
        skipped = []
        for original in wanted:
            if original in results:
                continue
            if time.monotonic() > deadline:
                skipped.append(original)
                continue
            data = self.fetch_stock_data(original, period, interval)
            if data is not None:
                results[original] = data
        if skipped:
            logger.warning("fetch_multiple_symbols: returning partial data — skipped %d "
                           "symbol(s) after %.0fs of per-symbol fallback: %s",
                           len(skipped), self.fallback_budget_seconds, ', '.join(skipped))
        return results

    def get_latest_price(self, symbol: str) -> Optional[float]:
        """
        Get the latest price for a symbol with DefeatBeta fallback.
        
        Args:
            symbol: Stock ticker symbol
        
        Returns:
            Latest closing price or None
        """
        try:
            # Normalize symbol
            normalized_symbol = self.normalize_symbol(symbol)
            
            # Rate limit requests
            _rate_limited_request()
            
            # Use yfinance 1.2.0+ default behavior
            ticker = yf.Ticker(normalized_symbol)
            data = ticker.history(period="1d")
            
            if data is not None and not data.empty:
                return float(data['Close'].iloc[-1])
            
            logger.warning(f"No price data from yfinance for {symbol}")
            
            # Fallback to DefeatBeta
            if self.use_defeatbeta_fallback and defeatbeta_price:
                logger.info(f"Trying DefeatBeta for {symbol} price...")
                price = defeatbeta_price(normalized_symbol)
                if price:
                    logger.info(f"✓ DefeatBeta provided price for {symbol}: ${price:.2f}")
                    return price
            
            return None
        except Exception as e:
            logger.warning(f"Error getting latest price from yfinance for {symbol}: {e}")
            
            # Fallback to DefeatBeta on error
            if self.use_defeatbeta_fallback and defeatbeta_price:
                try:
                    normalized_symbol = self.normalize_symbol(symbol)
                    price = defeatbeta_price(normalized_symbol)
                    if price:
                        logger.info(f"✓ DefeatBeta fallback price for {symbol}: ${price:.2f}")
                        return price
                except Exception as db_err:
                    logger.error(f"DefeatBeta fallback also failed for {symbol}: {db_err}")
            
            return None
    
    def get_company_info(self, symbol: str) -> dict:
        """
        Get company information.
        
        Args:
            symbol: Stock ticker symbol
        
        Returns:
            Dictionary with company info
        """
        try:
            # Normalize symbol
            normalized_symbol = self.normalize_symbol(symbol)
            
            ticker = yf.Ticker(normalized_symbol)
            info = ticker.info
            
            # Handle case where info is None or empty
            if info is None or not isinstance(info, dict):
                return {
                    'name': symbol,
                    'sector': 'N/A',
                    'industry': 'N/A',
                    'market_cap': 'N/A',
                    'description': 'N/A'
                }
            
            return {
                'name': info.get('longName', info.get('shortName', symbol)),
                'sector': info.get('sector', 'N/A'),
                'industry': info.get('industry', 'N/A'),
                'market_cap': info.get('marketCap', 'N/A'),
                'description': info.get('longBusinessSummary', 'N/A')
            }
        except Exception as e:
            print(f"Error getting info for {symbol}: {e}")
            return {
                'name': symbol,
                'sector': 'N/A',
                'industry': 'N/A',
                'market_cap': 'N/A',
                'description': 'N/A'
            }
    
    def get_enriched_metrics(self, symbol: str) -> Dict[str, any]:
        """
        Get enriched financial metrics by combining yfinance + DefeatBeta data.
        DefeatBeta provides: TTM P/E, ROE, Market Cap, and other fundamentals.
        
        Args:
            symbol: Stock ticker symbol
        
        Returns:
            Dictionary with combined metrics from both sources
        """
        metrics = {}
        normalized_symbol = self.normalize_symbol(symbol)
        
        # Get yfinance info first
        try:
            ticker = yf.Ticker(normalized_symbol)
            info = ticker.info
            if info and isinstance(info, dict):
                metrics['yf_pe'] = info.get('trailingPE')
                metrics['yf_forward_pe'] = info.get('forwardPE')
                metrics['yf_market_cap'] = info.get('marketCap')
                metrics['yf_dividend_yield'] = info.get('dividendYield')
                metrics['yf_beta'] = info.get('beta')
                logger.debug(f"Got yfinance metrics for {symbol}")
        except Exception as e:
            logger.warning(f"Could not get yfinance metrics for {symbol}: {e}")

        # Enrich with DefeatBeta metrics (secondary source)
        if self.defeatbeta_as_secondary and fetch_financial_metrics:
            try:
                db_metrics = fetch_financial_metrics(normalized_symbol)
                if db_metrics:
                    metrics['db_roe'] = db_metrics.get('roe')
                    metrics['db_ttm_pe'] = db_metrics.get('pe_ratio')
                    metrics['db_market_cap'] = db_metrics.get('market_cap')
                    logger.info(f"✓ Enriched {symbol} with DefeatBeta metrics: {list(db_metrics.keys())}")
            except Exception as e:
                logger.debug(f"Could not get DefeatBeta metrics for {symbol}: {e}")

        return metrics if metrics else None
