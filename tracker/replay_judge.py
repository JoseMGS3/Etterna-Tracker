"""Diagnostic bridge from InputData to the pinned Mania Tracker replay judge.

The caller must supply exact, chronological, unshifted song-clock notes
(column, head_ms, tail_ms_or_None) and a freshly measured clock diagnostic.
This is deliberately not a real-profile rejudging CLI yet. The audit is
necessary but not sufficient for played geometry, LN tail or score validity.
"""
import json
import math
from pathlib import Path
import subprocess

from .replay_clock import invalid_score_modifiers
from .replay_events import inspect_timeline
from .state import digest, file_digest
from .bundled_runtime import node_binary,reference_bytes,reference_manifest,child_flags

VERSION = "replay-judge-v2"
UPSTREAM_REV = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay-judge.mjs"


def scoring_mode(chart_category):
    """Use the verified category of the played-rate Dan verdict."""
    if chart_category == "rice":
        return "stable"
    if chart_category in ("ln", "hybrid"):
        return "stable-scorev2"
    raise ValueError("missing or unsupported chart classification")


def prepare_request(timeline, notes, od, clock, *, chart_category, profile_modifiers=None,
                    theoretical_rate=False):
    scoring_mode(chart_category)
    header = timeline.header
    ordinary_rate=math.isfinite(header.rate) and 0.4 < header.rate < 2.5
    if not ordinary_rate and not (theoretical_rate and math.isfinite(header.rate) and header.rate>0):
        raise ValueError("unsupported rate")
    if theoretical_rate and ordinary_rate:
        raise ValueError("theoretical rate flag requires out-of-interval rate")
    if not math.isfinite(od) or not 0 <= od <= 10:
        raise ValueError("invalid OD")
    from .replay_transform import mirror_enabled, blocked_transforms
    if blocked_transforms(profile_modifiers, header.modifiers):
        raise ValueError("invalid score modifier")
    mirror_enabled(profile_modifiers, header.modifiers)
    if invalid_score_modifiers(profile_modifiers, header.modifiers):
        raise ValueError("invalid score modifier")
    residual = clock.get("global_corrected_max_abs_ms")
    if (not clock.get("anchors") or not isinstance(residual, (int, float))
            or not math.isfinite(residual) or not 0 <= residual <= 1
            or clock.get("unmatched_press_references") != 0):
        raise ValueError("clock diagnostic not passed")
    diag = inspect_timeline(timeline, 4)
    if any(diag[k] for k in ("backwards_events", "duplicate_presses",
                             "orphan_releases", "outside_columns",
                             "outside_marker_columns", "held_at_end")):
        raise ValueError("unsupported input sequence")
    return {
        "clock": "unshifted_song_ms", "key_count": 4,
        "chart_category": chart_category,
        "rate": header.rate, "od": od, "global_offset": header.global_offset,
        "header_modifiers": header.modifiers, "profile_modifiers": profile_modifiers,
        **({"theoretical_rate":True} if theoretical_rate else {}),
        "notes": list(notes),
        "events": [{"column": e.column, "is_press": e.is_press,
                    "song_seconds": e.song_seconds} for e in timeline.events],
    }


class ReplayJudge:
    """Persistent NDJSON worker, preserving the original upstream functions."""

    def __init__(self, upstream, node="node"):
        self.upstream = Path(upstream).resolve()
        self.node = node_binary(node)
        self.process = None

    def __enter__(self):
        self.process = subprocess.Popen(
            [self.node, str(SCRIPT), str(self.upstream)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf-8", errors="strict", bufsize=1, **child_flags())
        # Do not turn a dead or uninitialized worker into thousands of
        # per-score pending results. Check the pinned judge and tile module.
        try:
            ready = self._request({"operation":"health"})
            if ready != {"version":VERSION,"upstream_revision":UPSTREAM_REV,"status":"ready"}:
                raise RuntimeError("Replay judge startup failed: "+str(ready.get("error","unexpected health response")))
        except BaseException:
            self.__exit__(None,None,None)
            raise
        return self

    def __exit__(self, *exc):
        if self.process is not None:
            try:
                try:self.process.stdin.close()
                except OSError:pass  # A dead child already closed its pipe.
            finally:
                try:
                    self.process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
                self.process.stdout.close()
                self.process = None

    def _request(self, request):
        if self.process is None:
            raise RuntimeError("open ReplayJudge as a context manager")
        try:
            self.process.stdin.write(json.dumps(request, allow_nan=False,
                                               separators=(",", ":")) + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        except (OSError,UnicodeError) as exc:
            raise RuntimeError(f"Replay judge transport failed (exit={self.process.poll()}): {exc}") from exc
        if not line:
            raise RuntimeError(f"Replay judge terminated (exit={self.process.poll()})")
        try:
            result=json.loads(line)
        except ValueError as exc:
            raise RuntimeError("Replay judge returned malformed protocol data") from exc
        if not isinstance(result,dict):
            raise RuntimeError("Replay judge returned malformed protocol data")
        return result

    def judge(self, request):
        return validate_response(request, self._request(request))

    def rice_tiles(self, base, played, *, hybrid_rice_side=False):
        result = self._request({"operation":"rice_tiles","base":base,"played":played,
                                "hybrid_rice_side":hybrid_rice_side})
        return validate_rice_tiles(played,result)


def validate_rice_tiles(played, result):
    if not isinstance(result,dict):
        raise ValueError("invalid tile response")
    if "error" in result:
        raise ValueError(result["error"])
    primary=result.get("primary_tile")
    secondary=result.get("secondary_tiles")
    if (result.get("policy")!="upstream_4k_rice_tiles_v1"
            or result.get("upstream_revision")!=UPSTREAM_REV
            or result.get("rate")!=played["rate"] or result.get("od")!=played["od"]
            or primary not in ("jack","tech","speed","stamina")
            or not isinstance(secondary,list)
            or any(t not in ("jack","tech","speed","stamina") for t in secondary)
            or len(set([primary,*secondary]))!=1+len(secondary)
            or result.get("jack_damping") is not (primary=="jack")
            or result.get("credit_eligible") is not False
            or "player_dan_credit" not in result or result["player_dan_credit"] is not None):
        raise ValueError("invalid Rice tile response")
    return result


def attach_rice_tiles(result, verdict, row, judge):
    """Additional evidence only; failure must not destroy a valid simulation."""
    if (row.get("primary") or {}).get("family")!="rice":
        return
    try:
        result["rice_tile_evidence"]=judge.rice_tiles(verdict["rate_verdicts"]["1"],row)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
        result["rice_tile_unavailable"]=str(exc)


def validate_response(request, result):
    if not isinstance(result, dict):
        raise ValueError("invalid replay judge response")
    if result.get("version") != VERSION or result.get("upstream_revision") != UPSTREAM_REV:
        raise ValueError("unexpected replay judge version")
    if "error" in result:
        raise ValueError(result["error"])
    if bool(result.get("theoretical_rate")) != bool(request.get("theoretical_rate")):
        raise ValueError("theoretical replay rate policy differs")
    counts = result.get("counts")
    mode = scoring_mode(request["chart_category"])
    indices=request.get("partial_note_indices")
    if indices is not None:
        if (not isinstance(indices,list) or not indices or
                any(type(i) is not int or not 0<=i<len(request["notes"]) for i in indices) or
                sorted(set(indices))!=indices or result.get("partial_note_indices")!=indices or
                result.get("full_attempt") is not False):
            raise ValueError("invalid partial replay response")
        notes=[request["notes"][i] for i in indices]
    else:
        if result.get("full_attempt") is False or "partial_note_indices" in result:
            raise ValueError("unexpected partial replay response")
        notes=request["notes"]
    expected = sum(2 if n[2] is not None and mode == "stable-scorev2" else 1
                   for n in notes)
    accuracy = result.get("accuracy_percent")
    v1 = result.get("accuracy_v1_percent")
    v2 = result.get("accuracy_v2_percent")
    if (result.get("accuracy_mode") != mode
            or result.get("chart_category") != request["chart_category"]
            or result.get("status") != "simulated"
            or result.get("rate") != request["rate"]
            or result.get("od") != request["od"]
            or not isinstance(counts, list) or len(counts) != 7
            or any(type(c) is not int or c < 0 for c in counts)
            or counts[0] != 0 or sum(counts) != expected
            or result.get("total_judgments") != expected
            or any(not isinstance(v, (int, float)) or not math.isfinite(v)
                   or not 0 <= v <= 100 for v in (accuracy, v1, v2))
            or accuracy != (v1 if mode == "stable" else v2)
            or "player_dan_credit" not in result
            or result["player_dan_credit"] is not None):
        raise ValueError("invalid replay judge response")
    signature=result.get("diagnostic_judgment_signature")
    if request.get("diagnostic_judgment_signature") is True:
        from collections import Counter
        if (indices is None or not isinstance(signature,list) or len(signature)!=expected
                or any(not isinstance(e,list) or len(e)!=3 or type(e[0]) is not int
                    or e[1] not in ("note","hold-head","hold-tail","hold-combined")
                    or type(e[2]) is not int or not 1<=e[2]<=6 for e in signature)):
            raise ValueError("invalid diagnostic judgment signature")
        seen=Counter(e[0] for e in signature)
        required={i:2 if request["notes"][i][2] is not None and mode=="stable-scorev2" else 1 for i in indices}
        if seen!=required or [sum(e[2]==j for e in signature) for j in range(7)]!=counts:
            raise ValueError("diagnostic judgment signature coverage differs")
    elif signature is not None:
        raise ValueError("unexpected diagnostic judgment signature")
    return result


class CachedReplayJudge:
    """Cache only validated successful responses for the exact judge request.

    The caller still performs fresh source, replay, marker and eligibility
    validation. No final score eligibility or profile metadata is cached.
    """
    def __init__(self, judge, state):
        self.worker = judge
        self.state = state
        # Verify the pinned object is available even on an all-hit run.
        source = reference_bytes(judge.upstream,"algorithms/replay-judge/mania-replay-judgement.ts")
        import hashlib
        node_version = subprocess.check_output([judge.node, "--version"],**child_flags()).decode().strip()
        import shutil
        node_path = shutil.which(judge.node)
        if not node_path:
            raise FileNotFoundError(judge.node)
        manifest=reference_manifest(judge.upstream)
        self.namespace = digest([VERSION, UPSTREAM_REV, file_digest(SCRIPT),
                                 manifest["files"] if manifest else None,
                                 file_digest(__file__), node_version,
                                 file_digest(node_path), hashlib.sha256(source).hexdigest()])

    def rice_tiles(self, base, played, *, hybrid_rice_side=False):
        # Exact independent key for classification evidence, never score eligibility.
        key=digest([self.namespace,"rice_tiles_v1",base,played,hybrid_rice_side])
        hit=self.state.get("replay",key)
        if hit is not None:
            try:return validate_rice_tiles(played,hit)
            except (ValueError,TypeError,KeyError):
                self.state.hits["replay"]-=1
                self.state.misses["replay"]+=1
        result=validate_rice_tiles(played,self.worker.rice_tiles(base,played,hybrid_rice_side=hybrid_rice_side))
        self.state.put("replay",key,result)
        return result

    def judge(self, request):
        key = digest([self.namespace, request])
        hit = self.state.get("replay", key)
        if hit is not None:
            try:
                return validate_response(request, hit)
            except (ValueError, TypeError, KeyError):
                self.state.hits["replay"] -= 1
                self.state.misses["replay"] += 1
        result = validate_response(request, self.worker.judge(request))
        self.state.put("replay", key, result)
        return result
