"""
Analyst subscription notifications — runs hourly.
Finds new predictions from tracked analysts added in the last hour,
notifies subscribed users in-app.

Email moved to the once-a-day digest in jobs/follow_digest.py (2026-12): this
job used to email every follower every hour, with no unsubscribe link.
"""
from datetime import datetime, timedelta
from collections import defaultdict
from sqlalchemy import func

from database import SessionLocal
from models import Forecaster, Prediction, AnalystSubscription
from notifications import create_notification



def run_analyst_notifications(db=None):
    """Check for new analyst predictions in the last hour and notify subscribers."""
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        cutoff = datetime.utcnow() - timedelta(hours=1)

        # Find predictions created in the last hour
        from services.prediction_visibility import visible_clause
        new_preds = (
            db.query(Prediction)
            .filter(Prediction.created_at >= cutoff, visible_clause())
            .order_by(Prediction.forecaster_id, Prediction.created_at.desc())
            .all()
        )

        if not new_preds:
            return

        # Group by forecaster
        by_forecaster = defaultdict(list)
        for p in new_preds:
            by_forecaster[p.forecaster_id].append(p)

        # Load forecaster names
        forecaster_ids = list(by_forecaster.keys())
        forecasters = db.query(Forecaster).filter(Forecaster.id.in_(forecaster_ids)).all()
        name_map = {f.id: f.name for f in forecasters}

        # For each forecaster with new predictions, notify subscribers
        for fid, preds in by_forecaster.items():
            analyst_name = name_map.get(fid)
            if not analyst_name:
                continue

            subs = db.query(AnalystSubscription).filter(
                AnalystSubscription.forecaster_name == analyst_name
            ).all()

            if not subs:
                continue

            pred_summary = ", ".join(
                f"{p.ticker} {'up' if p.direction == 'bullish' else 'down'}"
                for p in preds[:5]
            )
            if len(preds) > 5:
                pred_summary += f" +{len(preds) - 5} more"

            for sub in subs:
                # In-app notification for registered users
                if sub.user_id:
                    create_notification(
                        user_id=sub.user_id,
                        type="analyst_prediction",
                        title=f"New from {analyst_name}",
                        message=f"{analyst_name} just made {len(preds)} new prediction{'s' if len(preds) != 1 else ''}: {pred_summary}",
                        data={
                            "analyst_name": analyst_name,
                            "prediction_count": len(preds),
                        },
                        db=db,
                    )

        db.commit()

        total_notified = sum(len(subs) for subs in [
            db.query(AnalystSubscription).filter(
                AnalystSubscription.forecaster_name == name_map.get(fid)
            ).all()
            for fid in by_forecaster.keys()
        ])
        print(f"[AnalystNotif] {len(new_preds)} new predictions from {len(by_forecaster)} analysts, {total_notified} subscribers notified")

    except Exception as e:
        db.rollback()
        print(f"[AnalystNotif] Error: {e}")
    finally:
        if own_db:
            db.close()

