"""Live ROI metrics (F05) computed from run progress + scenario hypotheses."""

from .schemas import RoiMetrics
from .scenarios import ScenarioDef


def current_roi(
    done_steps: int, scenario: ScenarioDef, llm_cost_usd: float = 0.0
) -> RoiMetrics:
    """Progressive ROI snapshot: metrics grow as steps complete.

    `llm_cost_usd` is the REAL planner cost measured from token usage (lot 02);
    the per-task figure remains a parametric estimate on top of it.
    """
    total = len(scenario.steps)
    progress = done_steps / total if total else 0.0
    h = scenario.roi

    hours_saved = round(h.hours_saved_total * progress, 2)
    aed_saved = round(hours_saved * h.aed_per_hour, 2)
    ai_cost = round(llm_cost_usd + done_steps * h.ai_cost_per_task_usd, 4)
    # SOMA reduces MTTR toward ~5 min as diagnosis steps complete.
    mttr = round(h.baseline_mttr_minutes * (1 - 0.75 * progress), 1) if h.baseline_mttr_minutes else 0.0

    baseline_hours = h.baseline_hours
    soma_hours = round(max(baseline_hours - hours_saved, 0.05), 2)
    improvement = (
        round((baseline_hours - soma_hours) / baseline_hours * 100, 1)
        if baseline_hours
        else 0.0
    )

    return RoiMetrics(
        tasks_completed=done_steps,
        tasks_total=total,
        hours_saved=hours_saved,
        aed_saved=aed_saved,
        mttr_minutes=mttr,
        ai_cost_usd=ai_cost,
        baseline_comparison={
            "label": "sans SOMA vs avec SOMA",
            "baseline_hours": baseline_hours,
            "soma_hours": soma_hours,
            "baseline_aed": round(baseline_hours * h.aed_per_hour, 2),
            "soma_aed": round(soma_hours * h.aed_per_hour, 2),
            "improvement_pct": improvement,
        },
    )
