-- The commit `select` evaluated, and whether the working tree had changes on top of it (#81). Until now `head` was
-- always 'working-tree', and `codetwin push` sent HEAD at push time, which can be a later commit or one without the
-- evaluated edits. Older decisions keep head 'working-tree' and head_dirty null (unknown).
alter table decision add column head_dirty integer;
