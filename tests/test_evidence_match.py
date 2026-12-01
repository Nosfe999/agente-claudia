from agent.evidence_match import compare

def test_match_not_confirmation():
    r=compare({"title":"Nvidia CEO resigns effective immediately"},{"status":"retrieved_for_review","excerpt":"Nvidia CEO resigns effective immediately."})
    assert r["status"]=="text_match_requires_review" and not r["event_verified"]

def test_number_mismatch():
    r=compare({"title":"Federal Reserve cuts rates 50 basis points"},{"status":"retrieved_for_review","excerpt":"Federal Reserve cuts rates 25 basis points."})
    assert r["status"]=="unresolved" and r["missing_numbers"]==["50"]

def test_negation_not_confirmation():
    r=compare({"title":"Nvidia CEO resigns effective immediately"},{"status":"retrieved_for_review","excerpt":"Nvidia denies CEO resigns effective immediately."})
    assert not r["event_verified"] and not r["alert_allowed"]

    assert r["status"]=="uncertain_or_contradicted"

def test_future_claim():
    r=compare({"title":"Federal Reserve cuts rates 50 basis points"},{"status":"retrieved_for_review","excerpt":"Federal Reserve may cut rates 50 basis points."})
    assert r["status"]=="uncertain_or_contradicted" and not r["event_verified"]
