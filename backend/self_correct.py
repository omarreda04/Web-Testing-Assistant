"""The self-correction loop, shared by every model task (code generation now, repairs later).

    call the model -> check the answer with plain Python (free, no tokens)
    -> if there are problems, send ONE short repair prompt containing only the problems
    -> repeat up to max_attempts -> return the BEST attempt (fewest problems),
       whether it was the first, a middle or the last one.

Identical requests are answered from a cache and logged as "reused" (no tokens spent). A reused answer
is checked again, with today's rules and today's files, so it can never bring back something the
checks now reject or overwrite a change made since.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from backend.model_client import ModelError, call_model
from backend.storage import append_model_call

UNUSABLE = 999   # score of an answer that could not be analysed at all (e.g. not valid Python)


def errors_of(issues):
    return [i for i in issues if i["severity"] == "error"]


def cache_key(messages):
    return hashlib.sha256(json.dumps(messages, sort_keys=True).encode("utf-8")).hexdigest()[:32]


def _log(inspection_id, record):
    append_model_call(inspection_id, {"called_at": datetime.now(timezone.utc).isoformat(), **record})


def log_failed_call(inspection_id, purpose, error, started, attempt=1, extra=None):
    """A call that brought no answer (busy provider, rate limit, timeout) is logged too: it cost time, no tokens
    are known. It is shown as failed and kept out of the average response time and the token totals."""
    _log(inspection_id, {"purpose": purpose, "attempt": attempt, "failed": True, "error": str(error)[:300],
                         "status": getattr(error, "status", None), **(extra or {}),
                         "response_time_ms": round((time.perf_counter() - started) * 1000),
                         "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "token_source": "none"})


def best_of(messages, check, repair, *, purpose, inspection_id, max_tokens, max_attempts=3,
            cache_dir=None, force=False, log_extra=None, repair_purpose=None):
    """Run the loop.

    check(answer_text) -> (value or None, issues)   value None = the answer is unusable
    repair(value, answer_text, errors) -> the messages for the next, short repair call
    log_extra: extra fields written to every model-call log line (e.g. the plan's scope)
    repair_purpose: the log name of repair calls (default "repair_" + purpose)
    """
    key = cache_key(messages)
    path = cache_dir / f"{key}.json" if cache_dir else None
    if path and not force and path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            value, issues = check(cached["answer"])     # an older file has no "answer": KeyError, ask again
            if value is not None and not errors_of(issues):
                _log(inspection_id, {"purpose": purpose, "reused": True, "model": cached["model"],
                                     "requested_model": cached["model"], "response_time_ms": 0, "prompt_tokens": 0,
                                     "completion_tokens": 0, "total_tokens": 0, "token_source": "reused", **(log_extra or {})})
                return {**{k: v for k, v in cached.items() if k != "answer"}, "value": value, "issues": issues,
                        "reused": True}
        except (json.JSONDecodeError, KeyError):
            pass   # a broken or outdated cache file is ignored, the model is asked again

    attempts, best = [], None
    for n in range(1, max_attempts + 1):
        started = time.perf_counter()
        try:
            result = call_model(messages, max_tokens=max_tokens)
        except ModelError as e:
            log_failed_call(inspection_id, purpose if n == 1 else (repair_purpose or f"repair_{purpose}"), e, started,
                            n, log_extra)
            if best is None:
                raise
            attempts.append({"attempt": n, "model_error": str(e)})   # keep the best answer we already have
            break
        _log(inspection_id, {"purpose": purpose if n == 1 else (repair_purpose or f"repair_{purpose}"), "attempt": n,
                             **(log_extra or {}), "prompt_chars": sum(len(m["content"]) for m in messages), "prompt": messages,
                             **result})
        value, issues = check(result["answer"])
        errs = errors_of(issues)
        score = len(errs) if value is not None else UNUSABLE
        attempts.append({"attempt": n, "error_count": len(errs), "issues": issues,
                         "response_time_ms": result["response_time_ms"], "prompt_tokens": result["prompt_tokens"],
                         "completion_tokens": result["completion_tokens"], "token_source": result["token_source"]})
        if best is None or score < best["score"]:      # the best attempt wins, not simply the last one
            best = {"score": score, "value": value, "issues": issues, "attempt": n, "model": result["model"],
                    "answer": result["answer"]}
        if score == 0:
            break
        messages = repair(value, result["answer"], errs)

    if best["value"] is None:
        raise ModelError(f"The model did not return a usable answer after {len(attempts)} attempt(s).", 502)
    out = {
        "value": best["value"], "passed": best["score"] == 0, "best_attempt": best["attempt"],
        "issues": best["issues"], "attempts": attempts, "model": best["model"], "reused": False,
        "totals": {
            "calls": sum(1 for a in attempts if "model_error" not in a),
            "prompt_tokens": sum(a.get("prompt_tokens", 0) for a in attempts),
            "completion_tokens": sum(a.get("completion_tokens", 0) for a in attempts),
            "response_time_ms": sum(a.get("response_time_ms", 0) for a in attempts),
        },
    }
    if out["passed"] and path:     # only answers that passed every check are worth reusing
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**out, "answer": best["answer"]}, ensure_ascii=False), encoding="utf-8")
    return out
