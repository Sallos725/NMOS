-- NMOS Phase 78 (W2-4, K35): widen `summary.level` to include immutable `arc` rollups
-- (`scene` -> `arc` -> `story`) so long chats (1,000+ turns) bound story input size instead
-- of feeding every scene summary quadratically.
-- Additive constraint widening only: no table rewrite, no data backfill, old rows unchanged.

ALTER TABLE summary DROP CONSTRAINT IF EXISTS summary_level_check;
ALTER TABLE summary ADD CONSTRAINT summary_level_check
    CHECK (level IN ('scene', 'arc', 'story'));
