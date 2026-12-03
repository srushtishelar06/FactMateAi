"""Turns database rows into the JSON used by the report interface."""
import difflib
import re


def report_data(report):
    return {
        "id": report.id, "kind": report.kind, "title": report.title, "verdict": report.verdict, "summary": report.summary,
        "text": report.input_text if report.kind != "pdf" else "", "corrected": text_diff(report.input_text, report.corrected_text),
        "imported": report.imported,
        "internal_conflicts": report.internal_conflicts,
        "sources": [{"number": s.number, "url": s.url, "domain": s.domain, "title": s.title, "date": s.published_on,
                     "date_basis": s.date_basis, "type": s.site_type} for s in report.sources],
        "claims": [claim_data(c) for c in report.claims],
    }


def claim_data(c):
    return {
        "n": c.position, "text": c.text, "quote": c.quote, "span": [c.span_start, c.span_end] if c.span_start is not None else None, "page": c.page,
        "type": c.claim_type, "time_sensitive": c.time_sensitive, "entities": c.entities, "queries": c.queries, "verdict": c.verdict,
        "explanation": c.explanation, "correction": c.correction, "uncertainty": c.uncertainty, "confidence": c.confidence,
        "factors": c.confidence_factors, "trace": c.decision_trace,
        "evidence": [{"id": e.id, "source": e.source.number, "stance": e.stance, "directness": e.directness, "quote": e.quote,
                      "passage": e.passage, "reason": e.reason, "value": e.stated_value, "context": e.context,
                      "group": e.independence_group, "quality": e.quality, "factors": e.quality_factors} for e in c.evidence],
        "conflicts": [{"a": x.evidence_a_id, "b": x.evidence_b_id, "kind": x.kind, "nature": x.nature, "explanation": x.explanation} for x in c.conflicts],
    }


def text_diff(before, after):
    """Word-level changes as [[operation, text], ...], or None when nothing changed."""
    if not after or after.strip() == before.strip():
        return None
    a, b = re.findall(r"\s+|[^\s]+", before), re.findall(r"\s+|[^\s]+", after)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["=", "".join(a[i1:i2])])
        else:
            if i2 > i1:
                out.append(["-", "".join(a[i1:i2])])
            if j2 > j1:
                out.append(["+", "".join(b[j1:j2])])
    return out


def report_markdown(report):
    """Plain text version for the Copy button."""
    lines = [f"FactMate AI report: {report.title}", f"Overall: {report.verdict}", report.summary or "", ""]
    for c in report.claims:
        lines += [f"{c.position}. {c.text}", f"   {c.verdict} (confidence: {c.confidence if c.confidence != 'none' else 'not enough evidence'})", f"   {c.explanation or ''}"]
        if c.correction:
            lines.append(f"   Correction: {c.correction}")
        lines.append("")
    if report.sources:
        lines.append("Sources")
        lines += [f"[S{s.number}] {s.title} - {s.url}" for s in report.sources]
    return "\n".join(lines).strip()
