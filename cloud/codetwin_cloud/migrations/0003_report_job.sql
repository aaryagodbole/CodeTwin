-- The job of a workflow run that uploaded the report (#79). Two jobs of one run (or the legs of a matrix) share the
-- run id, attempt and commit, so the unique key needs the job too; a retry of one job is still one report. Reports
-- stored before this have job '' and keep their key.
alter table report add column run_job text not null default '';
alter table report drop constraint report_project_id_run_id_run_attempt_head_sha_key;
alter table report add constraint report_run_key unique (project_id, run_id, run_attempt, run_job, head_sha);
