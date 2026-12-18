#!/usr/bin/env python3
"""Render structured CV JSON into frontier-grade LaTeX PDFs (3 diverse styles) + ATS/layout checks.

Primary engine: LaTeX (XeLaTeX -> LuaLaTeX -> Tectonic) with 3 distinct templates:
  - editorial : Page-breakable left-label editorial grid (classic book serif + uppercase sans labels)
  - executive : Authoritative single-column classic (consulting / Butterick / Harvard style)
  - modern    : Contemporary Swiss sans-serif minimalist (6-second tech/startup scan)

Use `--style all` to compile all 3 variations side by side so the user can compare previews.
Graceful fallback: if no LaTeX engine is installed, falls back to standalone HTML + headless
Chrome/Edge/Chromium/WeasyPrint (or print-ready HTML) and prints an OS-specific LaTeX install command.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
LATEX_TEMPLATE_DIR = SKILL_ROOT / "templates/latex"
HTML_FALLBACK_TEMPLATE = SKILL_ROOT / "templates/cv-editorial.html"

sys.path.insert(0, str(SCRIPT_DIR))
from doctor import detect_platform_info, find_chromium_browsers, find_latex_engines  # noqa: E402

LATEX_STYLES: tuple[str, ...] = ("editorial", "executive", "modern")

DEFAULT_ACCENTS: dict[str, str] = {
    "editorial": "#1F3A4D",
    "executive": "#1B365D",
    "modern": "#0F4C5C",
}

LATEX_DENSITY: dict[str, dict[str, str]] = {
    "compact": {
        "BODY_PT": "9.1pt",
        "LEADING_PT": "12.0pt",
        "MARGIN_TOP": "1.1cm",
        "MARGIN_BOTTOM": "1.15cm",
        "MARGIN_LEFT": "1.45cm",
        "MARGIN_RIGHT": "1.45cm",
        "LINE_STRETCH": "1.02",
        "SECTION_GAP": "7.5pt",
        "ENTRY_GAP": "5pt",
        "ITEM_SEP": "0.8pt",
        "HEADER_AFTER_GAP": "8pt",
    },
    "balanced": {
        "BODY_PT": "9.5pt",
        "LEADING_PT": "12.8pt",
        "MARGIN_TOP": "1.25cm",
        "MARGIN_BOTTOM": "1.3cm",
        "MARGIN_LEFT": "1.65cm",
        "MARGIN_RIGHT": "1.65cm",
        "LINE_STRETCH": "1.04",
        "SECTION_GAP": "10pt",
        "ENTRY_GAP": "6.5pt",
        "ITEM_SEP": "1.2pt",
        "HEADER_AFTER_GAP": "10pt",
    },
    "airy": {
        "BODY_PT": "10.1pt",
        "LEADING_PT": "13.9pt",
        "MARGIN_TOP": "1.55cm",
        "MARGIN_BOTTOM": "1.65cm",
        "MARGIN_LEFT": "1.85cm",
        "MARGIN_RIGHT": "1.85cm",
        "LINE_STRETCH": "1.06",
        "SECTION_GAP": "13.5pt",
        "ENTRY_GAP": "8.5pt",
        "ITEM_SEP": "1.8pt",
        "HEADER_AFTER_GAP": "13pt",
    },
}

HTML_DENSITY: dict[str, dict[str, str]] = {
    "compact": {
        "MARGIN_TOP": "11mm",
        "MARGIN_RIGHT": "15mm",
        "MARGIN_BOTTOM": "12mm",
        "MARGIN_LEFT": "15mm",
        "BASE_FONT_SIZE": "9.2pt",
        "BASE_LINE_HEIGHT": "1.34",
        "SECTION_GAP": "9.5pt",
        "LABEL_COL_WIDTH": "27mm",
        "COL_GAP": "6mm",
    },
    "balanced": {
        "MARGIN_TOP": "13mm",
        "MARGIN_RIGHT": "17mm",
        "MARGIN_BOTTOM": "14mm",
        "MARGIN_LEFT": "17mm",
        "BASE_FONT_SIZE": "9.7pt",
        "BASE_LINE_HEIGHT": "1.40",
        "SECTION_GAP": "12pt",
        "LABEL_COL_WIDTH": "28mm",
        "COL_GAP": "7mm",
    },
    "airy": {
        "MARGIN_TOP": "16mm",
        "MARGIN_RIGHT": "19mm",
        "MARGIN_BOTTOM": "17mm",
        "MARGIN_LEFT": "19mm",
        "BASE_FONT_SIZE": "10.1pt",
        "BASE_LINE_HEIGHT": "1.46",
        "SECTION_GAP": "15pt",
        "LABEL_COL_WIDTH": "29mm",
        "COL_GAP": "8mm",
    },
}

SAFE_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?[a-zA-Z0-9-]+(?:\.[a-zA-Z]{2,})(?:/[^\s]*)?$")

TEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
TEX_ESCAPE_RE = re.compile("|".join(re.escape(k) for k in TEX_ESCAPE_MAP))


def tex_escape(value: Any) -> str:
    return TEX_ESCAPE_RE.sub(lambda m: TEX_ESCAPE_MAP[m.group(0)], str(value))


def tex_href_url_escape(url: str) -> str:
    """Escape characters that break LaTeX \\href first argument (#, %, braces, backslash)."""
    return (
        url.replace("\\", "%5C")
        .replace("{", "%7B")
        .replace("}", "%7D")
        .replace("#", r"\#")
        .replace("%", r"\%")
    )


def format_tex_contact_item(raw: str) -> str:
    """Turn emails and web/LinkedIn/GitHub URLs into clean clickable \\href links."""
    s = raw.strip()
    if EMAIL_RE.match(s):
        return f"\\href{{mailto:{tex_href_url_escape(s)}}}{{{tex_escape(s)}}}"
    if DOMAIN_RE.match(s) and "@" not in s:
        href = s if s.startswith(("http://", "https://")) else f"https://{s}"
        display = re.sub(r"^https?://(?:www\.)?", "", s).rstrip("/")
        return f"\\href{{{tex_href_url_escape(href)}}}{{{tex_escape(display)}}}"
    return tex_escape(s)


def html_esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def parse_cv_data(raw: Any) -> dict[str, Any]:
    """Validate CV JSON strictly at the boundary."""
    if not isinstance(raw, dict):
        raise ValueError("CV JSON root must be an object.")
    header = raw.get("header")
    if not isinstance(header, dict) or not str(header.get("name", "")).strip():
        raise ValueError("CV JSON must include header.name (non-empty string).")
    sections = raw.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValueError("CV JSON must include a non-empty sections array.")
    for idx, sec in enumerate(sections):
        if not isinstance(sec, dict) or not str(sec.get("title", "")).strip():
            raise ValueError(f"Section {idx} must be an object with a non-empty title.")
        sec_type = sec.get("type")
        if sec_type not in ("paragraphs", "entries", "bullets", "kv"):
            raise ValueError(
                f"Section {idx} ({sec.get('title')!r}) has unsupported type {sec_type!r}; "
                "expected one of: paragraphs, entries, bullets, kv."
            )
    return raw


def resolve_portrait(
    data: dict[str, Any],
    portrait_style_override: str | None,
    portrait_path_override: Path | None,
    input_dir: Path,
) -> tuple[str, Path | None]:
    cfg = data.get("portrait") if isinstance(data.get("portrait"), dict) else {}
    raw_path = str(portrait_path_override) if portrait_path_override else str(cfg.get("path", "")).strip()
    style = (portrait_style_override or str(cfg.get("style", "none"))).lower()
    if portrait_path_override and style == "none":
        style = "circle"
    if style == "none" or not raw_path:
        return "none", None
    if style not in ("circle", "rect"):
        raise ValueError(f"Unsupported portrait style {style!r}; expected none, circle, or rect.")
    p = Path(raw_path)
    if not p.is_absolute():
        p = (input_dir / p).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Portrait image not found: {p}")
    return style, p


def tikz_portrait_snippet(portrait_style: str, filename: str, size_cm: float = 2.35) -> str:
    """Build a crisp TikZ-clipped circular or rounded-rectangle portrait block."""
    half = size_cm / 2.0
    if portrait_style == "rect":
        w = round(half * 0.92, 3)
        h = round(half * 1.12, 3)
        img_h = round(size_cm * 1.16, 3)
        return (
            "\\begin{tikzpicture}\n"
            f"  \\begin{{scope}}\n"
            f"    \\clip[rounded corners=0.22cm] (-{w},-{h}) rectangle ({w},{h});\n"
            f"    \\node at (0,0) {{\\includegraphics[height={img_h}cm]{{{filename}}}}};\n"
            f"  \\end{{scope}}\n"
            f"  \\draw[line width=0.6pt, color=accent!80, rounded corners=0.22cm] (-{w},-{h}) rectangle ({w},{h});\n"
            "\\end{tikzpicture}"
        )
    r = round(half, 3)
    img_w = round(size_cm * 1.04, 3)
    return (
        "\\begin{tikzpicture}\n"
        f"  \\begin{{scope}}\n"
        f"    \\clip (0,0) circle ({r}cm);\n"
        f"    \\node at (0,0) {{\\includegraphics[width={img_w}cm]{{{filename}}}}};\n"
        f"  \\end{{scope}}\n"
        f"  \\draw[line width=0.6pt, color=accent!80] (0,0) circle ({r}cm);\n"
        "\\end{tikzpicture}"
    )


def build_latex_header(
    style: str,
    data: dict[str, Any],
    portrait_style: str,
    portrait_filename: str | None,
) -> str:
    header = data["header"]
    name = tex_escape(header["name"].strip())
    headline = tex_escape(str(header.get("headline", "")).strip())
    contacts = [format_tex_contact_item(str(c)) for c in header.get("contact", []) if str(c).strip()]

    has_portrait = portrait_style in ("circle", "rect") and portrait_filename is not None

    if style == "editorial":
        contact_lines = " \\\\\n      ".join(contacts)
        if has_portrait:
            avatar = tikz_portrait_snippet(portrait_style, portrait_filename, size_cm=2.45)
            return (
                "\\noindent\n"
                "\\begin{minipage}[c]{\\labelcol}\n"
                f"  {avatar}\n"
                "\\end{minipage}%\n"
                "\\hspace{\\colgap}%\n"
                "\\begin{minipage}[c]{0.47\\textwidth}\n"
                "  \\raggedright\n"
                f"  {{\\fontsize{{21pt}}{{23pt}}\\selectfont\\color{{ink}}{name}}}\\\\[4pt]\n"
                + (f"  {{\\fontsize{{10.6pt}}{{12.5pt}}\\selectfont\\color{{accent}}{headline}}}\n" if headline else "")
                + "\\end{minipage}%\n"
                "\\hfill\n"
                "\\begin{minipage}[c]{0.31\\textwidth}\n"
                "  \\begin{flushright}\n"
                "    \\fontsize{8.7pt}{11.5pt}\\selectfont\\color{muted}\n"
                f"    {contact_lines}\n"
                "  \\end{flushright}\n"
                "\\end{minipage}"
            )
        return (
            "\\noindent\n"
            "\\begin{minipage}[c]{0.64\\textwidth}\n"
            "  \\raggedright\n"
            f"  {{\\fontsize{{22pt}}{{24pt}}\\selectfont\\color{{ink}}{name}}}\\\\[4pt]\n"
            + (f"  {{\\fontsize{{10.8pt}}{{12.5pt}}\\selectfont\\color{{accent}}{headline}}}\n" if headline else "")
            + "\\end{minipage}%\n"
            "\\hfill\n"
            "\\begin{minipage}[c]{0.34\\textwidth}\n"
            "  \\begin{flushright}\n"
            "    \\fontsize{8.7pt}{11.5pt}\\selectfont\\color{muted}\n"
            f"    {contact_lines}\n"
            "  \\end{flushright}\n"
            "\\end{minipage}"
        )

    if style == "executive":
        contact_inline = r" \textcolor{muted}{\textperiodcentered} ".join(contacts)
        if has_portrait:
            avatar = tikz_portrait_snippet(portrait_style, portrait_filename, size_cm=2.25)
            return (
                "\\noindent\n"
                "\\begin{minipage}[c]{0.78\\textwidth}\n"
                "  \\raggedright\n"
                f"  {{\\bfseries\\fontsize{{21.5pt}}{{24pt}}\\selectfont\\color{{ink}}{name}}}\\\\[4pt]\n"
                + (f"  {{\\fontsize{{11pt}}{{13pt}}\\selectfont\\color{{accent}}{headline}}}\\\\[6pt]\n" if headline else "")
                + f"  {{\\fontsize{{8.8pt}}{{11.5pt}}\\selectfont\\color{{muted}}{contact_inline}}}\n"
                "\\end{minipage}%\n"
                "\\hfill\n"
                "\\begin{minipage}[c]{0.19\\textwidth}\n"
                "  \\raggedleft\n"
                f"  {avatar}\n"
                "\\end{minipage}"
            )
        return (
            "\\noindent\n"
            f"{{\\bfseries\\fontsize{{22pt}}{{24.5pt}}\\selectfont\\color{{ink}}{name}}}\\\\[4pt]\n"
            + (f"{{\\fontsize{{11pt}}{{13pt}}\\selectfont\\color{{accent}}{headline}}}\\\\[5pt]\n" if headline else "")
            + f"{{\\fontsize{{8.9pt}}{{11.5pt}}\\selectfont\\color{{muted}}{contact_inline}}}"
        )

    # style == "modern"
    mid = (len(contacts) + 1) // 2
    row1 = r" \hspace{5pt}\textcolor{accent}{|}\hspace{5pt} ".join(contacts[:mid])
    row2 = r" \hspace{5pt}\textcolor{accent}{|}\hspace{5pt} ".join(contacts[mid:])
    contact_block = row1 + (f"\\\\[2pt]\n  {row2}" if row2 else "")

    if has_portrait:
        avatar = tikz_portrait_snippet(portrait_style, portrait_filename, size_cm=2.3)
        return (
            "\\noindent\n"
            "\\begin{minipage}[c]{2.65cm}\n"
            f"  {avatar}\n"
            "\\end{minipage}%\n"
            "\\hspace{0.35cm}%\n"
            "\\begin{minipage}[c]{\\dimexpr\\textwidth-3.0cm\\relax}\n"
            "  \\raggedright\n"
            f"  {{\\bfseries\\fontsize{{21pt}}{{23.5pt}}\\selectfont\\color{{ink}}{name}}}\\\\[3pt]\n"
            + (f"  {{\\fontsize{{10.6pt}}{{12.5pt}}\\selectfont\\color{{accent}}{headline}}}\\\\[5pt]\n" if headline else "")
            + f"  {{\\fontsize{{8.6pt}}{{11pt}}\\selectfont\\color{{muted}}{contact_block}}}\n"
            "\\end{minipage}"
        )
    return (
        "\\noindent\n"
        f"{{\\bfseries\\fontsize{{22pt}}{{24pt}}\\selectfont\\color{{ink}}{name}}}\\\\[3pt]\n"
        + (f"{{\\fontsize{{10.8pt}}{{12.5pt}}\\selectfont\\color{{accent}}{headline}}}\\\\[5pt]\n" if headline else "")
        + f"{{\\fontsize{{8.7pt}}{{11pt}}\\selectfont\\color{{muted}}{contact_block}}}"
    )


def build_latex_sections(data: dict[str, Any]) -> str:
    blocks: list[str] = []
    for sec in data["sections"]:
        title = tex_escape(sec["title"].strip())
        sec_type = sec["type"]
        body_parts: list[str] = []

        if sec_type == "paragraphs":
            paras = [tex_escape(p) for p in sec.get("paragraphs", []) if str(p).strip()]
            body_parts.append("\n\n\\vspace{4pt}\n\n".join(paras))
        elif sec_type == "bullets":
            items = [f"  \\item {tex_escape(b)}" for b in sec.get("bullets", []) if str(b).strip()]
            if items:
                body_parts.append("\\begin{itemize}\n" + "\n".join(items) + "\n\\end{itemize}")
        elif sec_type == "kv":
            for row in sec.get("items", []):
                if not isinstance(row, dict):
                    continue
                lbl = tex_escape(str(row.get("label", "")).strip())
                val = tex_escape(str(row.get("value", "")).strip())
                if lbl and val:
                    body_parts.append(f"\\cvKvRow{{{lbl}}}{{{val}}}")
                elif val:
                    body_parts.append(f"{val}\\par\\vspace{{2pt}}")
        elif sec_type == "entries":
            for entry in sec.get("entries", []):
                if not isinstance(entry, dict):
                    continue
                role = tex_escape(str(entry.get("title", "")).strip())
                org = tex_escape(str(entry.get("organization", "")).strip())
                dates = tex_escape(str(entry.get("dates", "")).strip())
                sub = tex_escape(str(entry.get("subtitle", "")).strip())
                summary = str(entry.get("summary", "")).strip()
                bullets = entry.get("bullets", [])

                inner: list[str] = []
                if summary:
                    inner.append(f"\\vspace{{2pt}}{tex_escape(summary)}\\par")
                if isinstance(bullets, list):
                    b_items = [f"  \\item {tex_escape(b)}" for b in bullets if str(b).strip()]
                    if b_items:
                        inner.append("\\begin{itemize}\n" + "\n".join(b_items) + "\n\\end{itemize}")
                body_parts.append(
                    f"\\cvEntry{{{role}}}{{{org}}}{{{dates}}}{{{sub}}}{{\n"
                    + ("\n".join(inner) if inner else "")
                    + "\n}"
                )

        body = "\n".join(body_parts).strip()
        blocks.append(f"\\sectionBlock{{{title}}}{{\n{body}\n}}")
    return "\n\n".join(blocks)


def render_latex_source(
    style: str,
    data: dict[str, Any],
    paper_key: str,
    density_key: str,
    portrait_style: str,
    portrait_filename: str | None,
) -> str:
    template_path = LATEX_TEMPLATE_DIR / f"{style}.tex"
    if not template_path.is_file():
        raise FileNotFoundError(f"LaTeX template not found: {template_path}")
    template = template_path.read_text(encoding="utf-8")

    paper_class = "a4paper" if paper_key == "a4" else "letterpaper"
    density = LATEX_DENSITY[density_key]

    accent_raw = str(data.get("accent_color", DEFAULT_ACCENTS[style])).strip()
    m = SAFE_COLOR_RE.match(accent_raw)
    if not m:
        raise ValueError(f"accent_color must be a 6-digit hex color like #1F3A4D (got {accent_raw!r}).")
    accent_hex = m.group(1).upper()

    name = str(data["header"]["name"]).strip()
    headline = str(data["header"].get("headline", "")).strip()
    pdf_title = tex_escape(f"{name} - {headline}" if headline else f"{name} - CV")
    pdf_author = tex_escape(name)

    header_block = build_latex_header(style, data, portrait_style, portrait_filename)
    sections_block = build_latex_sections(data)

    replacements = {
        "{{PAPER_CLASS}}": paper_class,
        "{{ACCENT_HEX}}": accent_hex,
        "{{PDF_TITLE}}": pdf_title,
        "{{PDF_AUTHOR}}": pdf_author,
        "{{HEADER_BLOCK}}": header_block,
        "{{SECTIONS_BLOCK}}": sections_block,
        **{f"{{{{{k}}}}}": v for k, v in density.items()},
    }
    output = template
    for token, value in replacements.items():
        output = output.replace(token, value)

    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", output)
    if leftover:
        raise RuntimeError(f"Unreplaced LaTeX template tokens remained: {leftover}")
    return output


def compile_latex_to_pdf(
    engine: dict[str, str],
    tex_source: str,
    out_pdf: Path,
    portrait_path: Path | None,
    portrait_filename: str | None,
) -> Path:
    """Compile .tex in an isolated temp directory, keeping clean .tex + .pdf outputs."""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_tex = out_pdf.with_suffix(".tex")
    out_tex.write_text(tex_source, encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="apply-jobs-tex-") as tmp_str:
        tmp_dir = Path(tmp_str)
        job_tex = tmp_dir / "cv.tex"
        job_tex.write_text(tex_source, encoding="utf-8")
        if portrait_path and portrait_filename:
            shutil.copy2(portrait_path, tmp_dir / portrait_filename)

        eng_name = engine["name"]
        eng_path = engine["path"]
        if eng_name == "tectonic":
            cmd = [eng_path, "--outdir", str(tmp_dir), str(job_tex)]
            runs = 1
        else:
            cmd = [eng_path, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={tmp_dir}", str(job_tex)]
            runs = 2

        for _ in range(runs):
            proc = subprocess.run(
                cmd,
                cwd=tmp_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if proc.returncode != 0:
                tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-35:])
                raise RuntimeError(f"{eng_name} failed (exit {proc.returncode}):\n{tail}")

        built_pdf = tmp_dir / "cv.pdf"
        if not built_pdf.is_file() or built_pdf.stat().st_size == 0:
            raise RuntimeError(f"{eng_name} exited 0 but did not produce cv.pdf")
        shutil.copy2(built_pdf, out_pdf)

    return out_tex


# ---------- Graceful HTML Fallback (used only when LaTeX is absent or --engine html) ----------

def build_html_fallback(
    data: dict[str, Any],
    paper_key: str,
    density_key: str,
    portrait_style: str,
    portrait_path: Path | None,
) -> str:
    template = HTML_FALLBACK_TEMPLATE.read_text(encoding="utf-8")
    page_size_css, screen_width = ("A4", "210mm") if paper_key == "a4" else ("letter", "216mm")
    density = HTML_DENSITY[density_key]
    accent = str(data.get("accent_color", "#1F3A4D")).strip()
    if not SAFE_COLOR_RE.match(accent):
        raise ValueError(f"accent_color must be #RRGGBB (got {accent!r}).")

    header = data["header"]
    portrait_html = ""
    header_cls = "cv-header no-portrait"
    if portrait_style in ("circle", "rect") and portrait_path is not None:
        mime, _ = mimetypes.guess_type(str(portrait_path))
        b64 = base64.b64encode(portrait_path.read_bytes()).decode("ascii")
        portrait_html = (
            f'<div class="portrait-wrap">'
            f'<img class="portrait {html_esc(portrait_style)}" src="data:{html_esc(mime or "image/png")};base64,{b64}" alt="{html_esc(header["name"])}">'
            f"</div>"
        )
        header_cls = "cv-header"

    headline = str(header.get("headline", "")).strip()
    contacts = [f'<span class="contact-item">{html_esc(c)}</span>' for c in header.get("contact", []) if str(c).strip()]
    header_html = (
        f'<header class="{header_cls}">{portrait_html}'
        f'<div class="identity"><h1 class="name">{html_esc(header["name"])}</h1>'
        + (f'<p class="headline">{html_esc(headline)}</p>' if headline else "")
        + f'</div><div class="contact">{"".join(contacts)}</div></header>'
    )

    sec_html_parts: list[str] = []
    for sec in data["sections"]:
        parts: list[str] = []
        st = sec["type"]
        if st == "paragraphs":
            parts = [f"<p>{html_esc(p)}</p>" for p in sec.get("paragraphs", []) if str(p).strip()]
        elif st == "bullets":
            items = [f"<li>{html_esc(b)}</li>" for b in sec.get("bullets", []) if str(b).strip()]
            parts = [f'<ul class="bullets">{"".join(items)}</ul>'] if items else []
        elif st == "kv":
            items = [
                f'<li><span class="kv-label">{html_esc(r.get("label", ""))}:</span> {html_esc(r.get("value", ""))}</li>'
                for r in sec.get("items", [])
                if isinstance(r, dict) and str(r.get("value", "")).strip()
            ]
            parts = [f'<ul class="kv-list">{"".join(items)}</ul>'] if items else []
        elif st == "entries":
            for e in sec.get("entries", []):
                if not isinstance(e, dict):
                    continue
                role = html_esc(e.get("title", ""))
                org = html_esc(e.get("organization", ""))
                dates = html_esc(e.get("dates", ""))
                sub = str(e.get("subtitle", "")).strip()
                bullets = [f"<li>{html_esc(b)}</li>" for b in e.get("bullets", []) if str(b).strip()]
                org_span = f'<span class="entry-org">, {org}</span>' if org else ""
                sub_div = f'<div class="entry-sub">{html_esc(sub)}</div>' if sub else ""
                b_ul = f'<ul class="bullets">{"".join(bullets)}</ul>' if bullets else ""
                parts.append(
                    f'<article class="entry"><div class="entry-header">'
                    f'<div><span class="entry-title">{role}</span>{org_span}</div>'
                    f'<span class="entry-dates">{dates}</span></div>{sub_div}{b_ul}</article>'
                )
        sec_html_parts.append(
            f'<section class="cv-section"><h2 class="section-title">{html_esc(sec["title"])}</h2>'
            f'<div class="section-body">{"".join(parts)}</div></section>'
        )

    replacements = {
        "{{LANG}}": html_esc(str(data.get("lang", "en"))),
        "{{DOCUMENT_TITLE}}": html_esc(f"{header['name']} — CV"),
        "{{PAGE_SIZE}}": page_size_css,
        "{{SCREEN_WIDTH}}": screen_width,
        "{{ACCENT_COLOR}}": accent,
        "{{HEADER_HTML}}": header_html,
        "{{SECTIONS_HTML}}": "\n    ".join(sec_html_parts),
        **{f"{{{{{k}}}}}": v for k, v in density.items()},
    }
    out = template
    for k, v in replacements.items():
        out = out.replace(k, v)
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", out)
    if leftover:
        raise RuntimeError(f"Unreplaced HTML template tokens remained: {leftover}")
    return out


def render_pdf_with_browser(browser_path: str, html_path: Path, pdf_path: Path) -> None:
    file_url = html_path.resolve().as_uri()
    for flag in ("--headless=new", "--headless"):
        proc = subprocess.run(
            [browser_path, flag, "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path.resolve()}", file_url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
        if proc.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 0:
            return
    raise RuntimeError(f"Headless browser PDF render failed: {(proc.stderr or proc.stdout).strip()}")


# ---------- ATS & Visual Inspection ----------

def inspect_pdf(pdf_path: Path, data: dict[str, Any], preview_dir: Path | None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "pdf_path": str(pdf_path),
        "pdf_bytes": pdf_path.stat().st_size,
        "pages": None,
        "ats_text_check": "skipped (pdftotext not installed)",
        "warnings": [],
        "preview_pngs": [],
    }

    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        proc = subprocess.run(
            [pdfinfo, str(pdf_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
        )
        if proc.returncode == 0:
            m = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.MULTILINE)
            if m:
                result["pages"] = int(m.group(1))

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        proc = subprocess.run(
            [pdftotext, str(pdf_path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
        )
        if proc.returncode != 0:
            result["ats_text_check"] = f"failed: {proc.stderr.strip()}"
            result["warnings"].append("pdftotext failed on generated PDF.")
        else:
            extracted = proc.stdout
            normalized_extracted = re.sub(r"\s+", " ", extracted).lower()
            pages_text = [p.strip() for p in extracted.split("\f") if p.strip()]
            if result["pages"] is None:
                result["pages"] = len(pages_text)

            missing: list[str] = []
            name = str(data["header"]["name"]).strip()
            if name and name not in extracted:
                missing.append(f"header name {name!r}")
            for sec in data["sections"]:
                st = str(sec["title"]).strip()
                norm_st = re.sub(r"\s+", " ", st).lower()
                if norm_st and norm_st not in normalized_extracted:
                    missing.append(f"section heading {st!r}")

            if not extracted.strip():
                result["ats_text_check"] = "failed (empty text layer)"
                result["warnings"].append("Generated PDF has no extractable text layer.")
            elif missing:
                result["ats_text_check"] = f"warning (missing: {', '.join(missing)})"
                result["warnings"].append(f"ATS text extraction missed: {', '.join(missing)}")
            else:
                result["ats_text_check"] = "passed"
                result["extracted_chars"] = len(extracted.strip())

            if len(pages_text) >= 2:
                last_lines = [ln for ln in pages_text[-1].splitlines() if ln.strip()]
                if len(last_lines) <= 6:
                    result["warnings"].append(
                        f"Page {len(pages_text)} has only {len(last_lines)} text lines (likely trailing overflow). "
                        "Try --density compact or tighten a bullet."
                    )

    if preview_dir is not None:
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            preview_dir.mkdir(parents=True, exist_ok=True)
            prefix = preview_dir / f"{pdf_path.stem}-page"
            for old in preview_dir.glob(f"{pdf_path.stem}-page-*.png"):
                old.unlink()
            proc = subprocess.run(
                [pdftoppm, "-png", "-r", "150", str(pdf_path), str(prefix)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0:
                result["preview_pngs"] = sorted(str(p) for p in preview_dir.glob(f"{pdf_path.stem}-page-*.png"))
            else:
                result["warnings"].append(f"pdftoppm preview failed: {proc.stderr.strip()}")
        else:
            result["warnings"].append("pdftoppm not installed; skipped PNG page previews.")

    return result


def render_one_style(
    style: str,
    data: dict[str, Any],
    out_pdf: Path,
    paper_key: str,
    density_key: str,
    portrait_style: str,
    portrait_path: Path | None,
    engine_pref: str,
    latex_bin_pref: str | None,
    preview_png: bool,
) -> dict[str, Any]:
    plat = detect_platform_info()
    latex_engines = find_latex_engines()
    unicode_engines = [e for e in latex_engines if e["name"] in ("xelatex", "lualatex", "tectonic")]
    if latex_bin_pref:
        unicode_engines = [e for e in unicode_engines if e["name"] == latex_bin_pref]
    use_latex = (engine_pref == "latex") or (engine_pref == "auto" and bool(unicode_engines))

    summary: dict[str, Any] = {
        "style": style,
        "pdf_rendered": False,
        "engine": None,
        "source_path": None,
        "inspection": None,
    }

    if use_latex:
        if not unicode_engines:
            raise RuntimeError(
                f"LaTeX engine not found ({latex_bin_pref or 'xelatex/lualatex/tectonic'}). "
                f"Install on {plat['os_family']}: {plat['install_hints']['latex']} — "
                "or re-run with `--engine auto` for HTML/browser fallback."
            )
        engine = unicode_engines[0]
        portrait_filename = f"portrait{portrait_path.suffix.lower()}" if portrait_path else None
        tex_source = render_latex_source(style, data, paper_key, density_key, portrait_style, portrait_filename)
        tex_path = compile_latex_to_pdf(engine, tex_source, out_pdf, portrait_path, portrait_filename)
        summary["pdf_rendered"] = True
        summary["engine"] = f"latex:{engine['name']}"
        summary["source_path"] = str(tex_path)
    else:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        out_html = out_pdf.with_suffix(".html")
        out_html.write_text(build_html_fallback(data, paper_key, density_key, portrait_style, portrait_path), encoding="utf-8")
        summary["source_path"] = str(out_html)
        browsers = find_chromium_browsers()
        weasyprint = shutil.which("weasyprint")
        if browsers:
            render_pdf_with_browser(browsers[0]["path"], out_html, out_pdf)
            summary["pdf_rendered"] = True
            summary["engine"] = f"html-fallback:{browsers[0]['name']}"
        elif weasyprint:
            proc = subprocess.run(
                [weasyprint, str(out_html), str(out_pdf)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"weasyprint failed: {proc.stderr.strip()}")
            summary["pdf_rendered"] = True
            summary["engine"] = "html-fallback:weasyprint"
        else:
            summary["fallback_instructions"] = (
                f"No LaTeX or headless browser engine found. Open {out_html} in any browser and Print -> Save as PDF. "
                f"To enable LaTeX PDFs ({plat['os_family']}): {plat['install_hints']['latex']}"
            )

    if summary["pdf_rendered"]:
        preview_dir = out_pdf.parent / "previews" if preview_png else None
        summary["inspection"] = inspect_pdf(out_pdf, data, preview_dir)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile structured CV JSON into frontier-grade LaTeX PDFs.")
    parser.add_argument("input_json", type=Path, help="Path to structured CV JSON file.")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output PDF path (or base path when --style all).")
    parser.add_argument(
        "--style",
        choices=["editorial", "executive", "modern", "all"],
        default="editorial",
        help="CV visual variation: editorial, executive, modern, or all (renders all 3 side by side).",
    )
    parser.add_argument("--paper", choices=["a4", "letter"], default=None, help="Override paper size.")
    parser.add_argument("--density", choices=["compact", "balanced", "airy"], default=None, help="Override layout density.")
    parser.add_argument("--portrait", choices=["none", "circle", "rect"], default=None, help="Override portrait framing.")
    parser.add_argument("--portrait-path", type=Path, default=None, help="Override portrait image file path.")
    parser.add_argument("--engine", choices=["auto", "latex", "html"], default="auto", help="Rendering backend (default: auto, prefers LaTeX).")
    parser.add_argument("--latex-engine", choices=["xelatex", "lualatex", "tectonic"], default=None, help="Pin a specific LaTeX compiler.")
    parser.add_argument("--preview-png", action="store_true", help="Render PNG page previews via pdftoppm.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable summary JSON.")
    args = parser.parse_args()

    raw = json.loads(args.input_json.read_text(encoding="utf-8"))
    data = parse_cv_data(raw)

    paper_key = (args.paper or str(data.get("paper_size", "a4"))).lower()
    if paper_key not in ("a4", "letter"):
        raise ValueError(f"Unsupported paper_size {paper_key!r}; expected 'a4' or 'letter'.")

    density_key = (args.density or str(data.get("density", "balanced"))).lower()
    if density_key not in LATEX_DENSITY:
        raise ValueError(f"Unsupported density {density_key!r}; expected compact, balanced, or airy.")

    portrait_style, portrait_path = resolve_portrait(
        data, args.portrait, args.portrait_path, args.input_json.resolve().parent
    )

    styles_to_build = list(LATEX_STYLES) if args.style == "all" else [args.style]
    results: list[dict[str, Any]] = []

    for st in styles_to_build:
        if args.style == "all":
            target_pdf = args.output.with_name(f"{args.output.stem}-{st}{args.output.suffix or '.pdf'}")
        else:
            target_pdf = args.output
        results.append(
            render_one_style(
                style=st,
                data=data,
                out_pdf=target_pdf,
                paper_key=paper_key,
                density_key=density_key,
                portrait_style=portrait_style,
                portrait_path=portrait_path,
                engine_pref=args.engine,
                latex_bin_pref=args.latex_engine,
                preview_png=args.preview_png,
            )
        )

    payload: Any = results if args.style == "all" else results[0]
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for r in results:
            print(f"[{r['style']}] source: {r['source_path']}")
            if r["pdf_rendered"]:
                insp = r["inspection"]
                print(f"  PDF:     {insp['pdf_path']} ({insp['pages']} page(s), engine: {r['engine']})")
                print(f"  ATS:     {insp['ats_text_check']}")
                for png in insp["preview_pngs"]:
                    print(f"  Preview: {png}")
                for warn in insp["warnings"]:
                    print(f"  WARNING: {warn}")
            else:
                print(f"  FALLBACK: {r.get('fallback_instructions', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
