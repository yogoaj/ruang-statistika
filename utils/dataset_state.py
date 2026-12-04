"""Invalidate dataset-dependent outputs. Account state and quotas live separately."""

_ANALYSIS_KEYS = set("""
chat_history pending_question compute_log _compute_preview deskriptif_figs
validitas_figs validitas_alpha mean_iic inter_item_corr item_total_stats korelasi_scatter
df_clean_no_outlier _outlier_last_sig efa_ai_text efa_results efa_session
scraping_session scraping_log eda_summary regresi uji_beda
""".split())


def clear_analysis(state, keep=()):
    for key in list(state):
        derived = (key in _ANALYSIS_KEYS or key.endswith("_result")
                   or key.startswith(("_png_cache_", "_km_", "_agg_", "_power_")))
        if derived and key not in keep:
            state.pop(key, None)
    state["ai_cache"] = {}
