-- agent-2026-12-10: undo apply.sql (only the flags it set).
BEGIN;
UPDATE predictions SET is_holding_disclosure = FALSE WHERE id IN (
  SELECT prediction_id FROM agent_label_fixes
  WHERE batch = 'agent-2026-12-10' AND flag = 'is_holding_disclosure');
UPDATE predictions SET is_no_gradeable_claim = FALSE WHERE id IN (
  SELECT prediction_id FROM agent_label_fixes
  WHERE batch = 'agent-2026-12-10' AND flag = 'is_no_gradeable_claim');
UPDATE predictions SET is_reported_speech = FALSE WHERE id IN (
  SELECT prediction_id FROM agent_label_fixes
  WHERE batch = 'agent-2026-12-10' AND flag = 'is_reported_speech');
DELETE FROM agent_label_fixes WHERE batch = 'agent-2026-12-10';
COMMIT;
