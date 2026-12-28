"""Advisory business-impact comparison. Estimates are supplied by the user, never invented."""
import math
from decimal import Decimal, ROUND_HALF_UP

OPTIONS = ("full", "limited", "exclude_feature", "delay")
LABELS = {"full":"Full launch", "limited":"Limited customer rollout", "exclude_feature":"Remove affected feature", "delay":"Delay release"}
FIELDS = ("delay_days","delay_cost_per_day","remediation_cost","incident_probability_pct","incident_impact","customers_affected")

def compare(assessment, options):
    if not isinstance(options, dict) or set(options) != set(OPTIONS):
        raise ValueError("Provide all four options")
    rows=[]
    blockers=[{"id":r["id"],"name":r["name"],"status":r["status"]} for r in assessment["requirements"] if r["status"]!="PASS"]
    for key in OPTIONS:
        item=options[key]
        if not isinstance(item,dict) or set(item)-set(FIELDS)-{"assumptions"}:
            raise ValueError("Invalid option fields")
        nums={}
        for field in FIELDS:
            val=item.get(field)
            if val in (None,""):
                nums[field]=None
                continue
            if type(val) not in (int,float) or not math.isfinite(val) or val<0 or val>1e12:
                raise ValueError("Estimates must be finite, nonnegative numbers")
            if field=="incident_probability_pct" and val>100:
                raise ValueError("Probability must be between 0 and 100 percent")
            if field=="customers_affected" and val!=int(val):
                raise ValueError("Customers affected must be a whole number")
            nums[field]=Decimal(str(val))
        assumptions=item.get("assumptions","")
        if not isinstance(assumptions,str) or len(assumptions)>1000:
            raise ValueError("Assumptions must be text, at most 1000 characters")
        estimate=None
        cost_fields=FIELDS[:-1]
        if all(nums[f] is not None for f in cost_fields):
            estimate=nums["delay_days"]*nums["delay_cost_per_day"]+nums["remediation_cost"]+nums["incident_probability_pct"]/100*nums["incident_impact"]
            estimate=float(estimate.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
        if key=="delay":
            eligibility="ADVISORY_ELIGIBLE"; explanation="Holding release does not bypass any gate."
        elif key=="full" and assessment["ready"]:
            eligibility="ADVISORY_ELIGIBLE"; explanation="Readiness checks pass; human authorization still required."
        elif key=="full":
            eligibility="BLOCKED"; explanation="One or more mandatory readiness checks are not passing."
        else:
            eligibility="REASSESS_SCOPE"; explanation="Changed rollout scope requires separate evidence and approval; no waiver."
        rows.append({"option":key,"label":LABELS[key],"eligibility":eligibility,"reason":explanation,"estimated_cost_usd":estimate,
                     "inputs":{f:float(v) if v is not None else None for f,v in nums.items()},"assumptions":assumptions})
    eligible=[r for r in rows if r["eligibility"]=="ADVISORY_ELIGIBLE"]
    if not assessment["ready"]:
        recommendation="delay"; rationale="Mandatory gates are open. Hold release while alternatives are independently scoped and reassessed."
    elif any(r["estimated_cost_usd"] is None or not r["assumptions"].strip() for r in eligible):
        recommendation=None; rationale="Complete and document estimates for eligible options before comparing costs."
    else:
        best=min(eligible,key=lambda r:r["estimated_cost_usd"])
        recommendation=best["option"]; rationale="Lowest modeled cost among eligible options; leadership must validate assumptions and approve separately."
    return {"advisory_only":True,"fingerprint":assessment["fingerprint"],"blockers":blockers,"options":rows,
            "recommendation":recommendation,"rationale":rationale,"cost_formula":"delay days × daily delay cost + remediation cost + probability × incident impact",
            "limitations":"User estimates, not measured outcomes. No decision here authorizes release or waives a requirement."}
