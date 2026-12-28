"""Business value figures, worked out only from the audit log. Nothing here is estimated."""
from datetime import datetime

AUTOMATED = {"ASSESSMENT_STARTED", "AI_READ", "JIRA_TASK", "JIRA_DEFECT", "FOLLOW_UP", "DEFECT_VERIFIED", "TICKET_ISSUED", "DEPLOYMENT_REQUESTED", "VERIFIED", "VERIFICATION_FAILED"}


def measure(audit):
    def count(*names):
        return sum(a["action"] in names for a in audit)
    if not audit:
        return {}
    t = [datetime.fromisoformat(a["at"]) for a in audit]
    human = {m: sum(a["detail"]["seconds"] for a in audit if a["action"] == "HUMAN_TIME" and a["detail"]["method"] == m) for m in ("launchops", "manual")}
    end = next((datetime.fromisoformat(a["at"]) for a in audit if a["action"] in ("VERIFIED", "VERIFICATION_FAILED")), None)
    ready = next((datetime.fromisoformat(a["at"]) for a in audit if a["action"] == "STATE" and a["detail"].get("to") == "TPM_REVIEW"), None)
    return {
        "hours_to_ready": round((ready - t[0]).total_seconds() / 3600, 2) if ready else None,
        "hours_to_release_result": round((end - t[0]).total_seconds() / 3600, 2) if end else None,
        "human_minutes_in_launchops": round(human["launchops"] / 60, 1), "human_minutes_manual_baseline": round(human["manual"] / 60, 1) or None,
        "automated_actions": count(*AUTOMATED), "follow_ups": count("FOLLOW_UP"), "defects_opened": count("JIRA_DEFECT"), "defects_verified_fixed": count("DEFECT_VERIFIED"),
        "attempts_refused": count("DENIED"), "approvals_voided": count("APPROVALS_VOIDED"), "ai_reads": count("AI_READ"), "ai_read_failures": sum(a["action"] == "AI_READ" and not a["detail"]["ok"] for a in audit),
    }
