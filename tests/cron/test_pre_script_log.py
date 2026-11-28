"""Pre-script logging + opt-in retry (vjpixel/diaria-studio#14355)."""
import cron.scheduler as scheduler


def _patch(monkeypatch, tmp_path, results):
    import cron.jobs as jobs

    monkeypatch.setattr(jobs, "_job_output_dir", lambda job_id: tmp_path / job_id)
    calls = []

    def _runner(job, script_path, workdir=None, cancel_event=None):
        calls.append(script_path)
        return results[min(len(calls), len(results)) - 1]

    monkeypatch.setattr(scheduler, "_run_job_script_with_claim_heartbeat", _runner)
    return calls


def test_logs_success_attempt(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(True, "registered")])
    assert scheduler._run_pre_script_logged({"id": "j1"}, "reg.sh") == (True, "registered")
    log = (tmp_path / "j1" / "pre-script.log").read_text()
    assert "attempt=1 ok" in log and "registered" in log and len(calls) == 1


def test_failure_not_retried_by_default(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(False, "Script exited with code 1")])
    assert scheduler._run_pre_script_logged({"id": "j1"}, "reg.sh")[0] is False
    assert len(calls) == 1
    assert "attempt=1 FAILED" in (tmp_path / "j1" / "pre-script.log").read_text()


def test_retries_once_then_succeeds(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(False, "Script exited with code 1"), (True, "ok")])
    assert scheduler._run_pre_script_logged({"id": "j1", "script_retries": 1}, "reg.sh") == (True, "ok")
    assert len(calls) == 2
    log = (tmp_path / "j1" / "pre-script.log").read_text().splitlines()
    assert "attempt=1 FAILED" in log[0] and "attempt=2 ok" in log[1]


def test_retry_capped_and_timeout_not_retried(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(False, "boom")])
    assert scheduler._run_pre_script_logged({"id": "j1", "script_retries": 1}, "r.sh")[0] is False
    assert len(calls) == 2
    calls = _patch(monkeypatch, tmp_path, [(False, "Script timed out after 5s")])
    scheduler._run_pre_script_logged({"id": "j2", "script_retries": 3}, "r.sh")
    assert len(calls) == 1


def test_log_failure_never_blocks(monkeypatch, tmp_path):
    import cron.jobs as jobs

    calls = _patch(monkeypatch, tmp_path, [(True, "x")])

    def _boom(job_id):
        raise OSError("disk full")

    monkeypatch.setattr(jobs, "_job_output_dir", _boom)
    assert scheduler._run_pre_script_logged({"id": "j1"}, "r.sh") == (True, "x")
    assert len(calls) == 1


def test_retries_capped_at_five(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(False, "boom")])
    scheduler._run_pre_script_logged({"id": "j1", "script_retries": 1000}, "r.sh")
    assert len(calls) == 6


def test_bad_retries_value_means_zero(monkeypatch, tmp_path):
    for bad in ("abc", -2, None):
        calls = _patch(monkeypatch, tmp_path, [(False, "boom")])
        scheduler._run_pre_script_logged({"id": "j1", "script_retries": bad}, "r.sh")
        assert len(calls) == 1


def test_cancel_and_blocked_not_retried_but_stderr_timeout_is(monkeypatch, tmp_path):
    calls = _patch(monkeypatch, tmp_path, [(False, "Script cancelled because cron fire ownership was lost")])
    scheduler._run_pre_script_logged({"id": "j1", "script_retries": 2}, "r.sh")
    assert len(calls) == 1
    calls = _patch(monkeypatch, tmp_path, [(False, "Script exited with code 1\nstderr:\ncurl: Operation timed out")])
    scheduler._run_pre_script_logged({"id": "j1", "script_retries": 1}, "r.sh")
    assert len(calls) == 2


def test_log_truncated_single_line_and_rotated(monkeypatch, tmp_path):
    _patch(monkeypatch, tmp_path, [(True, "a\nb " + "x" * 5000)])
    scheduler._run_pre_script_logged({"id": "j1"}, "r.sh")
    lines = (tmp_path / "j1" / "pre-script.log").read_text().splitlines()
    assert len(lines) == 1 and "[truncated]" in lines[0]
    monkeypatch.setattr(scheduler, "_PRE_SCRIPT_LOG_MAX_BYTES", 10)
    scheduler._run_pre_script_logged({"id": "j1"}, "r.sh")
    assert (tmp_path / "j1" / "pre-script.log.1").exists()
    assert len((tmp_path / "j1" / "pre-script.log").read_text().splitlines()) == 1


def test_run_job_uses_logged_wrapper(monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "_run_pre_script_logged",
                        lambda job, sp, workdir=None, cancel_event=None: (seen.append(sp) or (True, '{"wakeAgent": false}')))
    scheduler.run_job({"id": "w1", "name": "w", "script": "pre.sh", "prompt": "x"})
    assert seen == ["pre.sh"]
