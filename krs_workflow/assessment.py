from .models import Assessment, ParsedSource, Verdict, Completeness, RecordStatus
from .parser import period_key


def assess(krs, task_results, plan_complete=True):
    issues, sources, merged, company = [], [], {}, {}
    complete = plan_complete and bool(task_results) and all((r.get("parsed") or {}).get("complete", False) for r in task_results)
    any_source = False
    conflict = False
    for result in task_results:
        reference = result["observation"]
        sources.append(reference)
        issues.extend(result.get("issues", []))
        parsed = result.get("parsed")
        if not parsed: continue
        parsed = ParsedSource.model_validate(parsed).model_dump(mode="json")
        any_source |= parsed["returned_krs"] == krs
        conflict |= "KRS_CONFLICT" in parsed["issues"]
        issues.extend(parsed["issues"])
        if parsed["kind"] == "current" or not company:
            company.update(parsed["company"])
        for mention in parsed["mentions"]:
            key = period_key(mention)
            if mention['period']['status'] in {'EMPTY', 'AMBIGUOUS'}:
                key = (*key, reference, mention['path'])
            if mention["entry_state"] == "historyczny": key = (*key, "historyczny")
            source = {"observation": reference, "retrieved_at": result.get("retrieved_at"), "path": mention["path"], "period_raw": mention["period"]["raw"],
                      "entry_state": mention["entry_state"], "metadata": mention["metadata"]}
            if key not in merged:
                merged[key] = {"scope": mention["scope"], "period": mention["period"], "entry_state": mention["entry_state"], "sources": [source]}
            else:
                merged[key]["sources"].append(source)
                if mention["entry_state"] == "aktualny": merged[key]["entry_state"] = "aktualny"
    mentions = list(merged.values())
    for m in mentions:
        if m["entry_state"] == "nieustalony": issues.append("ENTRY_STATE_UNKNOWN")
    verdict = Verdict.MENTION_CONFIRMED if mentions else Verdict.NO_MENTION_IN_CHECKED_SOURCE if complete else Verdict.UNDETERMINED
    coverage = Completeness.COMPLETE_FOR_SELECTED_PLAN if complete else Completeness.PARTIAL if any_source else Completeness.UNAVAILABLE
    status = RecordStatus.CONFLICTING_EVIDENCE if conflict else RecordStatus.RESOLVED if complete else RecordStatus.NEEDS_MORE_EVIDENCE
    if not plan_complete:
        status = RecordStatus.NEXT_SOURCE_PENDING
        issues.append("PLAN_PENDING")
    if plan_complete and all(r.get("terminal_error") for r in task_results) and not any_source and not conflict:
        status = RecordStatus.FAILED
    return Assessment(krs=krs, sources=sources, company=company, issues=sorted(set(issues)), status=status,
                      verdict=verdict, completeness=coverage, mentions=mentions,
                      next_action={"kind": "FINALIZE_RECORD" if complete else "ESCALATE_RECORD" if plan_complete else "FETCH_FULL", "krs": krs})
