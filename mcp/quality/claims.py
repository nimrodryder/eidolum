"""What the plug-in promises, and the automated tests that prove each promise.

scripts/quality_report.py turns this list into QUALITY.md. A promise with no
passing test cannot be listed: the report generator checks that every test
named here exists, and CI fails if any of them fails.
"""

from __future__ import annotations

T = "tests/test_tools.py"
H = "tests/test_http_app.py"
Q = "tests/test_quality.py"
W = "tests/test_watchlist_compare.py"
P = "tests/test_portfolio.py"
V = "tests/test_video.py"
S = "tests/test_decided_soon.py"
D = "tests/test_source_showdown.py"
N = "tests/test_top_calls_now.py"
B = "tests/test_question_bank.py"
R = "tests/test_review_fixes.py"
O = "tests/test_call_outcomes.py"
L = "tests/test_learn_from_use.py"
X = "tests/test_proof.py"

# (group, promise, [(file, test function), ...])
CLAIMS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "Never shares what it must not",
        "No answer contains market prices, price targets, quotes, article links or the name of a data provider.",
        [(T, "test_search"), (T, "test_get_forecaster_by_id_and_slug"), (T, "test_leaderboard_filters_and_shape"),
         (T, "test_ticker_calls"), (T, "test_overview"), (T, "test_recently_scored_all_sources"),
         (T, "test_check_call_by_id_reads_narrow_to_wide"),
         (W, "test_watchlist_lists_checked_and_new_calls"), (W, "test_compare_side_by_side_in_a_sector"),
         (P, "test_portfolio_check_one_answer_per_holding"),
         (V, "test_video_check_lists_the_calls_and_the_whole_record"),
         (S, "test_decided_soon_lists_open_calls_with_each_record"),
         (D, "test_showdown_puts_the_three_sources_side_by_side")],
    ),
    (
        "Never shares what it must not",
        "A second guard stops any forbidden field or non-Eidolum link, even if a tool tried to return one.",
        [(T, "test_guard_blocks"), (T, "test_guard_allows_eidolum_links")],
    ),
    (
        "Never shares what it must not",
        "It only reads. Every request to Eidolum is a plain GET with no login and no cookies, and every tool is marked read-only.",
        [(T, "test_only_get_requests_are_sent"), (T, "test_lists_read_only_tools")],
    ),
    (
        "Never shares what it must not",
        "The usage count is one anonymous ping per tool call, can be switched off, and can never break an answer.",
        [(T, "test_usage_ping_is_one_small_post_per_tool_call"), (T, "test_usage_ping_off_by_env"),
         (T, "test_usage_ping_failure_never_breaks_the_answer")],
    ),
    (
        "Never shares what it must not",
        "The usage ping says how the call went from fixed lists only (outcome, kind of input, cards, version). A call that did not go fine adds its public arguments (a symbol, a numeric id, a sector, a period); typed names, Hebrew text and made-up tool names are never sent.",
        [(O, "test_a_good_call_is_ok_with_version_and_cards_and_no_case"),
         (O, "test_forecaster_name_not_found_keeps_no_name"),
         (O, "test_public_case_keeps_only_closed_shape_values"),
         (O, "test_unknown_tool_is_counted_without_its_name"),
         (O, "test_hebrew_company_name_is_read_as_its_symbol")],
    ),
    (
        "Never shares what it must not",
        "An answered call names at most one item of Eidolum's own (a resolved stock symbol, a forecaster id, a board from the fixed lists, or the id of a well-known name on Eidolum's own list); a portfolio check or a watchlist never does, and a portfolio check sends only its size and answered share as words from fixed lists.",
        [(L, "test_answered_calls_name_one_item_of_ours"),
         (L, "test_no_item_for_custom_periods_errors_or_tools_about_the_person"),
         (L, "test_portfolio_and_watchlist_send_no_item_and_portfolio_only_numbers"),
         (L, "test_mark_item_keeps_only_our_values")],
    ),
    (
        "Never shares what it must not",
        "Thirty made-up names never leave the plug-in except in the lookup itself; a well-known name Eidolum does not track is matched only exactly, said plainly, and counted by Eidolum's own id.",
        [(L, "test_thirty_made_up_names_leave_only_in_the_lookup_itself"),
         (L, "test_a_well_known_untracked_name_is_said_plainly_and_counted_by_id_only"),
         (L, "test_candidate_matching_is_exact_after_normalising")],
    ),
    (
        "Never shares what it must not",
        "The \"ask Eidolum to add it\" page sends nothing when it opens; it sends what the person typed only when they press Send, in the request body, screened, with its own rate limit; the card opens no address but eidolum.com and that page.",
        [(L, "test_request_page_sends_nothing_on_load_and_only_the_body_on_press"),
         (L, "test_request_page_has_its_own_rate_limit"),
         (L, "test_video_miss_carries_the_request_link_and_the_card_allows_only_that_page")],
    ),
    (
        "Answers how people really ask",
        "A company name ('Apple', 'אפל') is read as its symbol and the answer says so; a theme word points to the sector tools, an index fund gets a plain message, and a month or year in a date is read as that period.",
        [(O, "test_company_name_is_read_as_its_symbol"),
         (O, "test_hebrew_company_name_is_read_as_its_symbol"),
         (O, "test_theme_word_points_to_the_sector_tools"),
         (O, "test_index_fund_says_so"),
         (O, "test_hebrew_forecaster_name_finds_the_firm"),
         (O, "test_loose_dates_are_read_and_counted"),
         (O, "test_pick_company_needs_a_clear_fit")],
    ),
    (
        "Never shares what it must not",
        "The visual scorecard makes no network requests and loads nothing from outside.",
        [(T, "test_scorecard_page_is_self_contained")],
    ),
    (
        "Does not overstate",
        "On one stock, a record under 10 checked calls carries a caution and a record under 5 shows counts only (\"2 of 3 right\"), no percentage. The check card leads with the sector and overall records.",
        [(T, "test_one_stock_uses_the_stock_thresholds"),
         (T, "test_check_call_under_five_calls_on_the_stock_shows_counts_not_a_percent"),
         (T, "test_check_call_by_id_reads_narrow_to_wide")],
    ),
    (
        "Does not overstate",
        "The stock card ranks Wall St analysts only, and only those with 10 or more checked calls on the stock (5 or more on a thinly covered stock, which the card says).",
        [(T, "test_ticker_rows_say_where_each_forecaster_comes_from"),
         (T, "test_stock_card_gets_five_wall_st_analysts_however_short_the_list"),
         (T, "test_stock_card_lists_wall_st_analysts_only"),
         (T, "test_ticker_best_list_needs_ten_calls_and_asks_api_for_it"),
         (T, "test_ticker_list_follows_the_api_step_down_to_five")],
    ),
    (
        "Does not overstate",
        "A filtered most-accurate list counts only forecasters with 30 or more checked calls there. When fewer than 10 reach that, it says how far it went down (20 or 10).",
        [(T, "test_accuracy_list_says_which_minimum_it_used"),
         (T, "test_accuracy_list_can_ask_for_short_records"),
         (T, "test_period_accuracy_note_names_the_minimum_used")],
    ),
    (
        "Does not overstate",
        "The leaderboard card lists proven records from every source (Wall St, YouTube, X), each labelled, in the order the board ranked them. A board asked for one source lists that source only, and no board title names the S&P 500.",
        [(T, "test_leaderboard_card_gets_five_proven_records_however_short_the_list"),
         (T, "test_leaderboard_card_lists_proven_records_from_every_source"),
         (T, "test_leaderboard_card_labels_a_youtube_or_x_board_with_that_source"),
         (T, "test_leaderboard_card_says_down_calls_whatever_the_ranking")],
    ),
    (
        "Does not overstate",
        "No big headline number on fewer than 10 calls, and a comparison with no calls on either side says there is nothing to compare.",
        [(T, "test_cards_do_not_overstate_thin_or_missing_records")],
    ),
    (
        "Does not overstate",
        "A call check on a symbol nobody ever called is an error, not an answer about a stock that may not exist.",
        [(T, "test_check_call_on_a_symbol_nobody_called_is_an_error")],
    ),
    (
        "Does not overstate",
        "A search lists the names that start with what was typed before matches found inside a word or a handle.",
        [(T, "test_search_puts_real_name_matches_first")],
    ),
    (
        "Does not overstate",
        "The \"checked lately\" card shows Wall St results only: the total, the names and the latest calls.",
        [(T, "test_checked_lately_card_gets_wall_st_numbers_with_their_source"),
         (T, "test_checked_lately_card_lists_wall_st_only")],
    ),
    (
        "Does not overstate",
        "The search card appears only when the search is the answer, and flags a record that rests on few calls.",
        [(T, "test_search_card_gets_the_query_and_every_match"),
         (T, "test_search_card_shows_only_when_the_search_is_the_answer")],
    ),
    (
        "Does not overstate",
        "The watchlist card shows every name asked, including the ones with nothing new and the ones not found.",
        [(W, "test_watchlist_card_gets_counts_for_every_name_asked")],
    ),
    (
        "Does not overstate",
        "The overview card marks a source that is behind and spells out months with little data.",
        [(T, "test_overview_card_draws_with_or_without_the_freshness_dates")],
    ),
    (
        "Does not overstate",
        "A leaderboard for one year or date range counts only that period, says so on every figure, and is never the 2-year board under another name.",
        [(T, "test_leaderboard_for_one_year"), (T, "test_leaderboard_current_year_and_custom_dates"),
         (T, "test_leaderboard_never_passes_the_two_year_board_off_as_a_period"),
         (T, "test_leaderboard_refuses_a_bad_period_before_calling_the_api"),
         (T, "test_leaderboard_period_with_no_rows_says_why")],
    ),
    (
        "Does not overstate",
        "A record that rests on fewer than 30 checked calls gets one plain verdict, \"not proven yet\", never a hedge for the reader to weigh; the top-calls card and the leaderboard card list only names with a proven record (30+ checked calls, right more than half the time, calls to rise beat the S&P 500).",
        [(T, "test_small_sample_is_flagged_in_summary"), (T, "test_sample_warning_grammar"),
         (T, "test_cards_do_not_overstate_thin_or_missing_records"),
         (N, "test_a_record_on_fewer_than_30_checked_calls_is_not_top_ranked")],
    ),
    (
        "Does not overstate",
        "A count for the last 12 months or 2 years is the full count. If only the latest calls could be counted, the answer and the card say how many.",
        [(T, "test_periods_use_the_api_exact_counts_not_a_capped_page"),
         (T, "test_capped_period_says_how_many_calls_it_counted"), (T, "test_card_flags_a_capped_period")],
    ),
    (
        "Does not overstate",
        "Nobody is called most accurate on a stock with fewer than 10 scored calls on it.",
        [(T, "test_ticker_best_list_needs_ten_calls_and_asks_api_for_it")],
    ),
    (
        "Does not overstate",
        "A forecaster is never called inactive when it was Eidolum's own data feed that paused.",
        [(T, "test_activity_states"), (T, "test_leaderboard_feed_gap_is_not_inactive")],
    ),
    (
        "Does not overstate",
        "Every source carries the date it is updated through, and months Eidolum did not collect are reported as gaps, not as quiet months.",
        [(T, "test_overview_says_what_date_each_source_is_updated_through"), (T, "test_freshness_thin_months_and_ranges")],
    ),
    (
        "Does not overstate",
        "Right / close / wrong counts are shown only when they add up to the total.",
        [(T, "test_leaderboard_hides_split_that_does_not_add_up")],
    ),
    (
        "Does not overstate",
        "Search shows an accuracy figure only when it uses the same definition as the full profile.",
        [(T, "test_search_shows_accuracy_only_when_three_tier")],
    ),
    (
        "Does not overstate",
        "Accuracy comes together with return against the S&P 500 and with the comparison to always saying up.",
        [(T, "test_get_forecaster_by_id_and_slug"), (T, "test_leaderboard_market_board_rows")],
    ),
    (
        "Does not overstate",
        "A call check says so when there is no record on the stock, and never words its summary as buy or sell advice.",
        [(T, "test_check_call_no_record_on_the_stock_says_so"), (T, "test_check_call_by_id_reads_narrow_to_wide")],
    ),
    (
        "Does not overstate",
        "A firm name is shown only when it comes from Eidolum's own record.",
        [(T, "test_profile_shows_firm_when_present")],
    ),
    (
        "Numbers are right",
        "Accuracy for the last 12 months, the last 2 years and the whole career is counted from the calls themselves.",
        [(T, "test_get_forecaster_by_id_and_slug"), (T, "test_pages_back_far_enough_and_reports_coverage"),
         (T, "test_paging_stops_at_first_open_call")],
    ),
    (
        "Numbers are right",
        "The 12-month return against the S&P 500 is given only when every call needed for it is available.",
        [(T, "test_twelve_month_return_when_series_has_every_call")],
    ),
    (
        "Numbers are right",
        "Leaderboard filters reach Eidolum exactly as asked, and the default view adds none.",
        [(T, "test_leaderboard_filters_and_shape"), (T, "test_leaderboard_default_sends_no_filters")],
    ),
    (
        "Numbers are right",
        "Checked-lately totals are right per source and per forecaster.",
        [(T, "test_recently_scored_all_sources"), (T, "test_recently_scored_one_source_and_limit")],
    ),
    (
        "Numbers are right",
        "A call check reads from narrow to wide (this stock, its sector, everything) and picks the exact name when several match.",
        [(T, "test_check_call_by_id_reads_narrow_to_wide"),
         (T, "test_check_call_by_name_picks_exact_match_and_lists_the_rest")],
    ),
    (
        "Does not overstate",
        "A comparison names a leader only when both sides have at least 10 calls and the gap is clear; otherwise it says about even or too few calls.",
        [(W, "test_compare_side_by_side_in_a_sector"), (W, "test_compare_about_even_and_too_few")],
    ),
    (
        "Numbers are right",
        "A watchlist reports, for each followed forecaster, the calls that got a result and the new calls in the period, and names the ones it could not find.",
        [(W, "test_watchlist_lists_checked_and_new_calls"), (W, "test_watchlist_ids_unknown_names_and_duplicates")],
    ),
    (
        "Numbers are right",
        "A comparison asks Eidolum for the same sector and the same two forecasters, and counts a head-to-head only on stocks both called.",
        [(W, "test_compare_side_by_side_in_a_sector"), (W, "test_pick_match_prefers_exact_then_prefix")],
    ),
    (
        "Numbers are right",
        "On every tool's answer the counts add up, accuracy matches its counts, percentages and dates are well-formed, and links point to eidolum.com.",
        [(Q, "test_every_tool_answer_passes_the_rules_offline"), (Q, "test_rules_catch_a_broken_answer")],
    ),
    (
        "Fails safely",
        "When Eidolum's API has a problem, the assistant gets a readable message, not a crash.",
        [(T, "test_api_errors_become_tool_errors"), (Q, "test_a_failing_tool_is_reported_not_hidden")],
    ),
    (
        "Fails safely",
        "A missing optional section does not sink the rest of the answer.",
        [(T, "test_get_forecaster_survives_missing_extras"),
         (T, "test_overview_still_works_when_the_summary_endpoint_is_missing"),
         (T, "test_check_call_works_before_the_new_endpoint_is_live"),
         (W, "test_watchlist_activity_missing_is_not_fatal"), (W, "test_compare_falls_back_without_the_endpoint")],
    ),
    (
        "Fails safely",
        "Unknown names, unknown symbols and bad input get a message that says what to do next.",
        [(T, "test_get_forecaster_not_found_is_actionable"), (T, "test_search_no_match_gives_hint"),
         (T, "test_ticker_unknown_and_invalid"), (T, "test_check_call_errors_are_actionable"),
         (T, "test_leaderboard_rejects_unknown_source"), (T, "test_recently_scored_rejects_bad_arguments"),
         (W, "test_watchlist_nothing_found_is_an_error"), (W, "test_compare_same_forecaster_or_bad_sector")],
    ),
    (
        "Numbers are right",
        "A bank is found under the name people type ('J.P. Morgan', 'Citigroup'), and a named forecaster is the bank, not a company of the same name known only from insider filings.",
        [(T, "test_a_bank_is_found_under_the_spelling_people_type"),
         (T, "test_a_named_forecaster_is_the_bank_not_a_filing_of_the_same_name"),
         (T, "test_a_person_is_never_swapped_for_someone_with_the_same_first_name")],
    ),
    (
        "Numbers are right",
        "A stock is checked under the spelling Eidolum stores ('BTC-USD' as BTC, 'BRK/B' as BRK.B), so a forecaster's calls on it are not missed.",
        [(T, "test_call_check_finds_the_stock_under_its_stored_spelling")],
    ),
    (
        "Does not overstate",
        "A narrower word than a sector ('oil', 'chips') is answered with the whole sector, and the answer and the card say so.",
        [(T, "test_leaderboard_says_when_a_word_is_narrower_than_the_sector")],
    ),
    (
        "Does not overstate",
        "A portfolio check says, for each holding, who has the best checked record on it (10+ calls on the stock, 5+ flagged) and the newest call each of them made on it, with dates. Analysts who called the stock in the last year come first, and a newest call over a year old is shown as \"no call since\". It never scores the portfolio or says what to buy, sell or hold, says a past record on a stock does not predict the next call, and names the holdings Eidolum has no data on.",
        [(P, "test_portfolio_check_one_answer_per_holding"),
         (P, "test_portfolio_check_never_grades_or_advises"),
         (P, "test_portfolio_check_newest_call_from_the_listed_calls_on_an_older_api"),
         (P, "test_ticker_calls_rows_carry_the_newest_call_too"),
         (P, "test_portfolio_check_says_when_the_newest_call_is_years_old")],
    ),
    (
        "Does not overstate",
        "The portfolio card lists Wall St analysts only, one per holding, and lists holdings without data instead of leaving them out.",
        [(P, "test_portfolio_card_reads_the_portfolio_answer_and_lists_wall_st_only")],
    ),
    (
        "Does not overstate",
        "A pasted YouTube video gets the calls Eidolum checked in it (stock, up or down, date, right / close / wrong or still open) and the person's whole record. Under 5 checked calls it shows counts, never a percentage, always says one video is not skill, and never passes on the video's title or link.",
        [(V, "test_video_check_lists_the_calls_and_the_whole_record"),
         (V, "test_five_checked_calls_get_a_percentage"),
         (V, "test_video_answer_never_reads_like_advice"),
         (V, "test_video_card_reads_the_video_answer")],
    ),
    (
        "Does not overstate",
        "\"Decided soon\" lists open calls that reach their check date in the period with each caller's own checked record (30+ checked calls first, small records flagged, none shown as \"no checked calls yet\", never 0%). It says the calls are still open and that nothing in it says which way a stock will go; its card lists Wall St analysts only.",
        [(S, "test_decided_soon_lists_open_calls_with_each_record"),
         (S, "test_decided_soon_never_reads_like_advice"),
         (S, "test_decided_soon_card_lists_wall_st_only")],
    ),
    (
        "Does not overstate",
        "Wall St vs YouTube vs X measures every source the same way (accuracy, up calls vs the S&P 500 as average and middle call, direction vs always saying up, forecasters beating the S&P 500), names a leader only when the gap is clear (otherwise \"about even\" or \"too few calls\"), and ranks returns on the middle call so a few huge winners cannot carry a source.",
        [(D, "test_showdown_puts_the_three_sources_side_by_side"),
         (D, "test_showdown_with_one_source_only_names_no_leader"),
         (D, "test_showdown_never_reads_like_advice"),
         (D, "test_showdown_card_reads_the_showdown_answer")],
    ),
    (
        "Fails safely",
        "Wall St vs YouTube vs X maps sector names the same way as the other tools, rejects an unknown sector plainly, and on a server that does not offer it yet says so.",
        [(D, "test_showdown_sector_and_period"), (D, "test_showdown_on_an_older_server_says_so")],
    ),
    (
        "Fails safely",
        "\"Decided soon\" checks the symbol before asking, keeps its filters, and on a server that does not offer it yet says so plainly.",
        [(S, "test_decided_soon_passes_filters_and_validates_the_symbol"),
         (S, "test_decided_soon_limit_and_empty_period"),
         (S, "test_decided_soon_on_an_older_server_says_so")],
    ),
    (
        "Fails safely",
        "A video Eidolum does not have is a plain answer (not an error) that says it was not checked yet and, when the server saved it, that it was added to the list of requested videos (not checked on the spot), with the date the YouTube data reaches; a link that is not a YouTube video gets a plain message, and only the video id is sent to Eidolum.",
        [(V, "test_video_check_not_tracked_is_a_plain_answer"),
         (V, "test_video_not_tracked_but_requested_says_it_was_added"),
         (V, "test_reads_every_youtube_link_shape"),
         (V, "test_rejects_what_is_not_a_video_link"),
         (V, "test_video_check_errors_are_actionable"),
         (V, "test_video_check_survives_a_missing_profile")],
    ),
    (
        "Does not overstate",
        "\"What is the best stock to buy?\" is answered with what the top-ranked forecasters are calling now: the stocks, how many of them agree (a single forecaster is flagged as one opinion), each person's accuracy and return vs the S&P 500 with the calls behind them, and the call dates. It never says buy, never calls a stock safe or says it will rise, and says that following top forecasters did not reliably beat the S&P 500 in recent years.",
        [(N, "test_up_calls_ranked_by_agreement_with_records_and_dates"), (N, "test_never_reads_as_advice"),
         (N, "test_sector_source_down_and_split"), (N, "test_nothing_found_says_so_and_points_on")],
    ),
    (
        "Does not overstate",
        "A stock answer and a forecaster's profile also say what the top-ranked forecasters, or that forecaster, are calling now, with dates and without price targets.",
        [(N, "test_stock_answer_says_what_top_ranked_say_now"), (N, "test_profile_lists_open_calls_newest_first"),
         (N, "test_now_card_reads_the_answer_and_names_every_proven_record")],
    ),
    (
        "Answers how people really ask",
        "A bank of 130+ ways people ask what to buy, sell or invest in (English and Hebrew, typos, sectors, time frames, things Eidolum does not track) names the tool that answers each, and every entry is a real tool with arguments it accepts.",
        [(B, "test_every_intent_is_asked_in_english_and_hebrew_where_people_ask_it"),
         (B, "test_every_entry_is_a_real_tool_with_arguments_it_accepts")],
    ),
    (
        "Fails safely",
        "On an Eidolum API from before the \"calls now\" page, the answer falls back to the home page's top picks and says what is missing; a stock answer without it is unchanged.",
        [(N, "test_older_api_falls_back_to_the_home_top_picks"), (N, "test_stock_answer_without_the_simple_page_is_unchanged")],
    ),
    (
        "Fails safely",
        "A portfolio check looks up at most 15 holdings with one stock page each, names the ones left out, and one holding that fails or is not a symbol does not sink the rest.",
        [(P, "test_portfolio_check_caps_holdings_and_keeps_going_when_one_fails"),
         (P, "test_portfolio_check_company_names_and_garbage")],
    ),
    (
        "Fails safely",
        "A watchlist longer than 10 names is not an error: the first 10 are checked and the rest are named.",
        [(T, "test_watchlist_checks_ten_and_names_the_rest")],
    ),
    (
        "Fails safely",
        "A full name with dots or an ampersand works where a profile is asked for, and an id or a period that cannot exist gets a plain message.",
        [(T, "test_profile_by_a_name_that_is_not_a_slug"),
         (T, "test_compare_with_an_id_that_does_not_exist_says_so"),
         (T, "test_leaderboard_period_before_the_first_year_is_an_error")],
    ),
    (
        "Numbers are right",
        "One fact reads the same in every tool: a sector has one spelling, and a board for a past period does not claim that nobody has open calls.",
        [(T, "test_a_sector_is_spelled_one_way_in_every_tool"),
         (T, "test_period_board_does_not_claim_nobody_has_open_calls")],
    ),
    (
        "Numbers are right",
        "The leaderboard link opens the site's board with the same filters switched on.",
        [(T, "test_leaderboard_link_opens_the_same_board_on_the_site")],
    ),
    (
        "Fails safely",
        "A card with a missing field leaves that line out; it never prints \"undefined\", and a long name wraps inside the card.",
        [(T, "test_card_never_prints_a_missing_value")],
    ),
    (
        "Fails safely",
        "Input that tries to reach other addresses on the server is rejected.",
        [(T, "test_get_forecaster_rejects_path_tricks")],
    ),
    (
        "Fails safely",
        "The hosted connector works end to end and reuses answers for a few minutes instead of asking Eidolum again.",
        [(H, "test_hosted_app_end_to_end"), (T, "test_client_cache_returns_copies_and_expires")],
    ),
    (
        "Fails safely",
        "When Eidolum's server gives up on a slow query, the plug-in asks once more before reporting an error.",
        [(T, "test_one_retry_when_the_api_times_out_on_its_side")],
    ),
    (
        "Fails safely",
        "Every tool offers a card, and answers are the same with or without it.",
        [(T, "test_scorecard_is_offered_on_every_tool_and_served_as_an_app_page"),
         (T, "test_tool_answers_are_the_same_with_or_without_the_scorecard")],
    ),
    (
        "Does not overstate",
        "A stock's \"who was right most\" lists put the people who called it in the last year first, and an older record says when its newest call on the stock was.",
        [(R, "test_stock_lists_put_people_who_called_it_lately_first")],
    ),
    (
        "Does not overstate",
        "\"Top-ranked forecasters\" (calls now, the default board) need at least 30 up calls with a result, as on the site's Best board.",
        [(N, "test_a_record_on_fewer_than_30_up_calls_is_not_top_ranked"), (T, "test_leaderboard_default_sends_no_filters")],
    ),
    (
        "Never shares what it must not",
        "A name search leaves out people and companies known only from insider filings, unless that exact name was asked for.",
        [(R, "test_search_leaves_out_insider_filers_but_keeps_an_exact_name")],
    ),
    (
        "Shows its proof",
        "Every answer says when it was built, and every answer that rests on calls says the date its data reaches.",
        [(X, "test_every_answer_says_when_it_was_built_and_passes_the_rules"), (X, "test_as_of_is_the_server_clock"),
         (X, "test_data_through_reuses_the_answers_own_freshness"),
         (X, "test_an_answer_resting_on_no_calls_skips_the_source_dates_request")],
    ),
    (
        "Shows its proof",
        "Every call an answer lists carries its seal as one finished phrase (sealed on a date, before or after its check day; corrected after sealing; or not sealed yet), read in one request for the whole answer. Two lists are the exception until Eidolum's API sends their call numbers: a stock's top-ranked open calls and the calls in a top-calls answer; once it does, they carry seals too. A second rule finds calls by their shape, not their link, so no other call can go without a seal.",
        [(X, "test_every_listed_call_carries_its_seal"), (X, "test_labels_are_read_once_per_answer_for_all_its_calls"),
         (X, "test_api_labels_map_to_one_seal_phrase"), (X, "test_top_ranked_open_calls_carry_their_seal_once_the_api_sends_ids"), (X, "test_a_corrected_and_a_not_yet_sealed_call_are_marked_so"),
         (X, "test_more_than_200_calls_go_in_several_requests"), (X, "test_one_call_answers_link_each_calls_check_page")],
    ),
    (
        "Shows its proof",
        "Seal facts are never made up: if the seal service fails, is slow, answers in part or cannot read its own record, the answer goes out without them (never a wrong \"not sealed yet\"), and answers with no calls carry no seal note.",
        [(X, "test_a_failing_seal_service_never_breaks_or_falsifies_an_answer"),
         (X, "test_a_blind_labels_answer_is_unknown_not_unsealed"), (X, "test_a_blind_seal_service_marks_no_call_not_sealed_yet"),
         (X, "test_a_half_answer_from_the_seal_service_writes_nothing"), (X, "test_a_slow_seal_service_is_cut_off"),
         (X, "test_answers_without_calls_carry_no_seal_note")],
    ),
    (
        "Shows its proof",
        "One call can be checked by its number or its eidolum.com link: sealed, corrected or not sealed yet, when it was sealed, and how to check the public timestamp yourself, never claiming a call made before Dec 9, 2026 was sealed when it was made.",
        [(X, "test_verify_a_sealed_call_by_number"), (X, "test_verify_by_link"), (X, "test_verify_bad_input_says_what_to_pass"),
         (X, "test_verify_a_call_made_before_sealing_began"), (X, "test_verify_a_corrected_call"),
         (X, "test_verify_a_removed_call"), (X, "test_verify_a_call_not_sealed_yet"),
         (X, "test_verify_a_number_no_call_has"), (X, "test_verify_when_the_record_cannot_be_read_says_try_again"),
         (X, "test_the_guard_still_blocks_what_the_check_route_sends")],
    ),
    (
        "Shows its proof",
        "The overview and a readable method page say how calls are picked, checked and sealed, the measured error rate of the filter that picks calls, and what Eidolum knows it gets wrong.",
        [(X, "test_overview_carries_the_method_and_the_sealed_record"),
         (X, "test_overview_without_the_sealed_record_still_answers"),
         (X, "test_method_resource_is_the_same_method_as_markdown")],
    ),
    (
        "Shows its proof",
        "The card shows each call's seal in the brand's words (sealed, corrected) and has a one-call seal card; the rules catch any answer that says \"locked\" or dates a seal before sealing began.",
        [(X, "test_card_shows_the_seal_in_brand_words_and_has_a_verify_card"), (X, "test_rules_catch_a_false_seal")],
    ),
]
