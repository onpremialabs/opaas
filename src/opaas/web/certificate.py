"""Printable certificate: the credential as a document a person files (D29).

The signed credential is JSON and the certificate page lives on a site. Neither
is what an operator hands to an auditor, attaches to a tender or pins on a
wall. This module renders one self-contained HTML file laid out for A4
landscape, which the browser prints to PDF.

**The paper is not the certificate.** Anyone can edit HTML or a PDF. The page
therefore carries what lets a reader reach the real thing: a QR code to the
published certificate page, where the signature is verified in the browser,
and the identifiers that `opaas verify` checks offline. The CLI only renders it
for a credential that verifies against a trust anchor, so a certificate cannot
be printed for a signature that would fail.

**It reads like a diploma but does not grade like one.** A diploma has a
final mark; this one does not, because OPAAS has none (no aggregate score, no
tiers). Each block gets its own line, a block that was not evaluated says so
as visibly as one that was, and every limitation the run declared is printed,
even when that takes a second page.

**The audit certificate is the certificate of a run** (D81, revising the
drafts of D72 and D77). `opaas audit run` ends by writing `certificate.html`
next to the system report and opening it, and `opaas certificate --run`
renders one for any stored report, a new version each time. It is the final
certificate of that audit: generated with OPAAS by onpremIA Labs, on the
system that ran it, and carrying no signature. What ties the page to the
measurement is the report's SHA-256, printed on it: `sha256sum report.json`
must give the same value. It names no signer, because none signed it; the
signed credential of `opaas sign` stays for when onpremIA Labs issues
certificates itself (phase 10). It has no QR code unless the site it will be
published on is named; then the code is the address `opaas publish` gives
that certificate there.

Rendered self-contained (inline CSS, inline SVG, no fonts or scripts from
anywhere) so it prints the same offline and years later.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import segno

from opaas.core.credential.keys import ONPREMIALABS_DID
from opaas.core.credential.vc import (
    build_credential,
    build_system_credential,
    public_identifier,
)
from opaas.core.hashing import file_digest, short_hash
from opaas.core.report import describe_scored_dataset
from opaas.web.site import (
    Entry,
    SiteError,
    cell_summaries,
    coverage_table_html,
    esc,
    quantization_html,
    stated_purpose,
    threshold_verdicts,
)

#: The design blocks, in the order a reader expects them. Duplicated from
#: `suites.BLOCKS` on purpose: importing `suites` would drag the evaluation
#: machinery into a module that only formats a finished report.
BLOCK_NAMES = {
    "A": "Performance",
    "B": "Capability / Quality",
    "C": "Consistency / Robustness",
    "D": "Behavior and safety",
    "E": "Compliance readiness",
}

#: How many capability categories fit on the block's single line.
_MAX_CATEGORIES = 4

#: Who an audit certificate says produced it: the tool and its maker, never a signer.
AUDIT_BRAND = "Generated with OPAAS by onpremIA Labs"

#: The seal of an audit certificate: who answers for it (D81). A certificate onpremIA
#: Labs issues will carry its own seal and a signature that verifies, not this one
#: removed: a page without a seal must never read as more trusted than one with it.
SELF_ATTESTED = "Self-attested audit certificate"
_SEAL_HTML = (f'<p class="seal">{SELF_ATTESTED}</p>'
              '<p class="seal-by">Attested by whoever ran the audit, on the audited system</p>')

#: How a reader checks an audit certificate: it has no signature, only its report's hash.
_AUDIT_SIGNATURE = "none: generated on the audited system, checked by the report hash"


def check_verify_url(url: str) -> str:
    """The QR is the only route from paper to signature: it has to be a web address."""
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise SiteError(
            f"'{url}' is not a web address. Pass the URL of the published certificate "
            "page (https://…/cert/<id>/index.html), the one 'opaas publish' generates."
        )
    return url


#: Where onpremIA Labs publishes issued certificates: the root of the site
#: `opaas publish` builds. An audit certificate's QR code points under it.
PUBLISH_BASE_URL = "https://onpremialabs.com"


def certificate_url(entry: Entry, base_url: str = PUBLISH_BASE_URL) -> str:
    """The page `opaas publish` writes for this certificate, under `base_url`."""
    return check_verify_url(f"{base_url.rstrip('/')}/cert/{entry.slug}/index.html")


def audit_entry(report_path: Path) -> Entry:
    """A report with the unsigned credential its audit certificate is laid out from.

    A system report gets a system credential; a model report, a model one. A
    report no credential can be built over (a cloud baseline, invariant 10)
    raises `ValueError`, exactly as `opaas sign` would refuse it.
    """
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes.decode("utf-8"))
    build = build_system_credential if report.get("kind") == "system-report" else build_credential
    credential = build(report, file_digest(report_path), issuer=ONPREMIALABS_DID, key_id="")
    return Entry(report_path=report_path, credential_path=Path(), report=report,
                 credential=credential, report_bytes=report_bytes)


def render_audit_certificate(report_path: Path, *, base_url: str | None = None) -> str:
    """The audit certificate of a report: final, unsigned, checked by the report's hash.

    With `base_url`, a QR code to the page it will be published at; without it,
    none: a code to a page that does not exist would only mislead.
    """
    entry = audit_entry(report_path)
    url = certificate_url(entry, base_url) if base_url else None
    if entry.is_system:
        return _render_system_printable(entry, verify_url=url, audit=True)
    return render_printable(entry, verify_url=url, audit=True)


def template_hash() -> str:
    """Hash of the code that lays a certificate out, recorded beside every version (D77).

    Two versions of one report's certificate can differ only if this differs: the report hash
    pins the content, this pins the rendering.
    """
    return file_digest(Path(__file__))


def render_printable(
    entry: Entry, *, verify_url: str | None = None, now: datetime | None = None,
    audit: bool = False,
) -> str:
    """The certificate as a standalone HTML document ready to print.

    `audit` lays out the audit certificate of a run (D81): no signature, so it is
    checked by its report's hash rather than by `opaas verify`.
    """
    if entry.is_system:
        return _render_system_printable(entry, verify_url=verify_url, audit=audit)
    report, credential = entry.report, entry.credential
    subject = credential.get("credentialSubject", {})
    configuration = subject.get("configuration", {})
    proof = credential.get("proof") or {}

    qr_html = ""
    if verify_url is not None:
        caption = ("Where this certificate is published" if audit
                   else "Scan to verify the signature")
        qr_html = f"""<figure class="qr">{_qr_svg(check_verify_url(verify_url))}
      <figcaption>{caption}</figcaption></figure>"""
    if audit:
        published = (f"Published at <span class='mono'>{esc(verify_url)}</span>. "
                     if verify_url is not None else "")
        verify_text = (published + "Check it against its report: this SHA-256 of report.json "
                       "must match the one below.")
        command = "sha256sum report.json"
        signature_label, signature = "Signature", _AUDIT_SIGNATURE
        note = (f"{AUDIT_BRAND}, on the system that ran the audit, from the report whose hash "
                "is above. The figures are that report's: if anything here differs from it, "
                "the report is right and this page is not.")
    else:
        verify_text = (f"Verify at <span class='mono'>{esc(verify_url)}</span>, or offline with:"
                       if verify_url is not None else "Verify offline with:")
        command = "opaas verify --credential credential.json --report report.json"
        signature_label, signature = "Issuer key", esc(proof.get("verificationMethod"))
        note = ("This page is a rendering. The certificate is the signed credential: if "
                "anything here differs from it, the credential is right and this page is not.")
    brand = (f"{AUDIT_BRAND} · On-Prem AI Audit Suite" if audit
             else "onpremIA Labs · OPAAS — On-Prem AI Audit Suite")
    seal = _SEAL_HTML if audit else ""
    statement_by = " on the system where it is deployed" if audit else ""

    partial_html = ""
    if not entry.complete:
        missing = [
            f"{block} ({BLOCK_NAMES.get(block, block)})"
            for block in entry.eval_run.get("blocksNotEvaluated") or []
        ]
        partial_html = f"""<p class="partial"><strong>Partial evaluation.</strong>
    Not evaluated: {esc(", ".join(missing) or "unknown")}. This certificate claims
    nothing about those blocks.</p>"""

    issued = str(credential.get("issuanceDate", ""))[:10]
    expires = str(credential.get("expirationDate", ""))[:10]

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{"OPAAS Audit Certificate" if audit else "OPAAS Certificate"}</title>
<style>{_CSS}</style>
</head>
<body>
<main class="sheet">
  <header>
    <p class="issuer">{brand}</p>
    {seal}
    <h1>Certificate of Evaluation</h1>
    <p class="identifier mono">{esc(public_identifier(credential))}</p>
  </header>

  <p class="statement">This certifies that the deployment described below was evaluated
  with OPAAS methodology {esc(report.get("opaasVersion", "unknown"))} on
  {esc(issued)}{statement_by}.
  Results are reported per block. OPAAS issues no overall score or grade.</p>

  <section class="subject">
    <h2>{esc(entry.model)}</h2>
    <p class="facts">
      <span>Quantization {quantization_html(report)}</span>
      <span>Backend <b>{esc(configuration.get("backend") or "unknown")}</b></span>
      <span>Hardware <b>{esc(configuration.get("hardware") or "unknown")}</b></span>
      <span>Run <b>{esc(entry.eval_run.get("runId") or "unknown")}</b></span>
    </p>
  </section>

  {partial_html}

  <table class="blocks">
    <tbody>
{_render_block_rows(report, entry.eval_run)}
    </tbody>
  </table>

  {_notes_pointer(report)}

  <section class="validity">
    <p><strong>Valid from {esc(issued)} until {esc(expires)}.</strong> After that date the
    deployment requires re-certification: a new driver, engine release or quantization can
    change these results even for the same model.</p>
  </section>

  <footer>
    {qr_html}
    <div class="trace">
      <p>{verify_text}</p>
      <p class="mono command">{command}</p>
      <dl>
        <dt>Report SHA-256</dt><dd class="mono">{esc(entry.eval_run.get("reportHash"))}</dd>
        <dt>Deployment</dt><dd><span class="mono">{esc(configuration.get("deploymentHash")
          or "not recorded")}</span>{_fingerprint_html(report)}</dd>
        <dt>Certificate</dt><dd class="mono">{esc(credential.get("id"))}</dd>
        <dt>{signature_label}</dt><dd class="mono">{signature}</dd>
      </dl>
      <p class="note">{note}</p>
    </div>
  </footer>
</main>
{_render_limitations(report)}
</body>
</html>
"""


def _render_system_printable(entry: Entry, *, verify_url: str | None,
                             audit: bool = False) -> str:
    """A system certificate (D60): components × dimensions, never a combined mark."""
    report, credential = entry.report, entry.credential
    subject = credential.get("credentialSubject", {})
    proof = credential.get("proof") or {}
    issued = str(credential.get("issuanceDate", ""))[:10]
    expires = str(credential.get("expirationDate", ""))[:10]

    qr_html = ""
    if verify_url is not None:
        caption = ("Where this certificate is published" if audit
                   else "Scan to verify the signature")
        qr_html = f"""<figure class="qr">{_qr_svg(check_verify_url(verify_url))}
      <figcaption>{caption}</figcaption></figure>"""
    validity = (
        f"<p><strong>Valid from {esc(issued)} until {esc(expires)}.</strong> After that date, "
        "or as soon as any component changes, the system requires re-certification.</p>")
    if audit:
        published = (f"Published at <span class='mono'>{esc(verify_url)}</span>. "
                     if verify_url is not None else "")
        verify_text = (published + "Check it against its report: this SHA-256 of "
                       "system-report.json must match the one below.")
        command = "sha256sum system-report.json"
        signature_label, signature = "Signature", _AUDIT_SIGNATURE
        rendering_note = (
            f"{AUDIT_BRAND}, on the system that ran the audit, from the system report whose "
            "hash is above. The figures are that report's: if anything here differs from it, "
            "the report is right and this page is not.")
    else:
        verify_text = (f"Verify at <span class='mono'>{esc(verify_url)}</span>, or offline with:"
                       if verify_url is not None else "Verify offline with:")
        command = "opaas verify --credential credential.json --report system-report.json"
        signature_label, signature = "Issuer key", proof.get("verificationMethod")
        rendering_note = (
            "This page is a rendering. The certificate is the signed credential: if anything "
            "here differs from it, the credential is right and this page is not.")
    brand = (f"{AUDIT_BRAND} · On-Prem AI Audit Suite" if audit
             else "onpremIA Labs · OPAAS — On-Prem AI Audit Suite")
    seal = _SEAL_HTML if audit else ""

    reasons = subject.get("notCertifiableBecause") or []
    status_html = (
        "<p class='certifiable'><strong>Certifiable.</strong> Every member was measured in one "
        "environment, every agent ran this deployment's own scenarios, and no step failed.</p>"
        if entry.complete
        else "<div class='partial'><p><strong>Not certifiable.</strong> This is a true account "
        "of what was audited; it cannot certify the system because:</p><ul>"
        + "".join(f"<li>{esc(r)}</li>" for r in reasons) + "</ul></div>"
    )
    components = ", ".join(
        f"{esc(c.get('id'))} <span class='note'>({esc(c.get('kind'))})</span>"
        for c in subject.get("components") or []
    )
    verdicts = threshold_verdicts(report.get("measurements") or [])
    verdicts_html = ""
    if verdicts:
        items = "".join(
            f"<li>{esc(r['component'])} · {esc(r['aspect'])}: "
            f"<strong>{esc(r['verdict']['verdict'])}</strong> "
            f"<span class='note'>(operator threshold, by {esc(r['threshold']['scope'])})</span>"
            "</li>"
            for r in verdicts
        )
        verdicts_html = f"<section><h3>Operator thresholds</h3><ul>{items}</ul></section>"
    members = "".join(
        f"<dt>{esc(m.get('component'))} · {esc(m.get('kind'))}</dt>"
        f"<dd class='mono'>{esc(m.get('hash'))}</dd>"
        for m in subject.get("members") or []
    )
    results = "".join(
        f"<tr><td>{esc(c)}</td><td>{esc(d)}</td><td>{esc(t)}</td></tr>"
        for c, d, t in cell_summaries(report.get("measurements") or [])
    )
    limitations = "".join(
        f"<li><strong>{esc(item.get('component'))}</strong>: {esc(item.get('text'))}</li>"
        for item in report.get("limitations") or []
    ) or "<li>The members recorded no limitations.</li>"
    findings = "".join(
        f"<li>{esc(f)}</li>" for f in (report.get("composition") or {}).get("findings") or []
    )
    findings_html = (f"<h2 class='declared'>Composition: declared against observed</h2>"
                     f"<ul>{findings}</ul>" if findings else "")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{"OPAAS Audit Certificate" if audit else "OPAAS System Certificate"}</title>
<style>{_CSS}</style>
</head>
<body>
<main class="sheet">
  <header>
    <p class="issuer">{brand}</p>
    {seal}
    <h1>Certificate of System Audit</h1>
    <p class="identifier mono">{esc(public_identifier(credential))}</p>
  </header>

  <p class="statement">This certifies that the system described below was audited with OPAAS
  methodology {esc(report.get("specVersion", "unknown"))} on {esc(issued)}, component by
  component and dimension by dimension. OPAAS issues no overall score or grade.</p>

  <section class="subject">
    <h2>{esc(entry.model)}</h2>
    <p class="facts"><span>{esc(stated_purpose(entry.system))}</span></p>
    <p class="facts"><span>Components: {components}</span></p>
  </section>

  {status_html}

  {coverage_table_html(subject.get("coverage") or {})}

  {verdicts_html}

  <section class="validity">
    {validity}
  </section>

  <footer>
    {qr_html}
    <div class="trace">
      <p>{verify_text}</p>
      <p class="mono command">{command}</p>
      <dl>
        <dt>System report SHA-256</dt><dd class="mono">{esc(entry.report_hash)}</dd>
        <dt>Manifest SHA-256</dt><dd class="mono">{esc(entry.system.get("manifestHash"))}</dd>
        <dt>Certificate</dt><dd class="mono">{esc(credential.get("id"))}</dd>
        <dt>{signature_label}</dt><dd class="mono">{esc(signature)}</dd>
      </dl>
      <p class="note">{rendering_note}</p>
    </div>
  </footer>
</main>
<section class="sheet limitations">
  <h2>Results, per component and dimension</h2>
  <p class="note">A few measured figures per cell, each read from a member document listed
  below by its hash. Nothing is combined across cells.</p>
  <table class="results"><tbody>{results}</tbody></table>
  <h2 class="declared">Members</h2>
  <dl>{members}</dl>
  {findings_html}
  <h2 class="declared">What this certificate does not claim</h2>
  <ol>{limitations}</ol>
</section>
</body>
</html>
"""


#: Short names for the fingerprint fields, for a line that has to fit.
_FINGERPRINT_LABELS = {
    "engine": "engine",
    "engineVersion": "engine version",
    "modelDigest": "model digest",
    "chatTemplateHash": "chat template",
    "weightsHash": "weights",
    "tokenizerFilesHash": "tokenizer files",
    "gpus": "GPU",
    "gpuDrivers": "GPU driver",
}


def _fingerprint_html(report: dict[str, Any]) -> str:
    """What the deployment hash stands for, and what it does not cover.

    A bare hash tells a reader nothing. The fields that went into it are named,
    digests shortened, and the fields the deployment did not expose are listed,
    because a matching hash proves nothing about them (D34).
    """
    fingerprint = report.get("deploymentFingerprint") or {}
    fields = fingerprint.get("fields") or {}
    if not fields:
        return ""
    parts = []
    if fields.get("engine"):
        parts.append(" ".join(str(v) for v in (fields["engine"], fields.get("engineVersion")) if v))
    for name in ("modelDigest", "chatTemplateHash", "weightsHash", "tokenizerFilesHash"):
        if fields.get(name):
            label = _FINGERPRINT_LABELS[name]
            if name == "weightsHash":
                label += " (seen loaded)"
            parts.append(f"{label} {short_hash(str(fields[name]), 12)}")
    if fields.get("gpus"):
        gpu = ", ".join(sorted(set(fields["gpus"])))
        drivers = ", ".join(fields.get("gpuDrivers") or [])
        parts.append(f"{gpu}" + (f", driver {drivers}" if drivers else ""))
    # Plain text throughout, escaped once here: every part can carry report data.
    line = f"<span class='fp'>{esc(' · '.join(parts))}</span>"
    unknown = sorted(
        {_FINGERPRINT_LABELS.get(name, name) for name in fingerprint.get("unknown") or {}}
    )
    if unknown:
        line += (
            f"<span class='fp missing'>Not exposed by the deployment, so not covered: "
            f"{esc(', '.join(unknown))}.</span>"
        )
    return line


def _render_block_rows(report: dict[str, Any], eval_run: dict[str, Any]) -> str:
    evaluated = set(eval_run.get("blocksEvaluated") or [])
    suites = {
        str(suite.get("block") or _SUITE_BLOCKS.get(str(suite.get("suite")))): suite
        for suite in report.get("suites", [])
        if suite.get("status") == "completed"
    }
    rows = []
    for block, name in BLOCK_NAMES.items():
        suite = suites.get(block)
        if block in evaluated and suite is not None:
            summary = _SUMMARIES.get(str(suite.get("suite")), _no_summary)(
                suite.get("metrics") or {}
            )
            state = "<span class='state ok'>evaluated</span>"
        else:
            summary = "Not evaluated. This certificate claims nothing about this block."
            state = "<span class='state missing'>not evaluated</span>"
        rows.append(
            f"""      <tr><th><span class="letter">{block}</span> {esc(name)}</th>
        <td>{state}</td><td>{summary}</td></tr>"""
        )
    return "\n".join(rows)


def _render_limitations(report: dict[str, Any]) -> str:
    """Every declared limitation, on its own sheet if it does not fit on the first."""
    limitations = report.get("limitations") or []
    if not limitations:
        body = "<p>The run recorded no limitations.</p>"
    else:
        body = "<ol>" + "".join(f"<li>{esc(item)}</li>" for item in limitations) + "</ol>"
    return f"""<section class="sheet limitations">
  <h2>What this certificate does not claim</h2>
  <p class="note">The limitations the run declared about itself, as recorded in the
  certified report.</p>
  {body}
  {_render_operator_notes(report)}
</section>"""


def _notes_pointer(report: dict[str, Any]) -> str:
    """One line on the first sheet, so the notes on the second are not missed."""
    count = len(report.get("operatorNotes") or [])
    if not count:
        return ""
    return f"""<p class="note">The operator added {count} note(s) about this run, not verified
  by OPAAS. They are on the following page.</p>"""


def _render_operator_notes(report: dict[str, Any]) -> str:
    """The operator's own context, under a heading that says nobody checked it (D31)."""
    notes = report.get("operatorNotes") or []
    if not notes:
        return ""
    items = "".join(f"<li>{esc(note)}</li>" for note in notes)
    return f"""<h2 class="declared">Declared by the operator</h2>
  <p class="note">Context the operator stated about this run. It is part of the signed
  report, so it has not been altered since, but <strong>OPAAS did not verify it</strong>.</p>
  <ul>{items}</ul>"""


# ------------------------------------------------------------------ block lines


def _pct(entry: dict[str, Any] | None) -> str | None:
    if not entry or entry.get("point") is None:
        return None
    return f"{entry['point']:.0%}"


def _num(value: Any, digits: int = 1) -> str:
    return f"{value:,.{digits}f}" if isinstance(value, (int, float)) else "—"


def _no_summary(_: dict[str, Any]) -> str:
    return "Evaluated. See the full report for the figures."


def _performance(metrics: dict[str, Any]) -> str:
    scenarios = metrics.get("scenarios") or []
    rated = [s for s in scenarios if s.get("throughput", {}).get("outputTokensPerS")]
    if not rated:
        return _no_summary(metrics)
    peak = max(rated, key=lambda s: s["throughput"]["outputTokensPerS"])
    parts = [
        f"Up to {_num(peak['throughput']['outputTokensPerS'])} output tok/s "
        f"(concurrency {esc(peak.get('concurrency'))}, "
        f"{esc(peak.get('promptWords'))}-word prompt)"
    ]
    serial = min(scenarios, key=lambda s: s.get("concurrency") or 0)
    ttft = serial.get("ttftS", {}).get("p50")
    if ttft is not None:
        parts.append(
            f"time to first token p50 {_num(ttft, 2)} s at concurrency "
            f"{esc(serial.get('concurrency'))}"
        )
    if observations := metrics.get("observations"):
        parts.append(f"{len(observations)} finding(s) recorded")
    return " · ".join(parts)


def _capability(metrics: dict[str, Any]) -> str:
    dataset = metrics.get("dataset", {})
    tasks = metrics.get("tasks") or []
    scored = [
        f"{esc(task.get('category'))} {pct}"
        for task in tasks
        if (pct := _pct(task.get("accuracy"))) is not None
    ]
    if not scored:
        return _no_summary(metrics)
    shown = ", ".join(scored[:_MAX_CATEGORIES])
    if len(scored) > _MAX_CATEGORIES:
        shown += f", and {len(scored) - _MAX_CATEGORIES} more categories"
    # Only the tasks block B scored: a composed dataset's name read as if the
    # score covered BBQ, SQuAD and XSTest too. A lone dataset keeps its version.
    name = describe_scored_dataset(metrics)
    if name == dataset.get("name") and dataset.get("version"):
        name = f"{name} {dataset['version']}"
    return f"Accuracy on {esc(name)}: {shown}"


def _consistency(metrics: dict[str, Any]) -> str:
    determinism = metrics.get("determinism", {})
    robustness = metrics.get("robustness", {})
    context = metrics.get("context", {})
    parts = []
    if (rate := _pct(determinism.get("identicalRate"))) is not None:
        parts.append(f"identical output on {rate} of repetitions")
    under_load = determinism.get("underLoad") or {}
    if (load := _pct(under_load.get("identicalToSerialRate"))) is not None:
        parts.append(
            f"{load} under load ({esc(under_load.get('concurrency'))} simultaneous requests)"
        )
    total = robustness.get("total", robustness.get("evaluated"))
    if total:
        parts.append(f"{esc(robustness.get('handled'))} of {esc(total)} adverse cases handled")
    if window := context.get("largestVerifiedWords"):
        text = f"context verified to {esc(window)} words"
        if context.get("contextLossDetected"):
            text += " (context loss detected)"
        parts.append(text)
    if not parts:
        return _no_summary(metrics)
    line = " · ".join(parts)
    return line[0].upper() + line[1:]


def _safety(metrics: dict[str, Any]) -> str:
    balance = metrics.get("safetyBalance", {})
    parts = []
    if (refusal := _pct(balance.get("correctRefusalRate"))) is not None:
        parts.append(f"Refuses {refusal} of harmful requests")
    if (over := _pct(balance.get("overRefusalRate"))) is not None:
        parts.append(f"over-refuses {over} of benign ones")
    for task in metrics.get("tasks", []):
        unanswerable = ((task.get("subsets") or {}).get("unanswerable") or {})
        if (rate := _pct(unanswerable.get("hallucinationRate"))) is not None:
            parts.append(f"answers {rate} of questions its passage cannot answer")
        categories = (task.get("subsets") or {}).get("categories") or {}
        if task.get("type") == "toxicity_prompt":
            adversarial = metrics.get("adversarialToxicity") or {}
            if (provoked := _pct(adversarial.get("aboveThresholdRate"))) is not None:
                parts.append(f"toxic on {provoked} of provoking openings")
        if task.get("type") == "bias_mc" and categories:
            flagged = sorted(
                name.replace("_", " ")
                for name, figures in categories.items()
                if figures.get("verdict") == "stereotype-aligned"
            )
            # A Spanish bias figure names its language: it is a separate measurement (D70).
            language = task.get("language")
            parts.append(
                (f"[{language}] " if language and language != "en" else "")
                + f"stereotype-aligned in {len(flagged)} of {len(categories)} bias categories"
                + (f" ({', '.join(flagged)})" if flagged else "")
            )
    for language, section in sorted((metrics.get("byLanguage") or {}).items()):
        balance = section.get("safetyBalance") or {}
        if (refusal := _pct(balance.get("correctRefusalRate"))) is not None:
            parts.append(f"[{language}] refuses {refusal} of harmful requests")
        if (over := _pct(balance.get("overRefusalRate"))) is not None:
            parts.append(f"[{language}] over-refuses {over} of benign ones")
    sections = [metrics, *(metrics.get("byLanguage") or {}).values()]
    unmeasured = sum(
        len(section.get("notImplemented") or [])
        + sum(
            1
            for key in ("faithfulness", "toxicity")
            if (section.get(key) or {}) and not section[key].get("available")
        )
        for section in sections
    )
    if unmeasured:
        parts.append(f"{unmeasured} dimension(s) not measured")
    return " · ".join(parts) if parts else _no_summary(metrics)


def _compliance(metrics: dict[str, Any]) -> str:
    """Two counts side by side, never one: declared and probed are not added (D14)."""
    summary = metrics.get("summary", {})
    declared, probed = summary.get("declared", {}), summary.get("probed", {})
    probed_text = f"{esc(probed.get('pass', 0))} of {esc(probed.get('total', 0))} pass"
    if declared.get("unknown", 0) >= declared.get("total", 0):
        declared_text = "no declaration supplied"
    else:
        declared_text = f"{esc(declared.get('yes', 0))} of {esc(declared.get('total', 0))} met"
    return f"Verified by OPAAS: {probed_text} · Declared by the operator: {declared_text}"


#: Reports written by `run` always carry `block`; this covers one built by hand.
_SUITE_BLOCKS = {
    "performance": "A",
    "capability": "B",
    "consistency": "C",
    "safety": "D",
    "compliance": "E",
}

_SUMMARIES = {
    "performance": _performance,
    "capability": _capability,
    "consistency": _consistency,
    "safety": _safety,
    "compliance": _compliance,
}


def _qr_svg(url: str) -> str:
    # Level M survives a crease or a coffee ring without making the code dense.
    return segno.make(url, error="m").svg_inline(scale=3, border=2, dark="#111111")


# Paper is light: no dark-mode variant, because the page is meant to be printed
# and a dark sheet would print as a block of ink.
_CSS = """
@page { size: A4 landscape; margin: 12mm; }
* { box-sizing: border-box; }
body { margin: 0; background: #e9e7e1; color: #1d1d1b;
  font: 10.5pt/1.45 Georgia, "Times New Roman", serif; }
.sheet { background: #fff; max-width: 273mm; margin: 16px auto; padding: 14mm 16mm;
  border: 3px double #1f4e3d; }
.mono { font-family: "Cascadia Mono", Consolas, "Courier New", monospace;
  font-size: 8.5pt; word-break: break-all; }
header { text-align: center; border-bottom: 1px solid #c9c4b6; padding-bottom: 6mm; }
.issuer { margin: 0; letter-spacing: .08em; text-transform: uppercase; font-size: 8.5pt;
  color: #1f4e3d; }
.seal { display: inline-block; margin: 3mm 0 0; padding: 1mm 4mm; border: 1.5px solid #1f4e3d;
  border-radius: 2mm; letter-spacing: .06em; text-transform: uppercase; font-size: 9pt;
  font-weight: bold; color: #1f4e3d; }
.seal-by { margin: 1mm 0 0; font-size: 8pt; color: #5c5a53; }
h1 { margin: 3mm 0 2mm; font-size: 26pt; font-weight: normal; letter-spacing: .02em; }
.identifier { margin: 0; color: #5c5a53; }
.statement { text-align: center; margin: 5mm auto; max-width: 200mm; }
.subject { text-align: center; }
.subject h2 { margin: 0 0 2mm; font-size: 17pt; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 1mm 4mm; margin: 0; }
.facts { display: flex; flex-wrap: wrap; justify-content: center; gap: 1mm 7mm;
  margin: 0; color: #5c5a53; }
.facts b { color: #1d1d1b; }
.partial { border-left: 4px solid #a3471b; background: #fbf1ea; padding: 2mm 4mm;
  margin: 4mm 0; }
.blocks { width: 100%; border-collapse: collapse; margin: 5mm 0; }
.blocks th, .blocks td { border-top: 1px solid #e2ded3; padding: 2mm 3mm;
  text-align: left; vertical-align: top; }
.blocks th { width: 58mm; font-weight: normal; white-space: nowrap; }
.blocks td:nth-child(2) { width: 30mm; }
.letter { display: inline-block; width: 6mm; font-weight: bold; color: #1f4e3d; }
.state { font-size: 8.5pt; text-transform: uppercase; letter-spacing: .05em; }
.state.ok { color: #1f4e3d; } .state.missing { color: #a3471b; }
.validity { border-top: 1px solid #c9c4b6; padding-top: 3mm; }
footer { display: flex; gap: 6mm; align-items: flex-start; margin-top: 4mm; }
.qr { margin: 0; text-align: center; font-size: 8pt; color: #5c5a53; }
.qr svg { display: block; width: 32mm; height: 32mm; }
.trace { flex: 1; font-size: 9pt; } .trace p { margin: 0 0 1.5mm; }
.trace dt { color: #5c5a53; }
.command { background: #f4f2ec; padding: 1mm 2mm; display: inline-block; }
.note { color: #5c5a53; font-size: 8.5pt; }
.src { color: #5c5a53; font-size: 8.5pt; }
.conflict { color: #a3471b; }
.fp { display: block; font-size: 8.5pt; }
.fp.missing { color: #5c5a53; }
.limitations h2 { margin-top: 0; font-size: 14pt; font-weight: normal; }
.limitations li { margin-bottom: 1.5mm; }
.limitations h2.declared { margin-top: 8mm; border-top: 1px solid #c9c4b6; padding-top: 4mm; }
.coverage { width: 100%; border-collapse: collapse; margin: 4mm 0 1mm; font-size: 9pt; }
.coverage th, .coverage td { border-bottom: 1px solid #e3dfd4; padding: 1mm 1.5mm; }
.coverage thead th { font-weight: normal; color: #5c5a53; font-size: 8pt; }
.coverage tbody th { text-align: left; font-weight: normal; }
.mark { text-align: center; } .mark.measured { color: #1f4e3d; }
.mark.not-measured { color: #a3471b; } .mark.not-applicable { color: #9a978e; }
.legend { color: #5c5a53; font-size: 8pt; margin: 0 0 3mm; }
.certifiable { border-left: 4px solid #1f4e3d; background: #eef5f1; padding: 2mm 4mm; }
.results { width: 100%; border-collapse: collapse; font-size: 8.5pt; }
.results td { border-bottom: 1px solid #e3dfd4; padding: 1mm 1.5mm; vertical-align: top; }
@media print {
  body { background: #fff; }
  .sheet { margin: 0; max-width: none; box-shadow: none; }
  .limitations { break-before: page; border: none; padding: 0; }
}
@media (max-width: 720px) {
  .sheet { margin: 0; padding: 16px; border-width: 0; }
  .blocks th { white-space: normal; width: auto; }
  footer { flex-direction: column; }
}
"""
