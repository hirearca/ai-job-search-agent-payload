#!/usr/bin/env python3
"""render_resume.py: HTML resume to PDF, the kit's one render path.

Usage:
    python3 scripts/lib/render_resume.py [--pagesize=Letter|A4] <input.html> <output.pdf>

Reads a semantic HTML resume (built per templates/resume.md: h1 name,
h2 sections, h3 employers, ul bullets) and renders a designed corporate
PDF with built-in fonts only (no system dependencies), then verifies
the result: valid PDF, 1-2 pages, extractable text. Exits non-zero on
any failure so the calling skill never ships a broken file.

The design approximates Mal's production resume template (the locked
standard corporate resume): a wash-tinted masthead with an accent
bottom border, serif uppercase name in accent color, uppercase
letter-spaced target line, pipe-separated contact line with clickable
email and LinkedIn links, serif section labels in accent with hairline
rules, employer name plus uppercase meta, role title with right-aligned
dates, accent dash bullet markers, labeled skills rows with rules, and
a compact education line. Letter page, ~13mm top/bottom margins,
~15mm sides.

Semantic HTML contract (classes are optional; plain tags still work):
    h1              candidate name (masthead)
    p.target        positioning line under the name ("Enterprise FP&A ...")
    p.contact       contact line, pipe-separated; email/LinkedIn become links
    h2              section label (rendered as written, title case,
                    with a hairline rule)
    h3              employer name; "Name | Location" splits into name + meta
    p.role          "Title | dates" -> title left, dates right-aligned
    p.scope         unbulleted scope line under a role/employer (business
                    scale, team, budget): italic 9.5pt grey-dark, no bullet
    ul/li           bullets with accent dash markers
    p.sk            "Label: content" -> labeled skills row with rule
    p.edu           education line
    p.earlier       earlier-career line (soft color, rule above)

All text is normalized to Latin-1 before layout (en/em dashes become
hyphens, curly quotes become straight quotes, accented letters are
decomposed), so ordinary pasted text never crashes the render.
Characters outside Latin-1 (CJK, Arabic, Cyrillic, and similar scripts)
are replaced with "?" rather than dropped: the render never crashes,
but a buyer whose name uses those scripts should be warned before
their first PDF.

fpdf2 is pure Python. If it or pypdf is missing, the script stops and
prints the exact install command. Dependencies are installed once during
installer preflight, never at render time.

Design traits fpdf2 cannot reach (documented, not silently dropped):
  - Custom font files: production uses Hoefler Text / Avenir Next. The
    kit has zero font dependencies, so headers use Times (closest core
    serif) and body uses Helvetica. No kerning pairs: letterspacing is
    uniform character spacing via set_char_spacing.
  - The masthead has a fixed height (112pt) rather than measuring its
    content, so very long names or contact lines could crowd it.
  - The experience timeline is a single vertical rule with one accent
    dot at the first role, not per-role dots; it is skipped when a page
    break splits the employer block.
  - Fills are flat color (no gradients or textures).
  - No headless-Chrome render: the kit stays zero-dependency, so this
    is an approximation of the production template, not a pixel match.
"""
import re
import sys
import unicodedata
from html.parser import HTMLParser


# Characters that fpdf2's built-in (Latin-1) fonts cannot render, mapped to
# safe equivalents. Pasted resumes and LinkedIn exports are full of en
# dashes ("Jan 2020 - Present"), so this runs on every text block before
# layout. Meaning is preserved; only the glyph changes.
_PDF_TRANSLATE = {
    "\u2013": "-",    # en dash
    "\u2014": "-",    # em dash character
    "\u2018": "'",    # left single quote
    "\u2019": "'",    # right double quote
    "\u201c": '"',    # left double quote
    "\u201d": '"',    # right double quote
    "\u2026": "...",  # ellipsis
    "\u00a0": " ",    # non-breaking space
    "\u2009": " ",    # thin space
    "\u200b": "",     # zero-width space
    "\u2022": "-",    # bullet
    "\u25cf": "-",    # black circle
    "\u2192": "->",   # right arrow
    "\u2190": "<-",   # left arrow
    "\u00d7": "x",    # multiplication sign
    # Latin letters with no NFKD decomposition (would become "?").
    "\u0141": "L", "\u0142": "l",  # L with stroke
    "\u00d8": "O", "\u00f8": "o",  # O with stroke
    "\u00c6": "AE", "\u00e6": "ae",
    "\u0152": "OE", "\u0153": "oe",
    "\u00df": "ss",
    "\u00d0": "D", "\u00f0": "d",  # eth
    "\u00de": "TH", "\u00fe": "th",  # thorn
    "\u0131": "i",  # dotless i
}


def normalize_for_pdf(text):
    """Make text safe for fpdf2's Latin-1 built-in fonts.

    Maps common punctuation to ASCII equivalents, decomposes accented
    characters (Cafe -> Cafe), and drops anything still outside
    Latin-1 rather than crashing the render.
    """
    text = "".join(_PDF_TRANSLATE.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.encode("latin-1", errors="replace").decode("latin-1")


def ensure_fpdf():
    try:
        import fpdf  # noqa: F401
        import pypdf  # noqa: F401
        return
    except ImportError:
        pass
    # Dependencies are installed once during installer preflight, never here:
    # a resume render must never change the buyer's Python environment as a
    # side effect. Fail loudly with the exact fix instead.
    sys.exit(
        "render_resume: the fpdf2 and pypdf libraries are not installed. "
        "Install them once with: "
        "pip install --break-system-packages fpdf2 pypdf"
    )


# Tags whose content is never rendered.
_SKIP_TAGS = {"head", "style", "script", "title"}
# Void elements: no end tag, never affect skip depth.
_VOID_TAGS = {"meta", "link", "br", "hr", "img", "input"}

# Production palette (approximated in RGB).
INK = (20, 32, 28)
BODY = (58, 71, 68)
SOFT = (103, 115, 111)
ACCENT = (15, 92, 74)
RULE = (223, 228, 226)
WASH = (244, 247, 245)

SERIF = "Times"
SANS = "Helvetica"

# Margins in pt: 13mm top/bottom, 15mm sides.
M_TOP = 37.0
M_BOTTOM = 37.0
M_SIDE = 43.0
# Fixed masthead height (see docstring: content is laid out inside it).
MAST_H = 112.0

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def _link_for(segment):
    """Return a clickable link for a contact segment, or None."""
    seg = segment.strip()
    m = _EMAIL_RE.search(seg)
    if m:
        return "mailto:" + m.group(0)
    low = seg.lower()
    if low.startswith("http://") or low.startswith("https://"):
        return seg
    if "linkedin" in low:
        return "https://" + seg
    return None


class ResumeParser(HTMLParser):
    """Collects (kind, payload) blocks from semantic resume HTML.

    Payload is text for most kinds; for "contact" it is a list of
    (text, link) segments.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self._kind = None
        self._buf = []        # list of (text, link)
        self._cur_link = None
        self._saw_italic = False
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "a":
            self._cur_link = dict(attrs).get("href")
            return
        if tag == "i":
            self._saw_italic = True
            return
        if tag in ("h1", "h2", "h3", "p", "li"):
            self._flush()
            kind = tag
            if tag == "p":
                classes = dict(attrs).get("class", "")
                for name in ("contact", "target", "role", "scope", "sk", "edu",
                             "earlier", "profile"):
                    if name in classes:
                        kind = name
                        break
            self._kind = kind
            self._buf = []
            self._cur_link = None
            self._saw_italic = False

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "a":
            self._cur_link = None
            return
        if tag in ("h1", "h2", "h3", "p", "li", "div"):
            self._flush()

    def handle_data(self, data):
        if self._skip_depth or self._kind is None:
            return
        self._buf.append((data, self._cur_link))

    def _flush(self):
        if self._kind is not None:
            kind = self._kind
            # Backward compatibility: an italicized plain <p> is a role line.
            if kind == "p" and self._saw_italic:
                kind = "role"
            if kind == "contact":
                segments = []
                for text, link in self._buf:
                    for part in text.split("|"):
                        part = re.sub(r"\s+", " ", part).strip()
                        if not part:
                            continue
                        segments.append((normalize_for_pdf(part),
                                         link or _link_for(part)))
                if segments:
                    self.blocks.append((kind, segments))
            else:
                text = re.sub(r"\s+", " ",
                              "".join(t for t, _ in self._buf)).strip()
                if text:
                    self.blocks.append((kind, normalize_for_pdf(text)))
        self._kind = None
        self._buf = []
        self._cur_link = None
        self._saw_italic = False


class ResumeRenderer:
    """Lays out parsed blocks with fpdf2 in the production style."""

    def __init__(self, pagesize):
        from fpdf import FPDF
        self.pdf = FPDF(format=pagesize, unit="pt")
        pdf = self.pdf
        pdf.set_auto_page_break(True, margin=M_BOTTOM)
        pdf.set_margins(M_SIDE, M_TOP, M_SIDE)
        pdf.add_page()
        self.usable_w = pdf.w - pdf.l_margin - pdf.r_margin
        # Employer-block ladder state.
        self._emp_start_y = None
        self._emp_start_page = None
        self._first_role_y = None
        self._first_role_page = None
        self._after_h2 = False
        # Short-section widow/orphan plan (see keep_short_section_together).
        self._section_break_after = None
        self._section_page = None

    # -- helpers -----------------------------------------------------
    def _need_space(self, pts):
        pdf = self.pdf
        if pdf.get_y() > pdf.h - M_BOTTOM - pts:
            pdf.add_page()

    # A short trailing section (4 blocks or fewer, e.g. Education) must
    # never strand exactly one block on the next page, and must never be
    # shoved whole onto a fresh page while the current page still has real
    # room: production never ships a one-line page two OR a 90%-empty one.
    # Rules: fits -> render in place. Starts in the dregs (fewer than 2
    # blocks fit) -> whole section moves to a fresh page. Otherwise the
    # section breaks naturally, but if exactly one block would spill, the
    # break is pulled one block earlier so two blocks move together.
    _SHORT_SECTION_MAX_BLOCKS = 4
    _SHORT_SECTION_HEIGHTS = {"edu": 16, "sk": 28, "earlier": 24}

    def keep_short_section_together(self, upcoming):
        self._section_break_after = None
        self._section_page = self.pdf.page_no()
        run = []
        for kind, _payload in upcoming:
            if kind in ("h1", "h2"):
                break
            run.append(kind)
        if not run or len(run) > self._SHORT_SECTION_MAX_BLOCKS:
            return
        heights = [self._SHORT_SECTION_HEIGHTS.get(k, 44) for k in run]
        pdf = self.pdf
        remaining = pdf.h - M_BOTTOM - pdf.get_y()
        if 30 + sum(heights) <= remaining:
            return  # fits: render in place
        room = remaining - 30  # after the h2 heading
        fit = 0
        for h in heights:
            if room >= h:
                room -= h
                fit += 1
            else:
                break
        if fit < 2:
            pdf.add_page()  # starts in the dregs: whole section moves
            return
        if len(run) - fit == 1:
            # Never strand one block: break one block earlier.
            self._section_break_after = fit - 1

    def _maybe_section_break(self):
        n = self._section_break_after
        if n is None:
            return
        if self.pdf.page_no() != self._section_page:
            # A natural break already happened; the plan is stale.
            self._section_break_after = None
            return
        self._section_break_after = n - 1
        if self._section_break_after == 0:
            self.pdf.add_page()
            self._section_break_after = None

    def _rule(self, color=RULE, width=0.6):
        pdf = self.pdf
        y = pdf.get_y()
        pdf.set_draw_color(*color)
        pdf.set_line_width(width)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)

    def _text(self, font, style, size, color, x=None):
        pdf = self.pdf
        if x is not None:
            pdf.set_x(x)
        pdf.set_font(font, style, size)
        pdf.set_text_color(*color)

    # -- masthead ----------------------------------------------------
    def masthead(self, name, target, contact):
        pdf = self.pdf
        # Wash background + accent bottom border across the full width.
        pdf.set_fill_color(*WASH)
        pdf.rect(0, 0, pdf.w, MAST_H, style="F")
        pdf.set_draw_color(*ACCENT)
        pdf.set_line_width(2.5)
        pdf.line(0, MAST_H, pdf.w, MAST_H)

        y = 30.0
        # Name: serif, uppercase, accent, letterspaced.
        self._text(SERIF, "", 26, ACCENT, M_SIDE)
        pdf.set_xy(M_SIDE, y)
        pdf.set_char_spacing(1.1)
        pdf.cell(self.usable_w, 26, name.upper())
        pdf.set_char_spacing(0)
        y += 34.0
        # Target line: small uppercase soft.
        if target:
            self._text(SANS, "B", 8.6, SOFT, M_SIDE)
            pdf.set_xy(M_SIDE, y)
            pdf.set_char_spacing(0.35)
            pdf.cell(self.usable_w, 11, target.upper())
            pdf.set_char_spacing(0)
            y += 15.0
        # Contact line: pipe-separated, links clickable.
        if contact:
            self._text(SANS, "", 8.8, SOFT, M_SIDE)
            pdf.set_xy(M_SIDE, y)
            for i, (seg, link) in enumerate(contact):
                if i:
                    pdf.set_text_color(190, 198, 196)
                    pdf.write(11, "   |   ")
                    pdf.set_text_color(*SOFT)
                pdf.write(11, seg, link=link or "")
            y += 14.0
        pdf.set_y(MAST_H + 13.0)

    # -- sections ----------------------------------------------------
    def section(self, text):
        self._finish_employer()
        self._need_space(55)
        pdf = self.pdf
        pdf.ln(4)
        self._text(SERIF, "", 10.8, ACCENT)
        pdf.set_char_spacing(0.4)
        pdf.multi_cell(self.usable_w, 14, text, align="L")
        pdf.set_char_spacing(0)
        self._rule()
        pdf.ln(3)
        self._after_h2 = True

    def employer(self, text):
        self._finish_employer()
        self._need_space(60)
        pdf = self.pdf
        pdf.ln(4)
        name, meta = text, ""
        if " | " in text:
            name, meta = [p.strip() for p in text.split(" | ", 1)]
        self._text(SERIF, "", 13, INK)
        y0 = pdf.get_y()
        pdf.multi_cell(self.usable_w, 16, name, align="L")
        if meta:
            # Production date style: "2022 - 2026". Same family as the role
            # date normalization; core PDF fonts have no true en dash.
            meta = meta.replace(" to ", " - ")
            self._text(SANS, "B", 8.4, SOFT)
            pdf.set_char_spacing(0.5)
            mw = pdf.get_string_width(meta.upper()) + 2
            pdf.set_xy(pdf.w - pdf.r_margin - mw, y0)
            pdf.cell(mw, 16, meta.upper(), align="R")
            pdf.set_char_spacing(0)
        pdf.set_y(max(pdf.get_y(), y0 + 16))
        pdf.ln(1.5)
        self._emp_start_y = y0
        self._emp_start_page = pdf.page_no()
        self._first_role_y = None
        self._first_role_page = None
        self._after_h2 = False

    def _finish_employer(self):
        # Draw the timeline rule + accent dot for a completed employer
        # block, only when the whole block stayed on one page.
        if self._emp_start_y is None:
            return
        pdf = self.pdf
        if (self._emp_start_page == pdf.page_no()
                and self._first_role_y is not None
                and self._first_role_page == pdf.page_no()):
            x = pdf.l_margin + 6
            y1 = pdf.get_y() - 2
            if y1 > self._emp_start_y + 8:
                pdf.set_draw_color(*RULE)
                pdf.set_line_width(0.7)
                pdf.line(x, self._emp_start_y + 4, x, y1)
            pdf.set_fill_color(*ACCENT)
            pdf.ellipse(x - 2.6, self._first_role_y + 2.5, 5.2, 5.2,
                        style="F")
        self._emp_start_y = None
        self._emp_start_page = None
        self._first_role_y = None
        self._first_role_page = None

    def role(self, text):
        self._need_space(46)
        pdf = self.pdf
        title, dates = text, ""
        if " | " in text:
            title, dates = [p.strip() for p in text.rsplit(" | ", 1)]
        y0 = pdf.get_y()
        if self._first_role_y is None:
            self._first_role_y = y0
            self._first_role_page = pdf.page_no()
        # Titles indent to the ladder gutter, like bullets: the timeline
        # rule and its accent dot live at l_margin + 6.
        self._text(SANS, "B", 10.5, INK)
        pdf.set_xy(pdf.l_margin + 13, y0)
        pdf.cell(self.usable_w - 13, 14, title)
        if dates:
            # Production date style: "Mar 2025 - Jul 2026". Core PDF fonts
            # cannot render a true en dash, so the spaced hyphen stands in.
            dates = dates.replace(" to ", " - ")
            self._text(SANS, "B", 8.3, SOFT)
            dw = pdf.get_string_width(dates) + 2
            pdf.set_xy(pdf.w - pdf.r_margin - dw, y0)
            pdf.cell(dw, 14, dates, align="R")
        pdf.set_y(y0 + 14)
        pdf.ln(2)
        self._after_h2 = False

    def scope(self, text):
        # One-line scale anchor under a role or employer: business size,
        # team, budget. Unbulleted and slightly smaller than body text so it
        # reads as context, not an achievement; it sets scale once so the
        # bullets do not repeat local numbers.
        self._need_space(40)
        self._text(SANS, "I", 9.5, SOFT)
        self.pdf.multi_cell(self.usable_w, 12.2, text, align="L")
        self.pdf.ln(2)
        self._after_h2 = False

    def bullet(self, text):
        self._need_space(40)
        pdf = self.pdf
        y0 = pdf.get_y()
        x_text = pdf.l_margin + 13
        self._text(SANS, "", 9.1, BODY)
        pdf.set_xy(x_text, y0)
        pdf.multi_cell(self.usable_w - 13, 11.8, text, align="L")
        # Accent dash marker (production's 7x2px rect).
        pdf.set_fill_color(*ACCENT)
        pdf.rect(pdf.l_margin + 3, y0 + 4.4, 5, 1.7, style="F")
        pdf.ln(1.2)
        self._after_h2 = False

    def paragraph(self, text):
        self._need_space(40)
        self._text(SANS, "", 9.5, BODY)
        self.pdf.multi_cell(self.usable_w, 13.2, text, align="L")
        self.pdf.ln(2)
        self._after_h2 = False

    def profile(self, text):
        # Production profile: one flowing paragraph, not separate lines.
        # Consecutive profile blocks are merged by render() before this.
        self._need_space(50)
        self._text(SANS, "", 9.55, BODY)
        self.pdf.multi_cell(self.usable_w, 13.9, text, align="L")
        self.pdf.ln(2)
        self._after_h2 = False

    def skills_row(self, text):
        self._need_space(40)
        pdf = self.pdf
        if not self._after_h2:
            self._rule()
            pdf.ln(2.5)
        label, content = text, ""
        if ":" in text:
            label, content = [p.strip() for p in text.split(":", 1)]
        y0 = pdf.get_y()
        # Label: small uppercase letterspaced accent. The column is wide
        # enough for the longest production label ("REVENUE & COMMERCIAL")
        # at 7.9pt bold + 0.5pt char spacing (~113pt); narrower columns let
        # the label collide with the content.
        self._text(SANS, "B", 7.9, ACCENT)
        pdf.set_char_spacing(0.5)
        pdf.set_xy(pdf.l_margin, y0 + 1.5)
        pdf.cell(116, 11, label.upper())
        pdf.set_char_spacing(0)
        # Content.
        self._text(SANS, "", 8.75, BODY)
        pdf.set_xy(pdf.l_margin + 122, y0)
        pdf.multi_cell(self.usable_w - 122, 11.2, content, align="L")
        pdf.ln(1.5)
        self._after_h2 = False

    def education(self, text):
        self._need_space(40)
        self._text(SANS, "", 8.5, BODY)
        self.pdf.multi_cell(self.usable_w, 12, text, align="L")
        self.pdf.ln(1.5)
        self._after_h2 = False

    def earlier(self, text):
        self._finish_employer()
        self._need_space(40)
        pdf = self.pdf
        self._rule()
        pdf.ln(3)
        self._text(SANS, "", 8.6, SOFT)
        # Pass through as written: the production format uses middle-dot
        # separators and unspaced parenthetical years, e.g.
        # "Earlier: Firm A, Clerk (2012-2015) · Firm B, Analyst (2015-2016)".
        # No normalization; the bank line carries the exact format.
        pdf.multi_cell(self.usable_w, 12, text, align="L")
        pdf.ln(1.5)
        self._after_h2 = False


def render(blocks, pagesize, dest, _rebalanced=False):
    """Lay out parsed blocks and write the verified PDF.

    Rebalance pass: when the natural layout leaves a near-empty last page
    (under 30% filled), the break is pulled earlier so the final employer
    block moves down with the trailing sections. Production never ships a
    90%-empty page two; the last page must carry real substance.
    """
    from fpdf import FPDF  # noqa: F401 (import checked by ensure_fpdf)

    # Pull masthead blocks (name, target, contact) from the top.
    name = target = None
    contact = None
    body = []
    for kind, payload in blocks:
        if kind == "h1" and name is None:
            name = payload
        elif kind == "target" and target is None:
            target = payload
        elif kind == "contact" and contact is None:
            contact = payload
        else:
            body.append((kind, payload))
    if name is None:
        # Fall back: first h1 anywhere; else the first text block.
        for kind, payload in body:
            if kind == "h1":
                name = payload
                break

    r = ResumeRenderer(pagesize)
    if name:
        r.masthead(name, target, contact)
    # Consecutive profile lines join into one flowing paragraph,
    # production style. Each line stays individually addressable upstream;
    # only the rendering merges them.
    merged = []
    for kind, payload in body:
        if kind == "profile" and merged and merged[-1][0] == "profile":
            merged[-1] = ("profile", merged[-1][1] + " " + payload)
        else:
            merged.append((kind, payload))
    body = merged
    last_h3 = max((i for i, (k, _) in enumerate(body) if k == "h3"),
                  default=None)
    for i, (kind, payload) in enumerate(body):
        if kind == "h1":
            continue  # already in the masthead
        if kind == "target" and target is not None:
            continue
        if kind == "contact" and contact is not None:
            continue
        if kind == "h2":
            r.keep_short_section_together(body[i + 1:])
            r.section(payload)
        elif kind == "h3":
            if (_rebalanced and i == last_h3
                    and r.pdf.get_y() > M_TOP + 1):
                r.pdf.add_page()  # pull the last employer block down
            r.employer(payload)
        elif kind == "role":
            r.role(payload)
        elif kind == "scope":
            r.scope(payload)
        elif kind == "li":
            r.bullet(payload)
        elif kind == "sk":
            r.skills_row(payload)
            r._maybe_section_break()
        elif kind == "edu":
            r.education(payload)
            r._maybe_section_break()
        elif kind == "earlier":
            r.earlier(payload)
            r._maybe_section_break()
        elif kind == "profile":
            r.profile(payload)
        else:
            r.paragraph(payload)
    r._finish_employer()
    pages = r.pdf.page_no()
    last_fill = (r.pdf.get_y() - M_TOP) / (r.pdf.h - M_TOP - M_BOTTOM)
    if (pages > 1 and last_fill < 0.30 and not _rebalanced
            and last_h3 is not None):
        # Near-empty last page: re-render with the final employer block
        # pulled down so page two carries real substance.
        return render(blocks, pagesize, dest, _rebalanced=True)
    r.pdf.output(dest)
    return r.pdf


def main(argv):
    try:
        from kit_guard import require_skill
        require_skill("resume-tailor", step=8)
    except ImportError:
        pass  # script copied outside the kit (e.g., test fixture); no receipt to check
    pagesize = "Letter"
    args = [a for a in argv[1:] if not a.startswith("--")]
    for a in argv[1:]:
        if a.startswith("--pagesize="):
            pagesize = a.split("=", 1)[1].strip().capitalize()
    if pagesize not in ("Letter", "A4"):
        sys.exit("render_resume: --pagesize must be Letter or A4")
    if len(args) != 2:
        sys.exit("usage: render_resume.py [--pagesize=Letter|A4] "
                 "<input.html> <output.pdf>")
    src, dest = args[0], args[1]
    ensure_fpdf()

    with open(src, encoding="utf-8") as f:
        html = f.read()
    lowered = html.lower()
    if "<html" not in lowered and "<h1" not in lowered:
        sys.exit(f"render_resume: {src} does not look like resume HTML")

    parser = ResumeParser()
    parser.feed(html)
    blocks = parser.blocks
    if not blocks:
        sys.exit(f"render_resume: {src} has no renderable content")

    render(blocks, pagesize, dest)

    # Verify: valid PDF, 1-2 pages, extractable text.
    from pypdf import PdfReader
    try:
        reader = PdfReader(dest)
        pages = len(reader.pages)
        chars = sum(len((p.extract_text() or "")) for p in reader.pages)
    except Exception as e:
        sys.exit(f"render_resume: {dest} is not a readable PDF ({e})")
    if pages < 1 or pages > 2:
        sys.exit(f"render_resume: {dest} has {pages} pages, expected 1-2")
    if chars < 50:
        sys.exit(f"render_resume: {dest} text did not extract ({chars} chars)")
    print(f"render_resume: wrote {dest} ({pages} page(s), {chars} chars)")


if __name__ == "__main__":
    main(sys.argv)
