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
