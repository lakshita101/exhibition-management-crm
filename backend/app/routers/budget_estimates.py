import json
import os
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import BudgetEstimate, BudgetEstimateAttachment, BudgetEstimateItem, Client, Exhibition, User
from app.storage import write_bytes

router = APIRouter(prefix="/api/budget-estimates", tags=["Budget Estimator"])
SALES_ROLES = ["Sales Executive", "Sales Manager"]
CATEGORIES = ["Production", "Graphics & branding", "Lighting", "TV / AV", "Transportation", "Contingency"]
# Transcribed from Global Messe — Generalized Booth Cost Sheet, Rate Card.
# The rate card is the source of truth for both deterministic pricing and the
# context supplied to the LLM. Optional components remain zero until confirmed.
RATE_CARD = {
    "production_setup": {"fixed": Decimal("20000"), "per_sqm": Decimal("4166.67"), "note": "Basic setup and main fabrication allowance"},
    "graphics": {"fixed": Decimal("6000"), "per_sqm": Decimal("500"), "note": "Artwork, print setup, and printed graphics"},
    "lighting": {"fixed": Decimal("3500"), "per_sqm": Decimal("250"), "note": "Lighting setup and standard lighting"},
    "transport": {"fixed": Decimal("17000"), "per_sqm": Decimal("0"), "note": "Local logistics base charge"},
    "tv_rental": {"fixed": Decimal("0"), "per_sqm": Decimal("0"), "per_unit": Decimal("5000"), "note": "43–55 inch TV rental per event"},
}
MAX_RATE_PER_SQM = Decimal("10000")
RATE_CARD_AI_CONTEXT = (
    "Approved Global Messe Rate Card (INR): production setup INR 20,000/booth; main fabrication INR 4,166.67/sqm; "
    "artwork/print setup INR 6,000/booth; printed graphics INR 500/sqm; lighting setup INR 3,500/booth; standard lighting INR 250/sqm; "
    "43–55 inch TV INR 5,000/unit/event; LED screen INR 12,000/LED sqm/event; laptop/playback INR 3,500/unit/event; sound system INR 8,000/event; "
    "fish bowl and candy bowl INR 0; supervisor INR 2,500/person/day; electrician INR 1,800/person/day; helper INR 1,200/person/day; "
    "skilled installer/fabricator INR 2,200/person/day; local logistics INR 17,000/project; additional vehicle INR 8,000/trip; contingency defaults to 0%. "
    "Only include optional items when the brief or Sales Executive confirms them."
)
# Planning indices for preliminary estimates. They are intentionally configurable
# assumptions, rather than a replacement for venue/vendor quotations.
CITY_PRICING = {
    "Delhi": {"multiplier": Decimal("0.92"), "rationale": "dense local fabricator network and comparatively efficient NCR logistics"},
    "Ahmedabad": {"multiplier": Decimal("0.94"), "rationale": "competitive fabrication and local labour availability"},
    "Kolkata": {"multiplier": Decimal("0.96"), "rationale": "moderate local setup rates with regional freight planning"},
    "Pune": {"multiplier": Decimal("1.01"), "rationale": "near-baseline fabrication and regional transport costs"},
    "Chennai": {"multiplier": Decimal("1.03"), "rationale": "moderate venue, crew, and regional freight costs"},
    "Bengaluru": {"multiplier": Decimal("1.08"), "rationale": "higher skilled-labour, venue, and logistics costs than Delhi"},
    "Hyderabad": {"multiplier": Decimal("1.12"), "rationale": "higher delivery, venue, and specialist-crew costs than Delhi"},
    "Mumbai": {"multiplier": Decimal("1.18"), "rationale": "premium venue, labour, transport, and access costs"},
}
CITY_ALIASES = {"new delhi": "Delhi", "bangalore": "Bengaluru"}
CLARIFICATION_CATALOG = {
    "production_scope": {
        "label": "Can the production scope be simplified?",
        "help_text": "Confirm whether non-essential fabrication, counters, podiums, or finishes can be reduced without compromising the client brief.",
        "options": [["standard", "Keep the standard rate-card scope"], ["lean", "Use a leaner production scope"]],
    },
    "av_requirement": {
        "label": "How essential is the LED / TV requirement?",
        "help_text": "Ask only when the AV expectation materially prevents the project from fitting the budget.",
        "options": [["two_tvs", "Keep two TVs"], ["one_tv", "Use one essential TV"], ["no_av", "No TV / AV required"]],
    },
    "graphics_scope": {
        "label": "Can graphics and branding be simplified?",
        "help_text": "Confirm whether premium finishes can be replaced with standard or essential branding.",
        "options": [["premium", "Keep premium graphics"], ["standard", "Use standard graphics"], ["essential", "Use essential branding only"]],
    },
    "furniture_requirement": {
        "label": "What furniture level does the client need?",
        "help_text": "Confirm whether only essential furniture is needed or whether the client can supply some items.",
        "options": [["full", "Keep the full furniture scope"], ["essential", "Keep essential furniture only"], ["client_supplied", "Client will supply furniture"]],
    },
}

class EstimatePayload(BaseModel):
    client_id: int | None = None
    exhibition_id: int | None = None
    event_name: str = Field(min_length=2, max_length=160)
    city: str = Field(min_length=2, max_length=80)
    venue: str | None = Field(default=None, max_length=180)
    stall_size_sqm: Decimal = Field(gt=0, le=10000)
    open_sides: int = Field(ge=1, le=4)
    event_start_date: date | None = None
    event_end_date: date | None = None
    installation_deadline: datetime | None = None
    client_budget: Decimal | None = Field(default=None, ge=0)

class EstimateRequest(BaseModel):
    estimate: EstimatePayload
    clarifications: dict[str, str] = Field(default_factory=dict)

def money(value): return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

def gemini_generate(prompt: str, *, response_mime_type: str | None = None) -> str:
    """Generate estimator guidance through Gemini without adding an SDK dependency."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()
    if not model:
        raise RuntimeError("GEMINI_MODEL is not configured")

    generation_config = {"temperature": 0.2, "maxOutputTokens": 512}
    if response_mime_type:
        generation_config["responseMimeType"] = response_mime_type
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }).encode()
    api_base = os.getenv("GEMINI_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    request = Request(
        f"{api_base}/models/{quote(model, safe='')}:generateContent",
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read())
    candidates = payload.get("candidates") or []
    parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
    text = "".join(part.get("text", "") for part in parts).strip()
    if not text:
        raise RuntimeError("Gemini returned no text")
    return text

def city_pricing(city: str):
    normalized = city.strip().casefold()
    canonical = CITY_ALIASES.get(normalized) or next((name for name in CITY_PRICING if name.casefold() == normalized), None)
    if canonical:
        return canonical, CITY_PRICING[canonical]
    return city.strip(), {"multiplier": Decimal("1.00"), "rationale": "baseline planning rate; confirm local vendor and venue costs before approval"}

def calculate(payload: EstimatePayload, clarifications: dict[str, str] | None = None):
    if payload.event_end_date and payload.event_start_date and payload.event_end_date < payload.event_start_date: raise HTTPException(422, "Event end date must be on or after the start date")
    _, pricing = city_pricing(payload.city)
    city_multiplier = pricing["multiplier"]
    answers = clarifications or {}
    production_multiplier = Decimal(".85") if answers.get("production_scope") == "lean" else Decimal("1")
    graphics_multiplier = {"standard": Decimal(".75"), "essential": Decimal(".50")}.get(answers.get("graphics_scope"), Decimal("1"))
    tv_count = {"two_tvs": 2, "one_tv": 1}.get(answers.get("av_requirement"), 0)
    direct_lines = {
        "Production": (RATE_CARD["production_setup"]["fixed"] + payload.stall_size_sqm * RATE_CARD["production_setup"]["per_sqm"]) * city_multiplier * production_multiplier,
        "Graphics & branding": (RATE_CARD["graphics"]["fixed"] + payload.stall_size_sqm * RATE_CARD["graphics"]["per_sqm"]) * city_multiplier * graphics_multiplier,
        "Lighting": (RATE_CARD["lighting"]["fixed"] + payload.stall_size_sqm * RATE_CARD["lighting"]["per_sqm"]) * city_multiplier,
        "TV / AV": RATE_CARD["tv_rental"]["per_unit"] * tv_count,
        "Transportation": RATE_CARD["transport"]["fixed"] * city_multiplier,
        "Contingency": Decimal("0"),
    }
    total = sum(direct_lines.values(), Decimal(0))
    per_sqm_cap = payload.stall_size_sqm * MAX_RATE_PER_SQM
    if total > per_sqm_cap:
        cap_ratio = per_sqm_cap / total
        direct_lines = {category: value * cap_ratio for category, value in direct_lines.items()}
    lines = [{"category": category, "estimated_cost": money(direct_lines[category])} for category in CATEGORIES]
    total = sum((line["estimated_cost"] for line in lines), Decimal(0))
    if total > per_sqm_cap:
        rounding_excess = total - per_sqm_cap
        for line in lines:
            if line["category"] == "Production":
                line["estimated_cost"] = money(line["estimated_cost"] - rounding_excess)
                break
        total = sum((line["estimated_cost"] for line in lines), Decimal(0))
    safe_cost_cap = money(payload.client_budget * Decimal(".90")) if payload.client_budget else None
    budget_feasible = safe_cost_cap is None or total <= safe_cost_cap
    # A client budget is a hard selling-price ceiling. Do not manufacture an
    # over-budget quote when the selected scope cannot retain the required margin.
    proposed = money(payload.client_budget) if payload.client_budget else money(total / Decimal(".82"))
    margin = ((proposed - total) / proposed * 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    status = "Within client budget" if payload.client_budget and budget_feasible else ("Cannot fit client budget safely" if payload.client_budget else "Viable")
    return lines, total, proposed, margin, status, budget_feasible

def ai_summary(payload, total, sell, margin, clarifications: dict[str, str] | None = None):
    client_budget = money(payload.client_budget) if payload.client_budget is not None else None
    safe_cost_target = money(client_budget * Decimal(".90")) if client_budget is not None else None
    savings_needed = max(Decimal(0), total - safe_cost_target) if safe_cost_target is not None else Decimal(0)
    city_name, pricing = city_pricing(payload.city)
    delta_from_delhi = ((pricing["multiplier"] / CITY_PRICING["Delhi"]["multiplier"]) - Decimal("1")) * Decimal("100")
    city_instruction = (
        f"City pricing policy: {city_name} uses a {pricing['multiplier']:.2f} setup-cost multiplier; "
        f"this is {abs(delta_from_delhi):.1f}% {'higher' if delta_from_delhi >= 0 else 'lower'} than Delhi's 0.92 multiplier. "
        f"Rationale: {pricing['rationale']}. Apply this policy to the recommendation; do not treat all cities as the same cost."
    )
    rate_card_instruction = f"{RATE_CARD_AI_CONTEXT} The combined direct cost is capped at INR 10,000/sqm."
    budget_instruction = (
        f"The client budget is INR {client_budget}. To preserve the mandatory 10% minimum gross margin, "
        f"the project cost must be at most INR {safe_cost_target}. "
        + (f"The current scope needs INR {savings_needed} of cost reduction. " if savings_needed else "The current scope already fits safely. ")
        + "Focus on practical scope optimisation: leaner production scope, controlled graphics, reduced AV, and local logistics. "
        "Never recommend a selling price below the client budget or a gross margin below 10%."
        if client_budget is not None
        else "No client budget was supplied. Explain the basis for the recommended price and preserve the mandatory 10% minimum gross margin."
    )
    prompt = (
        "You are an exhibition-project cost estimator. Give a concise, client-ready two-sentence budget recommendation. "
        f"Event: {payload.event_name}; city: {payload.city}; {payload.stall_size_sqm} sqm booth with {payload.open_sides} open sides. "
        f"Current estimated cost: INR {total}; proposed selling price: INR {sell}; gross margin: {margin}%. "
        f"Confirmed sales-executive decisions: {json.dumps(clarifications or {})}. "
        f"{rate_card_instruction} {city_instruction} {budget_instruction} Do not invent quotations, suppliers, or unavailable discounts."
    )
    provider = os.getenv("COST_AI_PROVIDER", "gemini").lower()
    try:
        if provider == "gemini":
            return provider, gemini_generate(prompt)
    except Exception:
        pass
    if client_budget is not None and savings_needed:
        return "deterministic", f"{city_name} pricing reflects {pricing['rationale']}. The current rate-card scope is INR {savings_needed} above the maximum cost that safely supports the client budget; consider a leaner production scope, simplified graphics, and reduced AV while preserving at least a 10% gross margin."
    if client_budget is not None:
        return "deterministic", f"The current rate-card scope fits the client budget while preserving a gross margin of at least 10%. {city_name} pricing reflects {pricing['rationale']}; keep local logistics and the confirmed optional items under review before finalising the quote."
    return "deterministic", f"Estimate uses the approved Rate Card with {payload.open_sides} open sides and {city_name} pricing ({pricing['rationale']}). Recommended selling price preserves a gross margin of at least 10%."

def _questions_from_ids(question_ids: list[str]):
    return [{"id": question_id, **CLARIFICATION_CATALOG[question_id]} for question_id in question_ids if question_id in CLARIFICATION_CATALOG]

def clarification_questions(payload: EstimatePayload):
    _, total, _, _, _, _ = calculate(payload)
    if payload.client_budget is None or total <= money(payload.client_budget * Decimal(".99")):
        return "deterministic", []
    safe_cost = money(payload.client_budget * Decimal(".90"))
    gap_ratio = (total - safe_cost) / safe_cost if safe_cost else Decimal("1")
    if gap_ratio < Decimal(".10"):
        return "deterministic", []
    catalog = {key: {"label": value["label"], "options": value["options"]} for key, value in CLARIFICATION_CATALOG.items()}
    prompt = (
        "You are preparing an exhibition cost estimate. The client budget is a hard ceiling and the gross margin must stay at or above 10%. "
        f"The current cost is INR {total}; the maximum safe project cost is INR {safe_cost}; the gap is INR {money(total - safe_cost)}. "
        f"Event context: {payload.stall_size_sqm} sqm booth in {payload.city} with {payload.open_sides} open sides. "
        f"{RATE_CARD_AI_CONTEXT} The total is capped at INR 10,000/sqm. "
        "Select up to three uncertain, high-cost scope decisions that require a Sales Executive to confirm with the client. "
        "Only ask questions when the scope is materially above budget; do not recommend reductions as a default. "
        f"Return JSON only in this exact shape: {{\"question_ids\":[... ]}} using only these catalog IDs: {json.dumps(catalog)}"
    )
    provider = os.getenv("COST_AI_PROVIDER", "gemini").lower()
    try:
        if provider == "gemini":
            question_ids = json.loads(gemini_generate(prompt, response_mime_type="application/json")).get("question_ids", [])
            return provider, _questions_from_ids(question_ids[:3])
    except Exception:
        pass
    return "deterministic", _questions_from_ids(["production_scope", "av_requirement", "graphics_scope"])

def serialize(row):
    return {"id":row.id,"estimate_code":row.estimate_code,"event_name":row.event_name,"city":row.city,"venue":row.venue,"stall_size_sqm":float(row.stall_size_sqm),"open_sides":row.open_sides,"stall_type":row.stall_type,"client_budget":float(row.client_budget) if row.client_budget is not None else None,"estimated_cost":float(row.estimated_cost),"recommended_selling_price":float(row.recommended_selling_price),"expected_gross_margin":float(row.expected_gross_margin),"budget_status":row.budget_status,"ai_provider":row.ai_provider,"ai_summary":row.ai_summary,"items":[{"category":x.category,"estimated_cost":float(x.estimated_cost)} for x in row.items],"attachments":[{"id":x.id,"category":x.category,"name":x.original_name} for x in row.attachments],"created_at":row.created_at.isoformat()}

@router.post("/clarifications")
def clarify(payload: EstimatePayload, _: User = Depends(require_role(SALES_ROLES))):
    provider, questions = clarification_questions(payload)
    return {"provider": provider, "questions": questions}

@router.post("/calculate")
def preview(request: EstimateRequest, _: User = Depends(require_role(SALES_ROLES))):
    lines,total,sell,margin,status,budget_feasible=calculate(request.estimate, request.clarifications); provider,summary=ai_summary(request.estimate,total,sell,margin,request.clarifications)
    safe_cap = money(request.estimate.client_budget * Decimal(".90")) if request.estimate.client_budget else None
    return {"items":lines,"estimated_cost":total,"recommended_selling_price":sell,"expected_gross_margin":margin,"budget_status":status,"budget_feasible":budget_feasible,"cost_reduction_required":money(max(Decimal(0), total - safe_cap)) if safe_cap is not None else Decimal(0),"ai_provider":provider,"ai_summary":summary}

@router.post("")
def create(request: EstimateRequest, current: User = Depends(require_role(SALES_ROLES)), db: Session = Depends(get_db)):
    payload = request.estimate
    if payload.client_id and not db.query(Client).filter_by(id=payload.client_id, is_archived=False).first(): raise HTTPException(404,"Client not found")
    if payload.exhibition_id and not db.query(Exhibition).filter_by(id=payload.exhibition_id, is_archived=False).first(): raise HTTPException(404,"Exhibition not found")
    lines,total,sell,margin,status,budget_feasible=calculate(payload, request.clarifications); provider,summary=ai_summary(payload,total,sell,margin,request.clarifications)
    if not budget_feasible:
        raise HTTPException(422, "The selected scope cannot fit within the client budget while retaining the required 10% gross margin.")
    row=BudgetEstimate(estimate_code=f"EST-{datetime.utcnow():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}",created_by=current.id,estimated_cost=total,recommended_selling_price=sell,expected_gross_margin=margin,budget_status=status,ai_provider=provider,ai_summary=summary,stall_type="Rate card",**payload.model_dump())
    row.items=[BudgetEstimateItem(**line) for line in lines]; db.add(row); db.commit(); db.refresh(row); return serialize(row)

@router.get("")
def list_estimates(current: User = Depends(require_role(SALES_ROLES)), db: Session = Depends(get_db)):
    query=db.query(BudgetEstimate).order_by(BudgetEstimate.created_at.desc())
    if current.role.name=="Sales Executive": query=query.filter(BudgetEstimate.created_by==current.id)
    return [serialize(row) for row in query.limit(100).all()]

@router.post("/{estimate_id}/attachments")
async def upload_attachment(estimate_id:int, category:str, file:UploadFile=File(...), current:User=Depends(require_role(SALES_ROLES)), db:Session=Depends(get_db)):
    if category not in {"Client Brief","Final Design","Material Marking"}: raise HTTPException(422,"Invalid attachment category")
    row=db.query(BudgetEstimate).filter_by(id=estimate_id).first()
    if not row or (current.role.name=="Sales Executive" and row.created_by!=current.id): raise HTTPException(404,"Estimate not found")
    data=await file.read()
    if not data or len(data)>20*1024*1024: raise HTTPException(413,"File must be between 1 byte and 20 MB")
    original_name=Path(file.filename or "upload").name[:200] or "upload"
    stored=f"{uuid.uuid4().hex}-{original_name}"
    write_bytes("budget_estimates", stored, data, file.content_type or "application/octet-stream")
    row.attachments.append(BudgetEstimateAttachment(category=category,original_name=original_name,stored_name=stored,content_type=file.content_type or "application/octet-stream",size_bytes=len(data),uploaded_by=current.id)); db.commit(); db.refresh(row); return serialize(row)
