-- Failing test cases in skipped, affected tests for a labelled decision (#82).
-- Stored in the same transaction as decision_outcome so `codetwin push` can send `outcome.failing`
-- without storing the full working-tree TestRun.
create table decision_failure (
    decision_id  integer not null references decision_outcome (decision_id) on delete cascade,
    ordinal      integer not null,
    case_id      text not null,
    primary key (decision_id, ordinal)
) without rowid;
