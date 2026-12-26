"""
Agentic Query Routing & Multi-Step Planner (v1.4):
- Zero-overhead deterministic complexity gate (simple questions take the direct fast-path)
- LLM-powered JSON query planner (Gemini ↔ Groq fallback with strict timeout)
- Deterministic rule-based decomposition fallback (multi-question, comparison, compound clauses)
- Safe validation & clamping to max_sub_queries and allowed sources ("doc" | "web" | "both")
"""

import asyncio
import json
import logging
import re
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

VALID_STRATEGIES = ("direct", "decomposed", "comparative", "multi_hop", "hybrid_web")
VALID_SOURCES = ("doc", "web", "both")

_COMPARISON_RE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|difference between|contrast|trade[- ]?offs?|pros and cons|better than)\b",
    re.IGNORECASE,
)
_MULTI_HOP_RE = re.compile(
    r"\b(and also|additionally|furthermore|as well as|relationship between|how does .+ affect|impact of .+ on|reconcile|correlate|combine|in addition)\b",
    re.IGNORECASE,
)
_RECENCY_RE = re.compile(
    r"\b(latest|recent|recently|today|current|currently|news|2025|2026|update|live)\b",
    re.IGNORECASE,
)
_COMPOUND_SPLIT_RE = re.compile(
    r"\s*(?:\band also\b|\bas well as\b|\badditionally\b|;\s*|,\s+(?=what|how|why|when|where|who|which|list|explain|compare))\s*",
    re.IGNORECASE,
)
_COMPARE_PAIR_RE = re.compile(
    r"compare\s+(.+?)\s+(?:and|with|to|vs\.?|versus)\s+(.+?)(?:[?.!]|$)",
    re.IGNORECASE,
)
_DIFF_PAIR_RE = re.compile(
    r"difference(?:s)?\s+between\s+(.+?)\s+and\s+(.+?)(?:[?.!]|$)",
    re.IGNORECASE,
)

# ─── Query Expansion / Rewriting (v2.0) ──────────────────────────────────────

# Deterministic synonym map for query expansion (no LLM call required).
# Maps common terms to related terms that may appear in document text.
_QUERY_SYNONYMS: dict[str, list[str]] = {
    "indemnification": ["liability", "compensation", "hold harmless", "damages"],
    "liability": ["indemnification", "responsibility", "obligation", "damages"],
    "confidential": ["proprietary", "non-disclosure", "NDA", "secret"],
    "confidentiality": ["non-disclosure", "NDA", "proprietary information"],
    "termination": ["expiration", "cancellation", "end", "sunset"],
    "breach": ["violation", "default", "non-compliance"],
    "payment": ["fee", "invoice", "compensation", "remittance"],
    "warranty": ["guarantee", "representation", "covenant"],
    "governing law": ["jurisdiction", "venue", "applicable law"],
    "force majeure": ["act of god", "unforeseeable", "impossibility"],
    "intellectual property": ["IP", "copyright", "patent", "trademark", "trade secret"],
    "data security": ["cybersecurity", "data protection", "information security"],
    "privacy": ["data privacy", "PII", "personal information"],
    "indemnify": ["hold harmless", "defend", "compensate"],
    "audit": ["review", "inspection", "examination"],
    "compliance": ["adherence", "conformance", "regulatory"],
    "royalty": ["licensing fee", "payment", "consideration"],
    "assignment": ["transfer", "delegation", "novation"],
    "waiver": ["release", "relinquishment", "disclaimer"],
    "notice": ["notification", "communication", "alert"],
    "effective date": ["commencement", "start date", "beginning"],
    "term": ["duration", "period", "timeframe"],
    "party": ["parties", "counterparty", "vendor", "customer"],
    "agreement": ["contract", "deal", "arrangement", "understanding"],
    "clause": ["section", "provision", "paragraph", "article"],
    "amendment": ["modification", "change", "revision"],
    "novelty": ["innovation", "originality", "invention"],
    "infringement": ["violation", "unauthorized use", "piracy"],
    "license": ["licence", "permission", "authorization", "permit"],
    "exclusive": ["sole", "singular", "only"],
    "non-exclusive": ["non-sole", "shared"],
    "territory": ["region", "jurisdiction", "area", "domain"],
    "exhibit": ["attachment", "appendix", "annex", "schedule"],
    "recital": ["preamble", "whereas", "background"],
    "covenant": ["promise", "commitment", "undertaking"],
    "representation": ["statement", "assertion", "declaration"],
    "survival": ["continuation", "persistence"],
    "severability": ["invalidity", "unenforceability"],
    "headline": ["title", "heading", "caption"],
    "counterpart": ["copy", "duplicate", "replica"],
    "governing": ["controlling", "applicable", "binding"],
    "dispute": ["conflict", "controversy", "disagreement"],
    "arbitration": ["mediation", "dispute resolution"],
    "remedy": ["relief", "redress", "compensation"],
    "damages": ["compensation", "indemnity", "reparation"],
    "injunction": ["restraint", "order", "directive"],
    "specific performance": ["enforcement", "compliance order"],
    "force": ["power", "strength", "compulsion"],
    "notice period": ["notice term", "advance notice"],
    "material": ["significant", "substantial", "important"],
    "adverse": ["negative", "detrimental", "harmful"],
    "affiliate": ["subsidiary", "parent company", "related entity"],
    "successor": ["assignee", "heir", "replacement"],
    "burden": ["obligation", "responsibility", "duty"],
    "benefit": ["advantage", "gain", "profit"],
    "right": ["entitlement", "privilege", "prerogative"],
    "obligation": ["duty", "responsibility", "commitment"],
    "condition": ["requirement", "prerequisite", "stipulation"],
    "term sheet": ["memorandum", "LOI", "letter of intent"],
    "closing": ["completion", "settlement", "finalization"],
    "escrow": ["trust", "holding", "deposit"],
    "vesting": ["earning", "accrual", "gradual ownership"],
    "dilution": ["reduction", "decrease", "ownership decrease"],
    "valuation": ["appraisal", "assessment", "worth"],
    "cap": ["limit", "ceiling", "maximum"],
    "floor": ["minimum", "base", "bottom"],
    "carve-out": ["exception", "exclusion", "carveout"],
    "prior art": ["existing technology", "preceding invention"],
    "non-obvious": ["inventive", "novel", "creative"],
    "enablement": ["disclosure", "description", "specification"],
    "best mode": ["preferred embodiment", "optimal method"],
    "written description": ["specification", "disclosure"],
    "claim construction": ["claim interpretation", "patent interpretation"],
    "doctrine of equivalents": ["equivalent", "substantial similarity"],
    "prosecution history": ["file wrapper", "application history"],
    "continuation": ["divisional", "continuation-in-part"],
    "provisional": ["temporary", "interim"],
    "non-provisional": ["regular", "utility"],
    "design patent": ["ornamental", "appearance"],
    "utility patent": ["functional", "invention"],
    "plant patent": ["asexual", "botanical"],
}


def expand_query_synonyms(
    query: str,
    max_expansions: int = 2,
) -> list[str]:
    """
    Deterministic query expansion using a synonym map.

    For each matched term in the query, generates an expanded query variant
    where that term is replaced by its synonyms. Returns up to
    `max_expansions` additional query variants (excluding the original).

    This is zero-LLM-cost and works offline.
    """
    if not query or max_expansions <= 0:
        return []

    expansions: list[str] = []
    query_lower = query.lower()

    # Find terms that have synonyms and appear in the query
    matched_terms = [
        (term, syns)
        for term, syns in _QUERY_SYNONYMS.items()
        if term in query_lower
    ]

    # Sort by term length (longest first) to avoid partial overlaps
    matched_terms.sort(key=lambda x: len(x[0]), reverse=True)

    for term, syns in matched_terms:
        if len(expansions) >= max_expansions:
            break
        # Use the first synonym that isn't already in the query
        for syn in syns:
            if syn.lower() in query_lower:
                continue
            expanded = re.sub(
                re.escape(term),
                syn,
                query,
                flags=re.IGNORECASE,
                count=1,
            )
            if expanded != query and expanded not in expansions:
                expansions.append(expanded)
                break

    return expansions


async def expand_query_llm(
    query: str,
    provider: str = "gemini",
    max_expansions: int = 2,
) -> list[str]:
    """
    LLM-based query rewriting. Rewrites the query into `max_expansions`
    paraphrased variants that use different terminology.

    Falls back to synonym expansion on any failure.
    """
    from app.config import settings

    if settings.FORCE_MOCK_LLM:
        return expand_query_synonyms(query, max_expansions)

    expansion_prompt = (
        "You are a query expansion assistant. Rewrite the user's question into "
        f"{max_expansions} different paraphrased versions that use alternative "
        "terminology. Each version should be a standalone search query that could "
        "retrieve relevant document chunks. Return ONLY a JSON array of strings, "
        "no markdown fences, no commentary.\n\n"
        f"Original query: {query}\n"
        f"Max expansions: {max_expansions}\n\n"
        'Example: ["paraphrase 1", "paraphrase 2"]'
    )

    candidates: list[tuple[str, Any]] = []
    if provider == "groq":
        if settings.GROQ_API_KEY:
            candidates.append(("llm_groq", _call_groq_expansion))
        if settings.GEMINI_API_KEY:
            candidates.append(("llm_gemini", _call_gemini_expansion))
    else:
        if settings.GEMINI_API_KEY:
            candidates.append(("llm_gemini", _call_gemini_expansion))
        if settings.GROQ_API_KEY:
            candidates.append(("llm_groq", _call_groq_expansion))

    for label, fn in candidates:
        try:
            raw_text = await asyncio.wait_for(
                asyncio.to_thread(fn, expansion_prompt), timeout=5.0
            )
            parsed = _parse_expansion_json(raw_text, max_expansions)
            if parsed:
                return parsed
        except Exception as err:
            logger.warning(f"Query expansion ({label}) failed: {err}")

    # Fallback to deterministic synonym expansion
    return expand_query_synonyms(query, max_expansions)


def _call_gemini_expansion(prompt: str) -> str:
    from google import genai

    client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options={"timeout": 8000})
    for model_name in ("gemini-2.5-flash", "gemini-1.5-flash"):
        try:
            res = client.models.generate_content(model=model_name, contents=prompt)
            if res and res.text:
                return res.text
        except Exception as err:
            logger.warning(f"Gemini expansion model {model_name} failed: {err}")
    raise RuntimeError("All Gemini expansion models failed")


def _call_groq_expansion(prompt: str) -> str:
    from groq import Groq

    client = Groq(api_key=settings.GROQ_API_KEY)
    for model_name in ("llama-3.3-70b-versatile", "llama3-8b-8192"):
        try:
            completion = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name,
            )
            if completion and completion.choices and completion.choices[0].message.content:
                return completion.choices[0].message.content
        except Exception as err:
            logger.warning(f"Groq expansion model {model_name} failed: {err}")
    raise RuntimeError("All Groq expansion models failed")


def _parse_expansion_json(raw_text: str, max_expansions: int) -> list[str] | None:
    """Parse a JSON array of expansion strings from LLM output."""
    try:
        cleaned = (raw_text or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"```$", "", cleaned).strip()
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            return None
        result = [str(s).strip() for s in parsed if isinstance(s, str) and s.strip()]
        return result[:max_expansions] if result else None
    except (json.JSONDecodeError, ValueError):
        match = re.search(r"\[.*\]", raw_text or "", re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, list):
                    result = [str(s).strip() for s in parsed if isinstance(s, str) and s.strip()]
                    return result[:max_expansions] if result else None
            except (json.JSONDecodeError, ValueError):
                pass
        return None


# ─── Public Entry Point for Query Expansion ──────────────────────────────────

async def expand_query(
    query: str,
    provider: str = "gemini",
    max_expansions: int | None = None,
    use_llm: bool = False,
) -> list[str]:
    """
    Expands a query into paraphrased variants for improved retrieval recall.

    Returns a list of query variants INCLUDING the original query as the first
    element. The caller can retrieve for each variant and merge results.

    - If `use_llm` is True, attempts LLM-based rewriting first.
    - Otherwise uses deterministic synonym expansion (zero LLM cost).
    """
    if max_expansions is None:
        max_expansions = settings.QUERY_EXPANSION_MAX_REWRITES

    if not query or max_expansions <= 0:
        return [query]

    variants: list[str] = [query]

    if use_llm and (settings.GEMINI_API_KEY or settings.GROQ_API_KEY):
        llm_variants = await expand_query_llm(query, provider, max_expansions)
        for v in llm_variants:
            if v and v not in variants:
                variants.append(v)
    else:
        synonym_variants = expand_query_synonyms(query, max_expansions)
        for v in synonym_variants:
            if v not in variants:
                variants.append(v)

    return variants

PLANNER_PROMPT = (
    "You are Lexis Query Planner. Decompose the user's complex inquiry into focused, "
    "independent search sub-queries so retrieval maximizes recall and precision.\n\n"
    "Context:\n"
    "- Has attached documents: {has_doc}\n"
    "- Web search enabled: {web_enabled}\n"
    "- Maximum sub-queries: {max_steps}\n\n"
    "Rules:\n"
    "1. Return ONLY a valid JSON object (no markdown fences, no commentary).\n"
    "2. Choose strategy from: \"direct\", \"decomposed\", \"comparative\", \"multi_hop\", \"hybrid_web\".\n"
    "3. Each step must have: \"query\" (concise standalone search query), "
    "\"source\" (\"doc\", \"web\", or \"both\"), and \"purpose\" (brief 3-7 word label).\n"
    "4. If web search is false, every step's \"source\" MUST be \"doc\".\n"
    "5. Keep steps count between 1 and {max_steps}. Avoid redundant sub-queries.\n\n"
    "JSON Schema:\n"
    "{{\n"
    '  "strategy": "comparative",\n'
    '  "reasoning": "One sentence explaining the decomposition.",\n'
    '  "steps": [\n'
    '    {{"query": "focused search query", "source": "doc", "purpose": "Short goal"}}\n'
    "  ]\n"
    "}}\n\n"
    "User Inquiry: {query}"
)


# ─── Complexity Classifier ───────────────────────────────────────────────────


def assess_query_complexity(
    query: str,
    has_doc: bool = True,
    web_search_enabled: bool = False,
) -> dict[str, Any]:
    """
    Fast deterministic complexity gate (<0.1ms, zero LLM cost).
    Determines whether a query can use the direct fast-path or needs decomposition.
    """
    text = (query or "").strip()
    words = text.split()
    word_count = len(words)
    q_marks = text.count("?")

    is_comparative = bool(_COMPARISON_RE.search(text))
    is_multi_hop = bool(_MULTI_HOP_RE.search(text))
    web_recommended = bool(_RECENCY_RE.search(text))
    split_clauses = [c.strip() for c in _COMPOUND_SPLIT_RE.split(text) if len(c.strip().split()) >= 3]
    has_multiple_clauses = q_marks >= 2 or len(split_clauses) >= 2

    score = 0.0
    reasons: list[str] = []

    if is_comparative:
        score += 0.55
        reasons.append("comparison detected")
    if is_multi_hop:
        score += 0.45
        reasons.append("multi-hop synthesis detected")
    if q_marks >= 2:
        score += 0.6
        reasons.append(f"{q_marks} distinct questions")
    elif has_multiple_clauses:
        score += 0.4
        reasons.append("compound clauses detected")
    if word_count >= 24:
        score += 0.3
        reasons.append("long multi-part inquiry")
    elif word_count >= 16:
        score += 0.15
    if web_recommended and web_search_enabled and has_doc:
        score += 0.5
        reasons.append("combines document and live recency terms")

    score = round(min(1.0, score), 2)
    is_complex = score >= 0.45

    if not is_complex:
        strategy = "hybrid_web" if (web_search_enabled and has_doc and web_recommended) else "direct"
        reasoning = "Direct single-step query routed via fast-path."
    elif is_comparative:
        strategy = "comparative"
        reasoning = f"Decomposed inquiry ({', '.join(reasons)})."
    elif is_multi_hop:
        strategy = "multi_hop"
        reasoning = f"Multi-step retrieval plan ({', '.join(reasons)})."
    elif web_recommended and web_search_enabled and has_doc:
        strategy = "hybrid_web"
        reasoning = f"Splitting across document and web sources ({', '.join(reasons)})."
    else:
        strategy = "decomposed"
        reasoning = f"Breaking compound query into focused searches ({', '.join(reasons)})."

    return {
        "is_complex": is_complex,
        "score": score,
        "strategy": strategy,
        "reasoning": reasoning,
        "web_recommended": web_recommended,
    }


# ─── Deterministic Decomposition Fallback ────────────────────────────────────


def _heuristic_decompose(
    query: str,
    has_doc: bool,
    web_search_enabled: bool,
    max_steps: int,
    assessment: dict[str, Any],
) -> list[dict[str, Any]]:
    text = query.strip()
    default_source = (
        "both"
        if (has_doc and web_search_enabled and assessment["web_recommended"])
        else ("doc" if has_doc else "web")
    )

    raw_steps: list[tuple[str, str, str]] = []

    # 1. Multiple '?' questions
    if text.count("?") >= 2:
        parts = [p.strip(" ,;.") for p in text.split("?") if len(p.strip().split()) >= 2]
        for idx, part in enumerate(parts[:max_steps], start=1):
            src = default_source
            if has_doc and web_search_enabled and _RECENCY_RE.search(part):
                src = "web"
            raw_steps.append((f"{part}?", src, f"Answer part {idx}"))

    # 2. Explicit "compare X and Y" / "difference between X and Y"
    if not raw_steps:
        match = _COMPARE_PAIR_RE.search(text) or _DIFF_PAIR_RE.search(text)
        if match:
            left = match.group(1).strip(" ,;.")
            right = match.group(2).strip(" ,;.")
            if len(left) >= 2 and len(right) >= 2:
                raw_steps.append((f"Key details and provisions for {left}", default_source, f"Analyze {left[:28]}"))
                raw_steps.append((f"Key details and provisions for {right}", default_source, f"Analyze {right[:28]}"))
                if max_steps >= 3:
                    raw_steps.append((text, default_source, "Cross-compare concepts"))

    # 3. Compound clauses joined by connectors
    if not raw_steps:
        clauses = [c.strip(" ,;.") for c in _COMPOUND_SPLIT_RE.split(text) if len(c.strip().split()) >= 3]
        if len(clauses) >= 2:
            for idx, clause in enumerate(clauses[:max_steps], start=1):
                src = default_source
                if has_doc and web_search_enabled and _RECENCY_RE.search(clause):
                    src = "web"
                raw_steps.append((clause, src, f"Retrieve aspect {idx}"))

    # 4. Hybrid doc + web split for recency queries
    if not raw_steps and has_doc and web_search_enabled and assessment["web_recommended"] and max_steps >= 2:
        raw_steps.append((text, "doc", "Check document context"))
        raw_steps.append((text, "web", "Verify latest web info"))

    if not raw_steps:
        raw_steps.append((text, default_source, "Primary search"))

    # Deduplicate by normalized text
    seen: set[str] = set()
    steps: list[dict[str, Any]] = []
    for q_text, src, purpose in raw_steps:
        norm = re.sub(r"\s+", " ", q_text.lower()).strip()
        dedup_key = f"{norm}|{src}"
        if not norm or dedup_key in seen:
            continue
        seen.add(dedup_key)
        steps.append({
            "id": len(steps) + 1,
            "query": q_text,
            "source": src,
            "purpose": purpose,
        })
        if len(steps) >= max_steps:
            break
    return steps


# ─── LLM Query Planner (Gemini ↔ Groq) ──────────────────────────────────────


def _parse_and_validate_plan(
    raw_text: str,
    original_query: str,
    has_doc: bool,
    web_search_enabled: bool,
    max_steps: int,
    planner_label: str,
    complexity_score: float,
) -> dict[str, Any] | None:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None

    if not isinstance(parsed, dict):
        return None

    strategy = str(parsed.get("strategy") or "decomposed").lower()
    if strategy not in VALID_STRATEGIES:
        strategy = "decomposed"

    reasoning = str(parsed.get("reasoning") or "Planned multi-step search.").strip()[:200]
    raw_steps = parsed.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        return None

    steps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_steps:
        if not isinstance(item, dict):
            continue
        q = str(item.get("query") or "").strip()
        if not q:
            continue
        src = str(item.get("source") or ("doc" if has_doc else "web")).lower()
        if src not in VALID_SOURCES:
            src = "doc" if has_doc else "web"
        if not web_search_enabled and has_doc:
            src = "doc"
        elif not has_doc and web_search_enabled:
            src = "web"

        dedup_key = f"{q.lower()}|{src}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        purpose = str(item.get("purpose") or f"Step {len(steps) + 1}").strip()[:60]
        steps.append({
            "id": len(steps) + 1,
            "query": q[:300],
            "source": src,
            "purpose": purpose,
        })
        if len(steps) >= max_steps:
            break

    if not steps:
        return None

    return {
        "strategy": strategy,
        "complexity_score": complexity_score,
        "reasoning": reasoning,
        "planner": planner_label,
        "web_recommended": any(s["source"] in ("web", "both") for s in steps),
        "original_query": original_query,
        "steps": steps,
    }


def _call_gemini_planner(prompt: str) -> str:
    from google import genai

    client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options={"timeout": 10000})
    for model_name in ("gemini-2.5-flash", "gemini-1.5-flash"):
        try:
            res = client.models.generate_content(model=model_name, contents=prompt)
            if res and res.text:
                return res.text
        except Exception as err:
            logger.warning(f"Gemini planner model {model_name} failed: {err}")
    raise RuntimeError("All Gemini planner models failed")


def _call_groq_planner(prompt: str) -> str:
    from groq import Groq

    client = Groq(api_key=settings.GROQ_API_KEY)
    for model_name in ("llama-3.3-70b-versatile", "llama3-8b-8192"):
        try:
            completion = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name,
            )
            if completion and completion.choices and completion.choices[0].message.content:
                return completion.choices[0].message.content
        except Exception as err:
            logger.warning(f"Groq planner model {model_name} failed: {err}")
    raise RuntimeError("All Groq planner models failed")


async def _plan_with_llm(
    query: str,
    provider: str,
    has_doc: bool,
    web_search_enabled: bool,
    max_steps: int,
    complexity_score: float,
) -> dict[str, Any] | None:
    if settings.FORCE_MOCK_LLM:
        return None

    prompt = PLANNER_PROMPT.format(
        query=query,
        has_doc=str(has_doc).lower(),
        web_enabled=str(web_search_enabled).lower(),
        max_steps=max_steps,
    )
    timeout = max(2.0, float(settings.AGENTIC_PLANNER_TIMEOUT_SECONDS))

    candidates: list[tuple[str, Any]] = []
    if provider == "groq":
        if settings.GROQ_API_KEY:
            candidates.append(("llm_groq", _call_groq_planner))
        if settings.GEMINI_API_KEY:
            candidates.append(("llm_gemini", _call_gemini_planner))
    else:
        if settings.GEMINI_API_KEY:
            candidates.append(("llm_gemini", _call_gemini_planner))
        if settings.GROQ_API_KEY:
            candidates.append(("llm_groq", _call_groq_planner))

    for label, fn in candidates:
        try:
            raw_text = await asyncio.wait_for(asyncio.to_thread(fn, prompt), timeout=timeout)
            validated = _parse_and_validate_plan(
                raw_text=raw_text,
                original_query=query,
                has_doc=has_doc,
                web_search_enabled=web_search_enabled,
                max_steps=max_steps,
                planner_label=label,
                complexity_score=complexity_score,
            )
            if validated is not None:
                return validated
        except Exception as err:
            logger.warning(f"Query planner ({label}) failed; trying fallback: {err}")

    return None


# ─── Public Entry Point ──────────────────────────────────────────────────────


async def plan_query(
    query: str,
    provider: str = "gemini",
    has_doc: bool = True,
    web_search_enabled: bool = False,
    enabled: bool | None = None,
    max_sub_queries: int | None = None,
) -> dict[str, Any]:
    """
    Produces an executable search plan for a user inquiry.
    - Simple queries take the zero-overhead 'fast_path'.
    - Complex queries attempt the LLM JSON planner (Gemini ↔ Groq) with timeout,
      falling back to deterministic rule-based decomposition.
    """
    use_routing = settings.AGENTIC_ROUTING_ENABLED if enabled is None else bool(enabled)
    max_steps = max(2, min(6, int(max_sub_queries or settings.AGENTIC_MAX_SUB_QUERIES)))
    default_source = "doc" if has_doc else "web"

    if not use_routing:
        return {
            "strategy": "direct",
            "complexity_score": 0.0,
            "reasoning": "Agentic query routing disabled; executing direct search.",
            "planner": "disabled",
            "web_recommended": False,
            "original_query": query,
            "steps": [{"id": 1, "query": query, "source": default_source, "purpose": "Direct search"}],
        }

    assessment = assess_query_complexity(
        query=query,
        has_doc=has_doc,
        web_search_enabled=web_search_enabled,
    )

    if not assessment["is_complex"]:
        step_src = "both" if (has_doc and web_search_enabled and assessment["web_recommended"]) else default_source
        return {
            "strategy": assessment["strategy"],
            "complexity_score": assessment["score"],
            "reasoning": assessment["reasoning"],
            "planner": "fast_path",
            "web_recommended": assessment["web_recommended"],
            "original_query": query,
            "steps": [{"id": 1, "query": query, "source": step_src, "purpose": "Direct search"}],
        }

    # Complex query: try LLM JSON planner first
    llm_plan = await _plan_with_llm(
        query=query,
        provider=provider,
        has_doc=has_doc,
        web_search_enabled=web_search_enabled,
        max_steps=max_steps,
        complexity_score=assessment["score"],
    )
    if llm_plan is not None:
        return llm_plan

    # Deterministic rule-based fallback
    steps = _heuristic_decompose(
        query=query,
        has_doc=has_doc,
        web_search_enabled=web_search_enabled,
        max_steps=max_steps,
        assessment=assessment,
    )
    strategy = assessment["strategy"] if len(steps) > 1 else "direct"
    return {
        "strategy": strategy,
        "complexity_score": assessment["score"],
        "reasoning": assessment["reasoning"],
        "planner": "heuristic_fallback",
        "web_recommended": assessment["web_recommended"],
        "original_query": query,
        "steps": steps,
    }


def format_plan_instructions(plan: dict[str, Any] | None) -> str:
    """Returns brief prompt guidance when a query was decomposed into multiple steps."""
    if not plan or len(plan.get("steps") or []) <= 1:
        return ""
    lines = ["Multi-Step Research Plan (address each sub-question thoroughly):"]
    for step in plan["steps"]:
        lines.append(f"- Step {step['id']} ({step['purpose']}): {step['query']}")
    return "\n".join(lines) + "\n\n"
