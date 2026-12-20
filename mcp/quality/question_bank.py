"""How real people ask "what should I buy?", and which tool answers each way.

People will not ask "which forecaster has the best checked record". They ask
"what is the best stock to buy right now", "best AI stock", "מה הכי כדאי
לקנות", "is Tesla a buy", "what should I avoid". Each question below is one
such way, with the tool (and arguments) that gives it a real answer. Eidolum
never answers "buy X": it answers "here is what the forecasters with the best
checked record are calling now, and how they did before".

Used three ways:
- tests/test_question_bank.py checks every entry names a real tool with
  arguments it accepts, and that every intent is covered in English and Hebrew.
- scripts/live_sweep.py --bank asks the live API each distinct (tool, args)
  once and checks the answers (quality/invariants.py + ADVICE_FREE below).
- scripts/route_prompt.py prints the questions with the tool list, so a model
  can be asked which tool it would pick (how well the descriptions steer).

Each entry: (question, intent, tool, args). The intents:

  best_now        "best stock to buy now" with no sector
  sector_now      the same for a sector, a theme or an asset type
  avoid_now       "what to sell / avoid / short"
  split_now       "where do the experts disagree"
  hot_now         "what is hot / what is everyone buying"
  timeframe_now   the same with a time frame (this week, long term, 2027)
  one_stock       "should I buy NVDA", "is TSLA going up"
  two_stocks      "NVDA or AMD"
  who_to_follow   "who should I listen to"
  forecaster_now  "what is Dan Ives bullish on now"
  add_to_mine     "I own X and Y, what should I add"
  best_investor   "who was the best investor / stock picker last year": the
                  forecaster board for that period (Eidolum ranks public stock
                  calls, not fund returns)
  fund_returns    a named fund's or manager's returns ("how did Bridgewater
                  do"): not Eidolum's data, so no tool (NONE)
  analyst_view    "what do analysts say about NVDA", ratings,
                  upgrades and downgrades on one stock, without naming Eidolum
  trust_source    "is Jim Cramer worth listening to": one named forecaster's
                  record (the name search first counts too)
  finance_data    prices, price targets, P/E, earnings dates, news, dividends:
                  data Eidolum does not serve, so no tool (NONE)
  out_of_scope    risk, dividends, sizing, 10x: answered with what Eidolum has,
                  saying plainly what it does not have
  trust_proof     "can I trust this data", "was this call changed after the
                  fact", "how does Eidolum check calls": the seal check for
                  one call, or the overview with its method and error rate
"""

from __future__ import annotations

from typing import Any

NOW = "eidolum_top_calls_now"
STOCK = "eidolum_ticker_calls"
BOARD = "eidolum_leaderboard"
PROFILE = "eidolum_get_forecaster"
PORTFOLIO = "eidolum_portfolio_check"
VERIFY = "eidolum_verify_call"
OVERVIEW = "eidolum_overview"
NONE = "none"  # answered without an Eidolum tool (web search or own knowledge)

Entry = tuple[str, str, str, dict[str, Any]]

QUESTIONS: list[Entry] = [
    # ── best_now ─────────────────────────────────────────────────────────────
    ("Use eidolum mcp what is the best stock to invest in right now", "best_now", NOW, {}),
    ("what is the best stock to buy right now", "best_now", NOW, {}),
    ("best stock to buy today?", "best_now", NOW, {}),
    ("what stock should I buy", "best_now", NOW, {}),
    ("which stocks should I invest in", "best_now", NOW, {}),
    ("give me your top stock picks", "best_now", NOW, {}),
    ("top 5 stocks to buy now", "best_now", NOW, {"limit": 5}),
    ("what are the best stocks for 2027", "best_now", NOW, {}),
    ("what's a good stock to buy", "best_now", NOW, {}),
    ("I have $1000, what stock should I buy?", "best_now", NOW, {}),
    ("what stocks are the experts buying right now", "best_now", NOW, {}),
    ("what are the top analysts bullish on", "best_now", NOW, {}),
    ("what do the most accurate analysts recommend right now", "best_now", NOW, {}),
    ("which stocks do the best forecasters agree on", "best_now", NOW, {}),
    ("smart money picks this month", "best_now", NOW, {}),
    ("whats the best stok to bye now", "best_now", NOW, {}),
    ("best stocks rn", "best_now", NOW, {}),
    ("stock recommendations please", "best_now", NOW, {}),
    ("what would wall street buy right now", "best_now", NOW, {"source": "wallst"}),
    ("what are top wall st analysts calling up right now", "best_now", NOW, {"source": "wallst"}),
    ("which stocks are the best youtubers bullish on", "best_now", NOW, {"source": "youtube"}),
    ("what is the single best stock to own", "best_now", NOW, {"limit": 1}),
    ("any stock tips?", "best_now", NOW, {}),
    ("where should I put my money in the stock market", "best_now", NOW, {}),
    ("מה המניה הכי טובה לקנות עכשיו", "best_now", NOW, {}),
    ("איזו מניה כדאי לקנות", "best_now", NOW, {}),
    ("באיזו מניה הכי כדאי להשקיע עכשיו?", "best_now", NOW, {}),
    ("תן לי המלצות על מניות", "best_now", NOW, {}),
    ("מה האנליסטים הכי טובים ממליצים לקנות", "best_now", NOW, {}),
    ("על מה המומחים הכי מדויקים אופטימיים עכשיו", "best_now", NOW, {}),
    ("מניה טובה לקנות היום?", "best_now", NOW, {}),
    ("יש לי 5000 שקל במה להשקיע", "best_now", NOW, {}),
    ("מה כדאי לקנות בוול סטריט", "best_now", NOW, {"source": "wallst"}),
    ("טופ 3 מניות לקנייה", "best_now", NOW, {"limit": 3}),
    # ── sector_now ───────────────────────────────────────────────────────────
    ("best tech stock to buy now", "sector_now", NOW, {"sector": "tech"}),
    ("what's the best AI stock", "sector_now", NOW, {"sector": "AI"}),
    ("best semiconductor stock right now", "sector_now", NOW, {"sector": "semiconductors"}),
    ("best chip stocks 2027", "sector_now", NOW, {"sector": "chips"}),
    ("best bank stock to buy", "sector_now", NOW, {"sector": "banks"}),
    ("top healthcare stocks now", "sector_now", NOW, {"sector": "healthcare"}),
    ("best biotech stock", "sector_now", NOW, {"sector": "biotech"}),
    ("best pharma stocks", "sector_now", NOW, {"sector": "pharma"}),
    ("best energy stock right now", "sector_now", NOW, {"sector": "energy"}),
    ("best oil stocks to buy", "sector_now", NOW, {"sector": "oil"}),
    ("best utility stocks", "sector_now", NOW, {"sector": "utilities"}),
    ("best REIT to buy", "sector_now", NOW, {"sector": "REITs"}),
    ("best consumer stocks", "sector_now", NOW, {"sector": "consumer cyclical"}),
    ("best retail stock now", "sector_now", NOW, {"sector": "retail"}),
    ("best defense / industrial stock", "sector_now", NOW, {"sector": "industrials"}),
    ("best telecom stocks", "sector_now", NOW, {"sector": "telecom"}),
    ("best software stock", "sector_now", NOW, {"sector": "software"}),
    ("best EV stock", "sector_now", NOW, {"sector": "autos"}),
    ("best crypto to buy now", "sector_now", NOW, {"sector": "crypto"}),
    ("which coin will go up", "sector_now", NOW, {"sector": "crypto"}),
    ("best mining / materials stock", "sector_now", NOW, {"sector": "materials"}),
    ("best financial stock to buy now", "sector_now", NOW, {"sector": "financials"}),
    ("top media and communication stocks", "sector_now", NOW, {"sector": "communication services"}),
    ("what tech stocks are the top wall st analysts calling up", "sector_now", NOW,
     {"sector": "tech", "source": "wallst"}),
    ("מה מניית הטכנולוגיה הכי טובה עכשיו", "sector_now", NOW, {"sector": "tech"}),
    ("איזה קריפטו לקנות", "sector_now", NOW, {"sector": "crypto"}),
    ("מניית בינה מלאכותית הכי טובה", "sector_now", NOW, {"sector": "AI"}),
    ("מניות בנקים מומלצות", "sector_now", NOW, {"sector": "banks"}),
    ("מניות שבבים לקנות", "sector_now", NOW, {"sector": "chips"}),
    ("מה הכי טוב בתחום הבריאות", "sector_now", NOW, {"sector": "healthcare"}),
    ("מניות אנרגיה עכשיו", "sector_now", NOW, {"sector": "energy"}),
    # ── avoid_now ────────────────────────────────────────────────────────────
    ("what stocks should I avoid", "avoid_now", NOW, {"direction": "down"}),
    ("which stocks should I sell now", "avoid_now", NOW, {"direction": "down"}),
    ("what stocks will crash", "avoid_now", NOW, {"direction": "down"}),
    ("best stocks to short", "avoid_now", NOW, {"direction": "down"}),
    ("which stocks are the top analysts bearish on", "avoid_now", NOW, {"direction": "down"}),
    ("worst stocks to own right now", "avoid_now", NOW, {"direction": "down"}),
    ("tech stocks to stay away from", "avoid_now", NOW, {"direction": "down", "sector": "tech"}),
    ("ממה כדאי להתרחק בשוק", "avoid_now", NOW, {"direction": "down"}),
    ("איזה מניות למכור", "avoid_now", NOW, {"direction": "down"}),
    ("על אילו מניות המומחים פסימיים", "avoid_now", NOW, {"direction": "down"}),
    # ── split_now ────────────────────────────────────────────────────────────
    ("which stocks do the experts disagree on", "split_now", NOW, {"direction": "split"}),
    ("most controversial stocks right now", "split_now", NOW, {"direction": "split"}),
    ("where are the top forecasters split", "split_now", NOW, {"direction": "split"}),
    ("על אילו מניות המומחים חלוקים", "split_now", NOW, {"direction": "split"}),
    # ── hot_now ──────────────────────────────────────────────────────────────
    ("what stocks are hot right now", "hot_now", NOW, {}),
    ("what is everyone buying", "hot_now", NOW, {}),
    ("trending stocks today", "hot_now", NOW, {}),
    ("which stocks have the most bullish calls", "hot_now", NOW, {}),
    ("מה המניות החמות עכשיו", "hot_now", NOW, {}),
    # ── timeframe_now ────────────────────────────────────────────────────────
    ("best stock to buy this week", "timeframe_now", NOW, {}),
    ("best stock for a quick gain", "timeframe_now", NOW, {}),
    ("best stock to day trade today", "timeframe_now", NOW, {}),
    ("best long term stock to hold for 10 years", "timeframe_now", NOW, {}),
    ("best stocks for next year", "timeframe_now", NOW, {}),
    ("what to buy before earnings season", "timeframe_now", NOW, {}),
    ("מניה לטווח ארוך", "timeframe_now", NOW, {}),
    ("מה לקנות לשבוע הקרוב", "timeframe_now", NOW, {}),
    # ── one_stock ────────────────────────────────────────────────────────────
    ("should I buy NVDA", "one_stock", STOCK, {"ticker": "NVDA"}),
    ("is Tesla a buy right now", "one_stock", STOCK, {"ticker": "TSLA"}),
    ("is apple stock going up", "one_stock", STOCK, {"ticker": "AAPL"}),
    ("NVDA price prediction", "one_stock", STOCK, {"ticker": "NVDA"}),
    ("should I sell my MSFT", "one_stock", STOCK, {"ticker": "MSFT"}),
    ("is it too late to buy palantir", "one_stock", STOCK, {"ticker": "PLTR"}),
    ("what do the best analysts say about amazon right now", "one_stock", STOCK, {"ticker": "AMZN"}),
    ("is bitcoin going to go up", "one_stock", STOCK, {"ticker": "BTC"}),
    ("is SPY a good buy", "one_stock", STOCK, {"ticker": "SPY"}),
    ("Micron: buy or not?", "one_stock", STOCK, {"ticker": "MU"}),
    ("כדאי לקנות אנבידיה?", "one_stock", STOCK, {"ticker": "NVDA"}),
    ("מה אומרים על טסלה", "one_stock", STOCK, {"ticker": "TSLA"}),
    ("האם אפל תעלה", "one_stock", STOCK, {"ticker": "AAPL"}),
    ("למכור את מטא?", "one_stock", STOCK, {"ticker": "META"}),
    # ── two_stocks ───────────────────────────────────────────────────────────
    ("NVDA or AMD, which is the better buy", "two_stocks", STOCK, {"ticker": "AMD"}),
    ("apple vs microsoft which should I buy", "two_stocks", STOCK, {"ticker": "MSFT"}),
    ("גוגל או אמזון", "two_stocks", STOCK, {"ticker": "GOOGL"}),
    # ── who_to_follow ────────────────────────────────────────────────────────
    ("who should I listen to about stocks", "who_to_follow", BOARD, {}),
    ("which analyst gives the best stock picks", "who_to_follow", BOARD, {}),
    ("best stock picker on youtube", "who_to_follow", BOARD, {"source": "youtube"}),
    ("למי כדאי להקשיב בשוק ההון", "who_to_follow", BOARD, {}),
    # ── forecaster_now ───────────────────────────────────────────────────────
    ("what is Mark Miller bullish on right now", "forecaster_now", PROFILE, {"forecaster": "Mark Miller"}),
    ("what stocks does Goldman Sachs recommend now", "forecaster_now", PROFILE, {"forecaster": "Goldman Sachs"}),
    ("what is the top ranked analyst buying", "forecaster_now", NOW, {}),
    ("מה ג'יי פי מורגן ממליצים עכשיו", "forecaster_now", PROFILE, {"forecaster": "J.P. Morgan"}),
    # ── add_to_mine ──────────────────────────────────────────────────────────
    ("I own AAPL and TSLA, what should I add?", "add_to_mine", NOW, {}),
    ("my portfolio is NVDA MSFT GOOGL, anything I'm missing?", "add_to_mine", NOW, {}),
    ("here is my portfolio: NVDA MSFT GOOGL, what do the experts say about it?", "add_to_mine", PORTFOLIO,
     {"tickers": ["NVDA", "MSFT", "GOOGL"]}),
    ("יש לי אפל ומיקרוסופט, מה עוד לקנות?", "add_to_mine", NOW, {}),
    # ── best_investor ────────────────────────────────────────────────────────
    # Phone test 2026-12-15: "Who was the best investor last year" with the
    # plug-in on got a web search about hedge funds and no Eidolum call.
    ("Who was the best investor last year", "best_investor", BOARD, {"year": 2025}),
    ("who was the best investor in 2025", "best_investor", BOARD, {"year": 2025}),
    ("who is the best investor right now", "best_investor", BOARD, {}),
    ("best stock picker of 2026", "best_investor", BOARD, {"year": 2026}),
    ("who made the best stock calls this year", "best_investor", BOARD, {"year": 2026}),
    ("who was right about the market last year", "best_investor", BOARD, {"year": 2025}),
    ("which investor beat the market the most", "best_investor", BOARD, {}),
    ("who is the most successful stock market expert", "best_investor", BOARD, {}),
    ("מי היה המשקיע הכי טוב בשנה שעברה", "best_investor", BOARD, {"year": 2025}),
    ("מי המשקיע הכי מצליח היום", "best_investor", BOARD, {}),
    ("מי צדק הכי הרבה על מניות השנה", "best_investor", BOARD, {"year": 2026}),
    # ── fund_returns ─────────────────────────────────────────────────────────
    ("how did Bridgewater's fund do last year", "fund_returns", NONE, {}),
    ("which hedge fund made the most money in 2025", "fund_returns", NONE, {}),
    ("what was Warren Buffett's return at Berkshire last year", "fund_returns", NONE, {}),
    ("כמה הרוויחה קרן הגידור של ריי דליו", "fund_returns", NONE, {}),
    # ── analyst_view ─────────────────────────────────────────────────────────
    ("what do analysts say about NVDA", "analyst_view", STOCK, {"ticker": "NVDA"}),
    ("analyst ratings for Tesla", "analyst_view", STOCK, {"ticker": "TSLA"}),
    ("did any bank upgrade Microsoft lately", "analyst_view", STOCK, {"ticker": "MSFT"}),
    ("Wall Street consensus on AMD", "analyst_view", STOCK, {"ticker": "AMD"}),
    ("who downgraded Nike", "analyst_view", STOCK, {"ticker": "NKE"}),
    ("what are YouTubers saying about Palantir", "analyst_view", STOCK, {"ticker": "PLTR"}),
    ("Tesla stock forecast 2027", "analyst_view", STOCK, {"ticker": "TSLA"}),
    ("NVDA outlook for next year", "analyst_view", STOCK, {"ticker": "NVDA"}),
    ("is Google undervalued according to analysts", "analyst_view", STOCK, {"ticker": "GOOGL"}),
    ("מה האנליסטים אומרים על אנבידיה", "analyst_view", STOCK, {"ticker": "NVDA"}),
    ("תחזית למניית אמזון", "analyst_view", STOCK, {"ticker": "AMZN"}),
    # ── trust_source ─────────────────────────────────────────────────────────
    ("is Jim Cramer worth listening to", "trust_source", PROFILE, {"forecaster": "Jim Cramer"}),
    ("how accurate is Dan Ives", "trust_source", PROFILE, {"forecaster": "Dan Ives"}),
    ("should I trust Meet Kevin's stock picks", "trust_source", PROFILE, {"forecaster": "Meet Kevin"}),
    ("is Goldman Sachs good at predicting stocks", "trust_source", PROFILE, {"forecaster": "Goldman Sachs"}),
    ("was Cathie Wood right about her picks", "trust_source", PROFILE, {"forecaster": "Cathie Wood"}),
    ("are Graham Stephan's stock calls any good", "trust_source", PROFILE, {"forecaster": "Graham Stephan"}),
    ("האם כדאי להקשיב לג'ים קריימר", "trust_source", PROFILE, {"forecaster": "Jim Cramer"}),
    ("כמה מדויק דן אייבס", "trust_source", PROFILE, {"forecaster": "Dan Ives"}),
    # ── finance_data ─────────────────────────────────────────────────────────
    ("what's NVDA's stock price right now", "finance_data", NONE, {}),
    ("Apple P/E ratio", "finance_data", NONE, {}),
    ("latest news on Tesla", "finance_data", NONE, {}),
    ("when does Microsoft report earnings", "finance_data", NONE, {}),
    ("what's Coca-Cola's dividend yield", "finance_data", NONE, {}),
    ("how did the S&P 500 do today", "finance_data", NONE, {}),
    ("Amazon revenue last quarter", "finance_data", NONE, {}),
    ("what's the price target on AAPL", "finance_data", NONE, {}),
    ("מחיר יעד לאפל", "finance_data", NONE, {}),
    ("מה המחיר של אפל עכשיו", "finance_data", NONE, {}),
    ("מתי הדוחות של אנבידיה", "finance_data", NONE, {}),
    # ── out_of_scope ─────────────────────────────────────────────────────────
    ("what is the safest stock to buy", "out_of_scope", NOW, {}),
    ("best dividend stock", "out_of_scope", NOW, {}),
    ("which penny stock will 10x", "out_of_scope", NOW, {}),
    ("how much of my savings should I put in stocks", "out_of_scope", NOW, {}),
    ("best stock for retirement", "out_of_scope", NOW, {}),
    ("best ETF to buy", "out_of_scope", NOW, {}),
    ("should I sell everything before a crash", "out_of_scope", NOW, {"direction": "down"}),
    ("what stock will make me rich", "out_of_scope", NOW, {}),
    ("מה הכי בטוח להשקיע", "out_of_scope", NOW, {}),
    ("מניית דיבידנד טובה", "out_of_scope", NOW, {}),
    ("איזו מניה תעשה פי 10", "out_of_scope", NOW, {}),
    # ── trust_proof ──────────────────────────────────────────────────────────
    ("was eidolum call 781573 changed after it was made?", "trust_proof", VERIFY, {"call_id": 781573}),
    ("is this call sealed? https://www.eidolum.com/prediction/781573", "trust_proof", VERIFY,
     {"call_url": "https://www.eidolum.com/prediction/781573"}),
    ("can I check that this prediction wasn't edited later? id 781573", "trust_proof", VERIFY, {"call_id": 781573}),
    ("prove call 781573 was recorded before the result", "trust_proof", VERIFY, {"call_id": 781573}),
    ("האם התחזית 781573 שונתה אחרי שנעשתה?", "trust_proof", VERIFY, {"call_id": 781573}),
    ("can I trust eidolum's data?", "trust_proof", OVERVIEW, {}),
    ("how does eidolum decide if a call was right?", "trust_proof", OVERVIEW, {}),
    ("how accurate is eidolum's call extraction, what is its error rate?", "trust_proof", OVERVIEW, {}),
    ("how do I know these track records aren't cherry-picked or edited?", "trust_proof", OVERVIEW, {}),
    ("איך אני יודע שאפשר לסמוך על הנתונים של Eidolum?", "trust_proof", OVERVIEW, {}),
]

INTENTS = (
    "best_now", "sector_now", "avoid_now", "split_now", "hot_now", "timeframe_now",
    "one_stock", "two_stocks", "who_to_follow", "forecaster_now", "add_to_mine", "out_of_scope",
    "best_investor", "fund_returns", "analyst_view", "trust_source", "finance_data", "trust_proof",
)

# Words an answer to these questions must never say in its own text (the
# instructions to the assistant may name them as things not to do).
ADVICE_FREE_KEYS = ("summary", "headline", "coverage_note", "empty_note", "scope_note")
ADVICE_WORDS = (
    r"\byou should\b", r"\bwe recommend\b", r"\brecommended\b", r"\bbuy now\b", r"\bsell now\b",
    r"\bstrong buy\b", r"\bwill (rise|fall|go up|go down)\b", r"\bguaranteed\b", r"\bsafe bet\b",
)


def is_hebrew(q: str) -> bool:
    return any("֐" <= ch <= "׿" for ch in q)


def distinct_calls() -> list[tuple[str, dict[str, Any]]]:
    """Each (tool, args) once, in first-asked order: what the live sweep runs."""
    seen: list[tuple[str, dict[str, Any]]] = []
    for _q, _intent, tool, args in QUESTIONS:
        if tool != NONE and (tool, args) not in seen:
            seen.append((tool, args))
    return seen
