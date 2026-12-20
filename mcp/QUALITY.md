# Quality report: Eidolum plug-in for AI assistants

Version 0.25.0 · 78 promises · 376 automated tests · no AI model is used to check anything

Each line below is something the plug-in promises, followed by the automated tests that
prove it. The tests run on every change to this repository
([GitHub Actions](https://github.com/nimrodryder/eidolum/actions/workflows/tests.yml)); a change cannot go in green if one
of them fails, or if this file is out of date. They talk to a stand-in for Eidolum's API
built from saved examples, so the result is the same every time.

Once a week a separate live check asks every tool a real question on api.eidolum.com and
tests the answers against fixed rules ([latest runs](https://github.com/nimrodryder/eidolum/actions/workflows/mcp-live-check.yml)).

## Never shares what it must not

- ✅ **No answer contains market prices, price targets, quotes, article links or the name of a data provider.**  
  Proved by: [`test_search`](tests/test_tools.py), [`test_get_forecaster_by_id_and_slug`](tests/test_tools.py), [`test_leaderboard_filters_and_shape`](tests/test_tools.py), [`test_ticker_calls`](tests/test_tools.py), [`test_overview`](tests/test_tools.py), [`test_recently_scored_all_sources`](tests/test_tools.py), [`test_check_call_by_id_reads_narrow_to_wide`](tests/test_tools.py), [`test_watchlist_lists_checked_and_new_calls`](tests/test_watchlist_compare.py), [`test_compare_side_by_side_in_a_sector`](tests/test_watchlist_compare.py), [`test_portfolio_check_one_answer_per_holding`](tests/test_portfolio.py), [`test_video_check_lists_the_calls_and_the_whole_record`](tests/test_video.py), [`test_decided_soon_lists_open_calls_with_each_record`](tests/test_decided_soon.py), [`test_showdown_puts_the_three_sources_side_by_side`](tests/test_source_showdown.py)
- ✅ **A second guard stops any forbidden field or non-Eidolum link, even if a tool tried to return one.**  
  Proved by: [`test_guard_blocks`](tests/test_tools.py), [`test_guard_allows_eidolum_links`](tests/test_tools.py)
- ✅ **It only reads. Every request to Eidolum is a plain GET with no login and no cookies, and every tool is marked read-only.**  
  Proved by: [`test_only_get_requests_are_sent`](tests/test_tools.py), [`test_lists_read_only_tools`](tests/test_tools.py)
- ✅ **The usage count is one anonymous ping per tool call, can be switched off, and can never break an answer.**  
  Proved by: [`test_usage_ping_is_one_small_post_per_tool_call`](tests/test_tools.py), [`test_usage_ping_off_by_env`](tests/test_tools.py), [`test_usage_ping_failure_never_breaks_the_answer`](tests/test_tools.py)
- ✅ **The usage ping says how the call went from fixed lists only (outcome, kind of input, cards, version). A call that did not go fine adds its public arguments (a symbol, a numeric id, a sector, a period); typed names, Hebrew text and made-up tool names are never sent.**  
  Proved by: [`test_a_good_call_is_ok_with_version_and_cards_and_no_case`](tests/test_call_outcomes.py), [`test_forecaster_name_not_found_keeps_no_name`](tests/test_call_outcomes.py), [`test_public_case_keeps_only_closed_shape_values`](tests/test_call_outcomes.py), [`test_unknown_tool_is_counted_without_its_name`](tests/test_call_outcomes.py), [`test_hebrew_company_name_is_read_as_its_symbol`](tests/test_call_outcomes.py)
- ✅ **An answered call names at most one item of Eidolum's own (a resolved stock symbol, a forecaster id, a board from the fixed lists, or the id of a well-known name on Eidolum's own list); a portfolio check or a watchlist never does, and a portfolio check sends only its size and answered share as words from fixed lists.**  
  Proved by: [`test_answered_calls_name_one_item_of_ours`](tests/test_learn_from_use.py), [`test_no_item_for_custom_periods_errors_or_tools_about_the_person`](tests/test_learn_from_use.py), [`test_portfolio_and_watchlist_send_no_item_and_portfolio_only_numbers`](tests/test_learn_from_use.py), [`test_mark_item_keeps_only_our_values`](tests/test_learn_from_use.py)
- ✅ **Thirty made-up names never leave the plug-in except in the lookup itself; a well-known name Eidolum does not track is matched only exactly, said plainly, and counted by Eidolum's own id.**  
  Proved by: [`test_thirty_made_up_names_leave_only_in_the_lookup_itself`](tests/test_learn_from_use.py), [`test_a_well_known_untracked_name_is_said_plainly_and_counted_by_id_only`](tests/test_learn_from_use.py), [`test_candidate_matching_is_exact_after_normalising`](tests/test_learn_from_use.py)
- ✅ **The "ask Eidolum to add it" page sends nothing when it opens; it sends what the person typed only when they press Send, in the request body, screened, with its own rate limit; the card opens no address but eidolum.com and that page.**  
  Proved by: [`test_request_page_sends_nothing_on_load_and_only_the_body_on_press`](tests/test_learn_from_use.py), [`test_request_page_has_its_own_rate_limit`](tests/test_learn_from_use.py), [`test_video_miss_carries_the_request_link_and_the_card_allows_only_that_page`](tests/test_learn_from_use.py)

## Answers how people really ask

- ✅ **A company name ('Apple', 'אפל') is read as its symbol and the answer says so; a theme word points to the sector tools, an index fund gets a plain message, and a month or year in a date is read as that period.**  
  Proved by: [`test_company_name_is_read_as_its_symbol`](tests/test_call_outcomes.py), [`test_hebrew_company_name_is_read_as_its_symbol`](tests/test_call_outcomes.py), [`test_theme_word_points_to_the_sector_tools`](tests/test_call_outcomes.py), [`test_index_fund_says_so`](tests/test_call_outcomes.py), [`test_hebrew_forecaster_name_finds_the_firm`](tests/test_call_outcomes.py), [`test_loose_dates_are_read_and_counted`](tests/test_call_outcomes.py), [`test_pick_company_needs_a_clear_fit`](tests/test_call_outcomes.py)

## Never shares what it must not

- ✅ **The visual scorecard makes no network requests and loads nothing from outside.**  
  Proved by: [`test_scorecard_page_is_self_contained`](tests/test_tools.py)

## Does not overstate

- ✅ **On one stock, a record under 10 checked calls carries a caution and a record under 5 shows counts only ("2 of 3 right"), no percentage. The check card leads with the sector and overall records.**  
  Proved by: [`test_one_stock_uses_the_stock_thresholds`](tests/test_tools.py), [`test_check_call_under_five_calls_on_the_stock_shows_counts_not_a_percent`](tests/test_tools.py), [`test_check_call_by_id_reads_narrow_to_wide`](tests/test_tools.py)
- ✅ **The stock card ranks Wall St analysts only, and only those with 10 or more checked calls on the stock (5 or more on a thinly covered stock, which the card says).**  
  Proved by: [`test_ticker_rows_say_where_each_forecaster_comes_from`](tests/test_tools.py), [`test_stock_card_gets_five_wall_st_analysts_however_short_the_list`](tests/test_tools.py), [`test_stock_card_lists_wall_st_analysts_only`](tests/test_tools.py), [`test_ticker_best_list_needs_ten_calls_and_asks_api_for_it`](tests/test_tools.py), [`test_ticker_list_follows_the_api_step_down_to_five`](tests/test_tools.py)
- ✅ **A filtered most-accurate list counts only forecasters with 30 or more checked calls there. When fewer than 10 reach that, it says how far it went down (20 or 10).**  
  Proved by: [`test_accuracy_list_says_which_minimum_it_used`](tests/test_tools.py), [`test_accuracy_list_can_ask_for_short_records`](tests/test_tools.py), [`test_period_accuracy_note_names_the_minimum_used`](tests/test_tools.py)
- ✅ **The leaderboard card lists proven records from every source (Wall St, YouTube, X), each labelled, in the order the board ranked them. A board asked for one source lists that source only, and no board title names the S&P 500.**  
  Proved by: [`test_leaderboard_card_gets_five_proven_records_however_short_the_list`](tests/test_tools.py), [`test_leaderboard_card_lists_proven_records_from_every_source`](tests/test_tools.py), [`test_leaderboard_card_labels_a_youtube_or_x_board_with_that_source`](tests/test_tools.py), [`test_leaderboard_card_says_down_calls_whatever_the_ranking`](tests/test_tools.py)
- ✅ **No big headline number on fewer than 10 calls, and a comparison with no calls on either side says there is nothing to compare.**  
  Proved by: [`test_cards_do_not_overstate_thin_or_missing_records`](tests/test_tools.py)
- ✅ **A call check on a symbol nobody ever called is an error, not an answer about a stock that may not exist.**  
  Proved by: [`test_check_call_on_a_symbol_nobody_called_is_an_error`](tests/test_tools.py)
- ✅ **A search lists the names that start with what was typed before matches found inside a word or a handle.**  
  Proved by: [`test_search_puts_real_name_matches_first`](tests/test_tools.py)
- ✅ **The "checked lately" card shows Wall St results only: the total, the names and the latest calls.**  
  Proved by: [`test_checked_lately_card_gets_wall_st_numbers_with_their_source`](tests/test_tools.py), [`test_checked_lately_card_lists_wall_st_only`](tests/test_tools.py)
- ✅ **The search card appears only when the search is the answer, and flags a record that rests on few calls.**  
  Proved by: [`test_search_card_gets_the_query_and_every_match`](tests/test_tools.py), [`test_search_card_shows_only_when_the_search_is_the_answer`](tests/test_tools.py)
- ✅ **The watchlist card shows every name asked, including the ones with nothing new and the ones not found.**  
  Proved by: [`test_watchlist_card_gets_counts_for_every_name_asked`](tests/test_watchlist_compare.py)
- ✅ **The overview card marks a source that is behind and spells out months with little data.**  
  Proved by: [`test_overview_card_draws_with_or_without_the_freshness_dates`](tests/test_tools.py)
- ✅ **A leaderboard for one year or date range counts only that period, says so on every figure, and is never the 2-year board under another name.**  
  Proved by: [`test_leaderboard_for_one_year`](tests/test_tools.py), [`test_leaderboard_current_year_and_custom_dates`](tests/test_tools.py), [`test_leaderboard_never_passes_the_two_year_board_off_as_a_period`](tests/test_tools.py), [`test_leaderboard_refuses_a_bad_period_before_calling_the_api`](tests/test_tools.py), [`test_leaderboard_period_with_no_rows_says_why`](tests/test_tools.py)
- ✅ **A record that rests on fewer than 30 checked calls gets one plain verdict, "not proven yet", never a hedge for the reader to weigh; the top-calls card and the leaderboard card list only names with a proven record (30+ checked calls, right more than half the time, calls to rise beat the S&P 500).**  
  Proved by: [`test_small_sample_is_flagged_in_summary`](tests/test_tools.py), [`test_sample_warning_grammar`](tests/test_tools.py), [`test_cards_do_not_overstate_thin_or_missing_records`](tests/test_tools.py), [`test_a_record_on_fewer_than_30_checked_calls_is_not_top_ranked`](tests/test_top_calls_now.py)
- ✅ **A count for the last 12 months or 2 years is the full count. If only the latest calls could be counted, the answer and the card say how many.**  
  Proved by: [`test_periods_use_the_api_exact_counts_not_a_capped_page`](tests/test_tools.py), [`test_capped_period_says_how_many_calls_it_counted`](tests/test_tools.py), [`test_card_flags_a_capped_period`](tests/test_tools.py)
- ✅ **Nobody is called most accurate on a stock with fewer than 10 scored calls on it.**  
  Proved by: [`test_ticker_best_list_needs_ten_calls_and_asks_api_for_it`](tests/test_tools.py)
- ✅ **A forecaster is never called inactive when it was Eidolum's own data feed that paused.**  
  Proved by: [`test_activity_states`](tests/test_tools.py), [`test_leaderboard_feed_gap_is_not_inactive`](tests/test_tools.py)
- ✅ **Every source carries the date it is updated through, and months Eidolum did not collect are reported as gaps, not as quiet months.**  
  Proved by: [`test_overview_says_what_date_each_source_is_updated_through`](tests/test_tools.py), [`test_freshness_thin_months_and_ranges`](tests/test_tools.py)
- ✅ **Right / close / wrong counts are shown only when they add up to the total.**  
  Proved by: [`test_leaderboard_hides_split_that_does_not_add_up`](tests/test_tools.py)
- ✅ **Search shows an accuracy figure only when it uses the same definition as the full profile.**  
  Proved by: [`test_search_shows_accuracy_only_when_three_tier`](tests/test_tools.py)
- ✅ **Accuracy comes together with return against the S&P 500 and with the comparison to always saying up.**  
  Proved by: [`test_get_forecaster_by_id_and_slug`](tests/test_tools.py), [`test_leaderboard_market_board_rows`](tests/test_tools.py)
- ✅ **A call check says so when there is no record on the stock, and never words its summary as buy or sell advice.**  
  Proved by: [`test_check_call_no_record_on_the_stock_says_so`](tests/test_tools.py), [`test_check_call_by_id_reads_narrow_to_wide`](tests/test_tools.py)
- ✅ **A firm name is shown only when it comes from Eidolum's own record.**  
  Proved by: [`test_profile_shows_firm_when_present`](tests/test_tools.py)

## Numbers are right

- ✅ **Accuracy for the last 12 months, the last 2 years and the whole career is counted from the calls themselves.**  
  Proved by: [`test_get_forecaster_by_id_and_slug`](tests/test_tools.py), [`test_pages_back_far_enough_and_reports_coverage`](tests/test_tools.py), [`test_paging_stops_at_first_open_call`](tests/test_tools.py)
- ✅ **The 12-month return against the S&P 500 is given only when every call needed for it is available.**  
  Proved by: [`test_twelve_month_return_when_series_has_every_call`](tests/test_tools.py)
- ✅ **Leaderboard filters reach Eidolum exactly as asked, and the default view adds none.**  
  Proved by: [`test_leaderboard_filters_and_shape`](tests/test_tools.py), [`test_leaderboard_default_sends_no_filters`](tests/test_tools.py)
- ✅ **Checked-lately totals are right per source and per forecaster.**  
  Proved by: [`test_recently_scored_all_sources`](tests/test_tools.py), [`test_recently_scored_one_source_and_limit`](tests/test_tools.py)
- ✅ **A call check reads from narrow to wide (this stock, its sector, everything) and picks the exact name when several match.**  
  Proved by: [`test_check_call_by_id_reads_narrow_to_wide`](tests/test_tools.py), [`test_check_call_by_name_picks_exact_match_and_lists_the_rest`](tests/test_tools.py)

## Does not overstate

- ✅ **A comparison names a leader only when both sides have at least 10 calls and the gap is clear; otherwise it says about even or too few calls.**  
  Proved by: [`test_compare_side_by_side_in_a_sector`](tests/test_watchlist_compare.py), [`test_compare_about_even_and_too_few`](tests/test_watchlist_compare.py)

## Numbers are right

- ✅ **A watchlist reports, for each followed forecaster, the calls that got a result and the new calls in the period, and names the ones it could not find.**  
  Proved by: [`test_watchlist_lists_checked_and_new_calls`](tests/test_watchlist_compare.py), [`test_watchlist_ids_unknown_names_and_duplicates`](tests/test_watchlist_compare.py)
- ✅ **A comparison asks Eidolum for the same sector and the same two forecasters, and counts a head-to-head only on stocks both called.**  
  Proved by: [`test_compare_side_by_side_in_a_sector`](tests/test_watchlist_compare.py), [`test_pick_match_prefers_exact_then_prefix`](tests/test_watchlist_compare.py)
- ✅ **On every tool's answer the counts add up, accuracy matches its counts, percentages and dates are well-formed, and links point to eidolum.com.**  
  Proved by: [`test_every_tool_answer_passes_the_rules_offline`](tests/test_quality.py), [`test_rules_catch_a_broken_answer`](tests/test_quality.py)

## Fails safely

- ✅ **When Eidolum's API has a problem, the assistant gets a readable message, not a crash.**  
  Proved by: [`test_api_errors_become_tool_errors`](tests/test_tools.py), [`test_a_failing_tool_is_reported_not_hidden`](tests/test_quality.py)
- ✅ **A missing optional section does not sink the rest of the answer.**  
  Proved by: [`test_get_forecaster_survives_missing_extras`](tests/test_tools.py), [`test_overview_still_works_when_the_summary_endpoint_is_missing`](tests/test_tools.py), [`test_check_call_works_before_the_new_endpoint_is_live`](tests/test_tools.py), [`test_watchlist_activity_missing_is_not_fatal`](tests/test_watchlist_compare.py), [`test_compare_falls_back_without_the_endpoint`](tests/test_watchlist_compare.py)
- ✅ **Unknown names, unknown symbols and bad input get a message that says what to do next.**  
  Proved by: [`test_get_forecaster_not_found_is_actionable`](tests/test_tools.py), [`test_search_no_match_gives_hint`](tests/test_tools.py), [`test_ticker_unknown_and_invalid`](tests/test_tools.py), [`test_check_call_errors_are_actionable`](tests/test_tools.py), [`test_leaderboard_rejects_unknown_source`](tests/test_tools.py), [`test_recently_scored_rejects_bad_arguments`](tests/test_tools.py), [`test_watchlist_nothing_found_is_an_error`](tests/test_watchlist_compare.py), [`test_compare_same_forecaster_or_bad_sector`](tests/test_watchlist_compare.py)

## Numbers are right

- ✅ **A bank is found under the name people type ('J.P. Morgan', 'Citigroup'), and a named forecaster is the bank, not a company of the same name known only from insider filings.**  
  Proved by: [`test_a_bank_is_found_under_the_spelling_people_type`](tests/test_tools.py), [`test_a_named_forecaster_is_the_bank_not_a_filing_of_the_same_name`](tests/test_tools.py), [`test_a_person_is_never_swapped_for_someone_with_the_same_first_name`](tests/test_tools.py)
- ✅ **A stock is checked under the spelling Eidolum stores ('BTC-USD' as BTC, 'BRK/B' as BRK.B), so a forecaster's calls on it are not missed.**  
  Proved by: [`test_call_check_finds_the_stock_under_its_stored_spelling`](tests/test_tools.py)

## Does not overstate

- ✅ **A narrower word than a sector ('oil', 'chips') is answered with the whole sector, and the answer and the card say so.**  
  Proved by: [`test_leaderboard_says_when_a_word_is_narrower_than_the_sector`](tests/test_tools.py)
- ✅ **A portfolio check says, for each holding, who has the best checked record on it (10+ calls on the stock, 5+ flagged) and the newest call each of them made on it, with dates. Analysts who called the stock in the last year come first, and a newest call over a year old is shown as "no call since". It never scores the portfolio or says what to buy, sell or hold, says a past record on a stock does not predict the next call, and names the holdings Eidolum has no data on.**  
  Proved by: [`test_portfolio_check_one_answer_per_holding`](tests/test_portfolio.py), [`test_portfolio_check_never_grades_or_advises`](tests/test_portfolio.py), [`test_portfolio_check_newest_call_from_the_listed_calls_on_an_older_api`](tests/test_portfolio.py), [`test_ticker_calls_rows_carry_the_newest_call_too`](tests/test_portfolio.py), [`test_portfolio_check_says_when_the_newest_call_is_years_old`](tests/test_portfolio.py)
- ✅ **The portfolio card lists Wall St analysts only, one per holding, and lists holdings without data instead of leaving them out.**  
  Proved by: [`test_portfolio_card_reads_the_portfolio_answer_and_lists_wall_st_only`](tests/test_portfolio.py)
- ✅ **A pasted YouTube video gets the calls Eidolum checked in it (stock, up or down, date, right / close / wrong or still open) and the person's whole record. Under 5 checked calls it shows counts, never a percentage, always says one video is not skill, and never passes on the video's title or link.**  
  Proved by: [`test_video_check_lists_the_calls_and_the_whole_record`](tests/test_video.py), [`test_five_checked_calls_get_a_percentage`](tests/test_video.py), [`test_video_answer_never_reads_like_advice`](tests/test_video.py), [`test_video_card_reads_the_video_answer`](tests/test_video.py)
- ✅ **"Decided soon" lists open calls that reach their check date in the period with each caller's own checked record (30+ checked calls first, small records flagged, none shown as "no checked calls yet", never 0%). It says the calls are still open and that nothing in it says which way a stock will go; its card lists Wall St analysts only.**  
  Proved by: [`test_decided_soon_lists_open_calls_with_each_record`](tests/test_decided_soon.py), [`test_decided_soon_never_reads_like_advice`](tests/test_decided_soon.py), [`test_decided_soon_card_lists_wall_st_only`](tests/test_decided_soon.py)
- ✅ **Wall St vs YouTube vs X measures every source the same way (accuracy, up calls vs the S&P 500 as average and middle call, direction vs always saying up, forecasters beating the S&P 500), names a leader only when the gap is clear (otherwise "about even" or "too few calls"), and ranks returns on the middle call so a few huge winners cannot carry a source.**  
  Proved by: [`test_showdown_puts_the_three_sources_side_by_side`](tests/test_source_showdown.py), [`test_showdown_with_one_source_only_names_no_leader`](tests/test_source_showdown.py), [`test_showdown_never_reads_like_advice`](tests/test_source_showdown.py), [`test_showdown_card_reads_the_showdown_answer`](tests/test_source_showdown.py)

## Fails safely

- ✅ **Wall St vs YouTube vs X maps sector names the same way as the other tools, rejects an unknown sector plainly, and on a server that does not offer it yet says so.**  
  Proved by: [`test_showdown_sector_and_period`](tests/test_source_showdown.py), [`test_showdown_on_an_older_server_says_so`](tests/test_source_showdown.py)
- ✅ **"Decided soon" checks the symbol before asking, keeps its filters, and on a server that does not offer it yet says so plainly.**  
  Proved by: [`test_decided_soon_passes_filters_and_validates_the_symbol`](tests/test_decided_soon.py), [`test_decided_soon_limit_and_empty_period`](tests/test_decided_soon.py), [`test_decided_soon_on_an_older_server_says_so`](tests/test_decided_soon.py)
- ✅ **A video Eidolum does not have is a plain answer (not an error) that says it was not checked yet and, when the server saved it, that it was added to the list of requested videos (not checked on the spot), with the date the YouTube data reaches; a link that is not a YouTube video gets a plain message, and only the video id is sent to Eidolum.**  
  Proved by: [`test_video_check_not_tracked_is_a_plain_answer`](tests/test_video.py), [`test_video_not_tracked_but_requested_says_it_was_added`](tests/test_video.py), [`test_reads_every_youtube_link_shape`](tests/test_video.py), [`test_rejects_what_is_not_a_video_link`](tests/test_video.py), [`test_video_check_errors_are_actionable`](tests/test_video.py), [`test_video_check_survives_a_missing_profile`](tests/test_video.py)

## Does not overstate

- ✅ **"What is the best stock to buy?" is answered with what the top-ranked forecasters are calling now: the stocks, how many of them agree (a single forecaster is flagged as one opinion), each person's accuracy and return vs the S&P 500 with the calls behind them, and the call dates. It never says buy, never calls a stock safe or says it will rise, and says that following top forecasters did not reliably beat the S&P 500 in recent years.**  
  Proved by: [`test_up_calls_ranked_by_agreement_with_records_and_dates`](tests/test_top_calls_now.py), [`test_never_reads_as_advice`](tests/test_top_calls_now.py), [`test_sector_source_down_and_split`](tests/test_top_calls_now.py), [`test_nothing_found_says_so_and_points_on`](tests/test_top_calls_now.py)
- ✅ **A stock answer and a forecaster's profile also say what the top-ranked forecasters, or that forecaster, are calling now, with dates and without price targets.**  
  Proved by: [`test_stock_answer_says_what_top_ranked_say_now`](tests/test_top_calls_now.py), [`test_profile_lists_open_calls_newest_first`](tests/test_top_calls_now.py), [`test_now_card_reads_the_answer_and_names_every_proven_record`](tests/test_top_calls_now.py)

## Answers how people really ask

- ✅ **A bank of 130+ ways people ask what to buy, sell or invest in (English and Hebrew, typos, sectors, time frames, things Eidolum does not track) names the tool that answers each, and every entry is a real tool with arguments it accepts.**  
  Proved by: [`test_every_intent_is_asked_in_english_and_hebrew_where_people_ask_it`](tests/test_question_bank.py), [`test_every_entry_is_a_real_tool_with_arguments_it_accepts`](tests/test_question_bank.py)

## Fails safely

- ✅ **On an Eidolum API from before the "calls now" page, the answer falls back to the home page's top picks and says what is missing; a stock answer without it is unchanged.**  
  Proved by: [`test_older_api_falls_back_to_the_home_top_picks`](tests/test_top_calls_now.py), [`test_stock_answer_without_the_simple_page_is_unchanged`](tests/test_top_calls_now.py)
- ✅ **A portfolio check looks up at most 15 holdings with one stock page each, names the ones left out, and one holding that fails or is not a symbol does not sink the rest.**  
  Proved by: [`test_portfolio_check_caps_holdings_and_keeps_going_when_one_fails`](tests/test_portfolio.py), [`test_portfolio_check_company_names_and_garbage`](tests/test_portfolio.py)
- ✅ **A watchlist longer than 10 names is not an error: the first 10 are checked and the rest are named.**  
  Proved by: [`test_watchlist_checks_ten_and_names_the_rest`](tests/test_tools.py)
- ✅ **A full name with dots or an ampersand works where a profile is asked for, and an id or a period that cannot exist gets a plain message.**  
  Proved by: [`test_profile_by_a_name_that_is_not_a_slug`](tests/test_tools.py), [`test_compare_with_an_id_that_does_not_exist_says_so`](tests/test_tools.py), [`test_leaderboard_period_before_the_first_year_is_an_error`](tests/test_tools.py)

## Numbers are right

- ✅ **One fact reads the same in every tool: a sector has one spelling, and a board for a past period does not claim that nobody has open calls.**  
  Proved by: [`test_a_sector_is_spelled_one_way_in_every_tool`](tests/test_tools.py), [`test_period_board_does_not_claim_nobody_has_open_calls`](tests/test_tools.py)
- ✅ **The leaderboard link opens the site's board with the same filters switched on.**  
  Proved by: [`test_leaderboard_link_opens_the_same_board_on_the_site`](tests/test_tools.py)

## Fails safely

- ✅ **A card with a missing field leaves that line out; it never prints "undefined", and a long name wraps inside the card.**  
  Proved by: [`test_card_never_prints_a_missing_value`](tests/test_tools.py)
- ✅ **Input that tries to reach other addresses on the server is rejected.**  
  Proved by: [`test_get_forecaster_rejects_path_tricks`](tests/test_tools.py)
- ✅ **The hosted connector works end to end and reuses answers for a few minutes instead of asking Eidolum again.**  
  Proved by: [`test_hosted_app_end_to_end`](tests/test_http_app.py), [`test_client_cache_returns_copies_and_expires`](tests/test_tools.py)
- ✅ **When Eidolum's server gives up on a slow query, the plug-in asks once more before reporting an error.**  
  Proved by: [`test_one_retry_when_the_api_times_out_on_its_side`](tests/test_tools.py)
- ✅ **Every tool offers a card, and answers are the same with or without it.**  
  Proved by: [`test_scorecard_is_offered_on_every_tool_and_served_as_an_app_page`](tests/test_tools.py), [`test_tool_answers_are_the_same_with_or_without_the_scorecard`](tests/test_tools.py)

## Does not overstate

- ✅ **A stock's "who was right most" lists put the people who called it in the last year first, and an older record says when its newest call on the stock was.**  
  Proved by: [`test_stock_lists_put_people_who_called_it_lately_first`](tests/test_review_fixes.py)
- ✅ **"Top-ranked forecasters" (calls now, the default board) need at least 30 up calls with a result, as on the site's Best board.**  
  Proved by: [`test_a_record_on_fewer_than_30_up_calls_is_not_top_ranked`](tests/test_top_calls_now.py), [`test_leaderboard_default_sends_no_filters`](tests/test_tools.py)

## Never shares what it must not

- ✅ **A name search leaves out people and companies known only from insider filings, unless that exact name was asked for.**  
  Proved by: [`test_search_leaves_out_insider_filers_but_keeps_an_exact_name`](tests/test_review_fixes.py)

## Shows its proof

- ✅ **Every answer says when it was built, and every answer that rests on calls says the date its data reaches.**  
  Proved by: [`test_every_answer_says_when_it_was_built_and_passes_the_rules`](tests/test_proof.py), [`test_as_of_is_the_server_clock`](tests/test_proof.py), [`test_data_through_reuses_the_answers_own_freshness`](tests/test_proof.py), [`test_an_answer_resting_on_no_calls_skips_the_source_dates_request`](tests/test_proof.py)
- ✅ **Every call an answer lists carries its seal as one finished phrase (sealed on a date, before or after its check day; corrected after sealing; or not sealed yet), read in one request for the whole answer. Two lists are the exception until Eidolum's API sends their call numbers: a stock's top-ranked open calls and the calls in a top-calls answer; once it does, they carry seals too. A second rule finds calls by their shape, not their link, so no other call can go without a seal.**  
  Proved by: [`test_every_listed_call_carries_its_seal`](tests/test_proof.py), [`test_labels_are_read_once_per_answer_for_all_its_calls`](tests/test_proof.py), [`test_api_labels_map_to_one_seal_phrase`](tests/test_proof.py), [`test_top_ranked_open_calls_carry_their_seal_once_the_api_sends_ids`](tests/test_proof.py), [`test_a_corrected_and_a_not_yet_sealed_call_are_marked_so`](tests/test_proof.py), [`test_more_than_200_calls_go_in_several_requests`](tests/test_proof.py), [`test_one_call_answers_link_each_calls_check_page`](tests/test_proof.py)
- ✅ **Seal facts are never made up: if the seal service fails, is slow, answers in part or cannot read its own record, the answer goes out without them (never a wrong "not sealed yet"), and answers with no calls carry no seal note.**  
  Proved by: [`test_a_failing_seal_service_never_breaks_or_falsifies_an_answer`](tests/test_proof.py), [`test_a_blind_labels_answer_is_unknown_not_unsealed`](tests/test_proof.py), [`test_a_blind_seal_service_marks_no_call_not_sealed_yet`](tests/test_proof.py), [`test_a_half_answer_from_the_seal_service_writes_nothing`](tests/test_proof.py), [`test_a_slow_seal_service_is_cut_off`](tests/test_proof.py), [`test_answers_without_calls_carry_no_seal_note`](tests/test_proof.py)
- ✅ **One call can be checked by its number or its eidolum.com link: sealed, corrected or not sealed yet, when it was sealed, and how to check the public timestamp yourself, never claiming a call made before Dec 9, 2026 was sealed when it was made.**  
  Proved by: [`test_verify_a_sealed_call_by_number`](tests/test_proof.py), [`test_verify_by_link`](tests/test_proof.py), [`test_verify_bad_input_says_what_to_pass`](tests/test_proof.py), [`test_verify_a_call_made_before_sealing_began`](tests/test_proof.py), [`test_verify_a_corrected_call`](tests/test_proof.py), [`test_verify_a_removed_call`](tests/test_proof.py), [`test_verify_a_call_not_sealed_yet`](tests/test_proof.py), [`test_verify_a_number_no_call_has`](tests/test_proof.py), [`test_verify_when_the_record_cannot_be_read_says_try_again`](tests/test_proof.py), [`test_the_guard_still_blocks_what_the_check_route_sends`](tests/test_proof.py)
- ✅ **The overview and a readable method page say how calls are picked, checked and sealed, the measured error rate of the filter that picks calls, and what Eidolum knows it gets wrong.**  
  Proved by: [`test_overview_carries_the_method_and_the_sealed_record`](tests/test_proof.py), [`test_overview_without_the_sealed_record_still_answers`](tests/test_proof.py), [`test_method_resource_is_the_same_method_as_markdown`](tests/test_proof.py)
- ✅ **The card shows each call's seal in the brand's words (sealed, corrected) and has a one-call seal card; the rules catch any answer that says "locked" or dates a seal before sealing began.**  
  Proved by: [`test_card_shows_the_seal_in_brand_words_and_has_a_verify_card`](tests/test_proof.py), [`test_rules_catch_a_false_seal`](tests/test_proof.py)

## Check it yourself

```
pip install -e ".[test]"
python -m pytest -q                      # every test above
python scripts/live_check.py             # the live check (about 15 read-only requests)
python scripts/quality_report.py --check # this file matches the tests
```

What this report does not cover: whether Eidolum's underlying data is complete (see
`data_freshness` in the tools' answers for that), and how any particular AI assistant
words its reply.

*Generated by `scripts/quality_report.py` from `quality/claims.py`. Do not edit by hand.*
