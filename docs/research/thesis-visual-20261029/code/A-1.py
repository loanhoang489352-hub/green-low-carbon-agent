def _fit_profile_facts(value, quota, envelope, render):
    """Keep each value/evidence record whole, or omit that whole field.

    A compact profile must not retain a bare value while dropping its same-level
    fact_evidence. Unknown/skipped and estimates are selected before exact facts;
    selected records retain every original property without numeric rewriting.
    """
    candidates = []
    for domain, fields in value.get("fact_evidence", {}).items():
        if not isinstance(fields, dict):
            continue
        for field, fact in fields.items():
            if isinstance(fact, dict) and {"value", "status", "source"}.issubset(fact):
                candidates.append((domain, field, fact))
    priority = {"unknown": 0, "skipped": 0, "estimated": 1, "confirmed": 2}
    candidates.sort(key=lambda item: priority.get(item[2].get("status"), 3))
    projected = {"fact_evidence": {}, "intake_answers": {},
                 "fields_total": len(candidates), "omitted_fields": len(candidates)}
