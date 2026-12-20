#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Builds the TuxSync user guide (a searchable, bookmarked PDF) with reportlab.

    python3 tools/build_guide.py [SHOTS_DIR] [OUT_PDF]

SHOTS_DIR holds the screenshots made by tools/make_guide_shots.py (default: tools/guide-shots).
OUT_PDF defaults to cleardrive/docs/TuxSync-User-Guide.pdf, the copy the app opens.
"""
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image as RLImage, KeepTogether, ListFlowable, ListItem, NextPageTemplate,
                                PageBreak, PageTemplate, CondPageBreak, Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cleardrive import __version__, about  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tools" / "guide-shots"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "cleardrive" / "docs" / about.GUIDE_NAME
TMP = Path(tempfile.mkdtemp(prefix="guide-"))

# ------------------------------------------------------------------ fonts and styles
FIRA = "/usr/share/fonts/truetype/google-fonts/ofl/firasans/FiraSans-%s.ttf"
for name, style in (("Fira", "Regular"), ("Fira-Bold", "Bold"), ("Fira-Italic", "Italic"), ("Fira-BoldItalic", "BoldItalic"),
                    ("Fira-Semi", "SemiBold")):
    pdfmetrics.registerFont(TTFont(name, FIRA % style))
pdfmetrics.registerFontFamily("Fira", normal="Fira", bold="Fira-Bold", italic="Fira-Italic", boldItalic="Fira-BoldItalic")
MONO_DIR = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("Mono", MONO_DIR + "DejaVuSansMono.ttf"))
pdfmetrics.registerFont(TTFont("Mono-Bold", MONO_DIR + "DejaVuSansMono-Bold.ttf"))
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold", italic="Mono", boldItalic="Mono-Bold")

INK = colors.HexColor("#1B1F27")
MUTED = colors.HexColor("#5A6270")
ACCENT = colors.HexColor("#2B5FC7")
RULE = colors.HexColor("#D5DBE5")
PANEL = colors.HexColor("#F2F5FA")
CALLOUT = {  # kind: (label, left bar, background)
    "tip": ("Tip", colors.HexColor("#4C8DF6"), colors.HexColor("#EAF2FF")),
    "safe": ("Safety", colors.HexColor("#34A853"), colors.HexColor("#E8F5EC")),
    "warn": ("Careful", colors.HexColor("#E8A200"), colors.HexColor("#FFF4DC")),
    "note": ("Note", colors.HexColor("#8A93A0"), colors.HexColor("#F1F3F6")),
}

body = ParagraphStyle("body", fontName="Fira", fontSize=10, leading=14.6, textColor=INK, spaceAfter=6, alignment=TA_LEFT)
small = ParagraphStyle("small", parent=body, fontSize=8.6, leading=12, textColor=MUTED, spaceAfter=0)
cell = ParagraphStyle("cell", parent=body, fontSize=9, leading=12.4, spaceAfter=0)
cellb = ParagraphStyle("cellb", parent=cell, fontName="Fira-Bold")
h1 = ParagraphStyle("h1", fontName="Fira-Bold", fontSize=22, leading=26, textColor=ACCENT, spaceBefore=0, spaceAfter=10, keepWithNext=1)
h2 = ParagraphStyle("h2", fontName="Fira-Bold", fontSize=13.5, leading=17, textColor=INK, spaceBefore=14, spaceAfter=5, keepWithNext=1)
h3 = ParagraphStyle("h3", fontName="Fira-Semi", fontSize=10.8, leading=14, textColor=ACCENT, spaceBefore=9, spaceAfter=3, keepWithNext=1)
code_style = ParagraphStyle("code", fontName="Mono", fontSize=8.6, leading=12, textColor=INK)
lead = ParagraphStyle("lead", parent=body, fontSize=11.5, leading=17, textColor=MUTED, spaceAfter=10)
toc1 = ParagraphStyle("toc1", fontName="Fira-Semi", fontSize=10.5, leading=17, textColor=INK, leftIndent=0)
toc2 = ParagraphStyle("toc2", fontName="Fira", fontSize=9.2, leading=13, textColor=MUTED, leftIndent=16)

PAGE_W, PAGE_H = letter
LM = RM = 0.9 * inch
FRAME_W = PAGE_W - LM - RM


def esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def c(text):
    """Inline code."""
    return f'<font face="Mono" size="8.6" color="#1F3F8F">{esc(text)}</font>'


def b(text):
    return f"<b>{text}</b>"


def ui(text):
    """A button, menu entry or label exactly as it appears in the app."""
    return f"<b>{text}</b>"


# ------------------------------------------------------------------ flowables
class Heading(Paragraph):
    """A heading that registers itself for the contents list and the PDF outline."""

    def __init__(self, text, style, level, key):
        super().__init__(text, style)
        self.level, self.key, self.plain = level, key, re.sub(r"<[^>]+>", "", text)


story = []
_keys = set()


def H1(text, key, new_page=True, force=False):
    if force:
        story.append(PageBreak())
    elif new_page:
        story.append(CondPageBreak(4.2 * inch))
    story.append(Heading(text, h1, 0, key))
    story.append(rule())


def H2(text, key):
    story.append(Heading(text, h2, 1, key))


def H3(text):
    story.append(Paragraph(text, h3))


def P(text, style=body):
    if text.rstrip().endswith(":") and style is body:
        style = ParagraphStyle("bodyKeep", parent=body, keepWithNext=1)
    story.append(Paragraph(text, style))


def rule(width=None):
    t = Table([[""]], colWidths=[width or FRAME_W], rowHeights=[2])
    t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 1.4, ACCENT)]))
    t.keepWithNext = 1
    return t


def bullets(items, style=body):
    flow = ListFlowable([ListItem(Paragraph(i, style), leftIndent=14, bulletColor=ACCENT) for i in items],
                        bulletType="bullet", start="•", leftIndent=14, bulletFontName="Fira", bulletFontSize=9)
    story.append(flow)
    story.append(Spacer(1, 4))


def steps(items, style=body):
    flow = ListFlowable([ListItem(Paragraph(i, style), leftIndent=18, bulletColor=ACCENT) for i in items],
                        bulletType="1", leftIndent=18, bulletFontName="Fira-Bold", bulletFontSize=9.5, bulletFormat="%s.")
    story.append(flow)
    story.append(Spacer(1, 4))


def callout(kind, text):
    label, bar, bg = CALLOUT[kind]
    t = Table([[Paragraph(f"<b>{label}.</b> {text}", cell)]], colWidths=[FRAME_W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3, bar),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story.append(KeepTogether([t, Spacer(1, 8)]))


def code(text):
    lines = "<br/>".join(esc(l) for l in text.strip("\n").split("\n"))
    t = Table([[Paragraph(lines.replace(" ", "&nbsp;"), code_style)]], colWidths=[FRAME_W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PANEL), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    lead_in = []
    if story and type(story[-1]) is Paragraph and story[-1].text.rstrip().endswith(":"):
        lead_in = [story.pop()]                      # keep "...like this:" on the same page as the block it introduces
    story.append(KeepTogether(lead_in + [t, Spacer(1, 8)]))


def table(rows, widths, header=True, mono_first=False):
    """rows: list of lists of strings (reportlab mini-markup allowed). widths: fractions of the frame width."""
    data = []
    for r, row in enumerate(rows):
        data.append([Paragraph(x, cellb if (header and r == 0) else cell) for x in row])
    t = Table(data, colWidths=[FRAME_W * w for w in widths], repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
             ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
             ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), PANEL), ("LINEBELOW", (0, 0), (-1, 0), 1, ACCENT)]
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 9))


def flat(path, crop=None):
    """Screenshots of translucent cards: paint them over the window colour so they look as they do on screen."""
    im = Image.open(path).convert("RGBA")
    if crop:
        im = im.crop(crop)
    bg = Image.new("RGBA", im.size, (240, 240, 240, 255))
    out = TMP / (Path(path).stem + ("-%d-%d" % (crop[1], crop[3]) if crop else "") + "-flat.png")
    Image.alpha_composite(bg, im).convert("RGB").save(out)
    return out


def picture(name, width_in, caption=None, crop=None):
    path = flat(name if isinstance(name, Path) else SHOTS / name, crop)
    w, h = Image.open(path).size
    img = RLImage(str(path), width=width_in * inch, height=width_in * inch * h / w)
    box = Table([[img]], colWidths=[width_in * inch + 2])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, RULE), ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1),
                             ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    parts = [box]
    if caption:
        parts.append(Spacer(1, 3)); parts.append(Paragraph(caption, small))
    parts.append(Spacer(1, 10))
    story.append(KeepTogether(parts))


def pictures_side_by_side(items, width_in):
    """items: [(name, crop)]. Two screenshots next to each other."""
    cells = []
    for name, crop in items:
        out = flat(SHOTS / name, crop)
        w, h = Image.open(out).size
        cells.append(RLImage(str(out), width=width_in * inch, height=width_in * inch * h / w))
    t = Table([cells], colWidths=[width_in * inch + 8] * len(cells))
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (0, 0), 0.6, RULE), ("BOX", (1, 0), (1, 0), 0.6, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1),
                           ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    story.append(t)
    story.append(Spacer(1, 6))


# ------------------------------------------------------------------ document
class Guide(BaseDocTemplate):
    def afterFlowable(self, f):
        if isinstance(f, Heading):
            self.notify("TOCEntry", (f.level, f.plain, self.page, f.key))
            self.canv.bookmarkPage(f.key)
            self.canv.addOutlineEntry(f.plain, f.key, level=f.level, closed=f.level == 0)


def draw_cover(canv, doc):
    canv.saveState()
    canv.setFillColor(colors.HexColor("#F2F5FA"))
    canv.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
    canv.setFillColor(ACCENT)
    canv.rect(0, PAGE_H - 0.55 * inch, PAGE_W, 0.55 * inch, stroke=0, fill=1)
    canv.setFont("Fira", 9)
    canv.setFillColor(colors.HexColor("#5A6270"))
    canv.drawCentredString(PAGE_W / 2, 0.55 * inch, f"{about.COPYRIGHT}.  {about.APP_NAME} is an independent project, not affiliated with Google.")
    canv.restoreState()


def draw_page(canv, doc):
    canv.saveState()
    canv.setFont("Fira", 8.6)
    canv.setFillColor(MUTED)
    canv.drawString(LM, PAGE_H - 0.55 * inch, f"{about.APP_NAME} User Guide")
    canv.drawRightString(PAGE_W - RM, PAGE_H - 0.55 * inch, f"Version {__version__}")
    canv.setStrokeColor(RULE); canv.setLineWidth(0.5)
    canv.line(LM, PAGE_H - 0.62 * inch, PAGE_W - RM, PAGE_H - 0.62 * inch)
    canv.drawCentredString(PAGE_W / 2, 0.5 * inch, f"{doc.page}")
    canv.restoreState()


doc = Guide(str(OUT), pagesize=letter, leftMargin=LM, rightMargin=RM, topMargin=0.95 * inch, bottomMargin=0.85 * inch,
            title=f"{about.APP_NAME} User Guide", author=about.DEVELOPER,
            subject=f"How to install, set up and use {about.APP_NAME} {__version__}, a sync client for Google Drive on Linux",
            keywords="TuxSync, Google Drive, Linux, sync, backup, user guide", creator=f"{about.APP_NAME} {__version__}")
cover_frame = Frame(LM, 0.9 * inch, FRAME_W, PAGE_H - 1.8 * inch, id="cover", showBoundary=0)
main_frame = Frame(LM, 0.85 * inch, FRAME_W, PAGE_H - 1.8 * inch, id="main", showBoundary=0)
doc.addPageTemplates([PageTemplate(id="Cover", frames=[cover_frame], onPage=draw_cover),
                      PageTemplate(id="Main", frames=[main_frame], onPage=draw_page)])

# ================================================================== cover
logo = ROOT / "cleardrive" / "tuxsync.png"
story.append(Spacer(1, 0.7 * inch))
story.append(RLImage(str(logo), width=1.5 * inch, height=1.5 * inch, hAlign="CENTER"))
story.append(Spacer(1, 22))
story.append(Paragraph("TuxSync", ParagraphStyle("ct", fontName="Fira-Bold", fontSize=44, leading=50, alignment=TA_CENTER, textColor=INK)))
story.append(Paragraph("User Guide", ParagraphStyle("cs", fontName="Fira", fontSize=26, leading=32, alignment=TA_CENTER, textColor=ACCENT)))
story.append(Spacer(1, 14))
story.append(Paragraph("Keep a folder on your Linux computer in step with your Google Drive.",
                       ParagraphStyle("cl", parent=lead, alignment=TA_CENTER, fontSize=13, leading=19)))
story.append(Spacer(1, 40))
meta = Table([[Paragraph("<b>Version</b>", cell), Paragraph(__version__, cell)],
              [Paragraph("<b>Developer</b>", cell), Paragraph(about.DEVELOPER, cell)],
              [Paragraph("<b>Edition</b>", cell), Paragraph(date.today().strftime("%B %Y"), cell)],
              [Paragraph("<b>Works on</b>", cell), Paragraph("Debian, Ubuntu, Kubuntu, Linux Mint, KDE neon and other Linux desktops", cell)]],
             colWidths=[1.2 * inch, 3.6 * inch], hAlign="CENTER")
meta.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.white), ("BOX", (0, 0), (-1, -1), 0.6, RULE),
                          ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                          ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
story.append(meta)
story.append(NextPageTemplate("Main"))
story.append(PageBreak())

# ================================================================== contents
story.append(Paragraph("Contents", h1))
story.append(rule())
toc = TableOfContents()
toc.levelStyles = [toc1, toc2]
toc.dotsMinLevel = 0
story.append(toc)

# ================================================================== 1 welcome
H1("1. Welcome to TuxSync", "welcome")
P("TuxSync keeps a folder on your Linux computer in step with your Google Drive. It runs quietly in the background, "
  "shows a small icon in your system tray, and has one window where you can see what it is doing and change its settings.",
  lead)
callout("tip", "Names in <b>bold</b> are buttons, menu entries and labels exactly as they appear in TuxSync. "
               "Text in <font face='Mono' size='8.6'>this style</font> is something you type in a terminal.")
H2("What TuxSync does", "does")
bullets([
    f"{b('Syncs a normal folder')} (by default <font face='Mono' size='8.6'>~/Google Drive</font>) with My Drive: new files, changes, renames, moves, "
    "folders, empty files and names in any language.",
    f"{b('Three modes:')} download (Drive to this computer), backup (this computer to Drive) and two-way. TuxSync starts in the safe download-only mode.",
    f"{b('Notices changes quickly.')} Changes you make on this computer are picked up within seconds. Changes on Drive are found at the interval you choose, from 1 to 60 minutes.",
    f"{b('Never deletes anything for good.')} Files you delete locally go to Google Drive's trash, and files deleted on Drive go to a recovery folder on your computer. Larger batches of deletions wait for your approval.",
    f"{b('Keeps both versions')} when the same file was changed in two places, so nothing is lost.",
    f"{b('Backs up extra folders')} outside your sync folder into Drive and keeps every version of each changed file.",
    f"{b('Handles more than one Google account')}: sign out, or switch to another account with its own folder.",
])
H2("What TuxSync does not do", "doesnot")
bullets([
    "It does not sync Shared drives, or items under “Shared with me” that you have not added to My Drive.",
    "It does not let you edit Google Docs, Sheets or Slides offline. They appear as small link files that point to the document on Drive.",
    "It does not show sync-status badges on files in your file manager, and it does not stream files on demand. Everything it syncs is a real file on your disk.",
])
H2("How this guide is organised", "organised")
P("Sections 2 to 4 get you installed and signed in. Section 5 tours the window, and sections 6 to 15 explain each feature in turn. "
  "Section 15 covers your file manager, sections 16 to 18 are reference material, section 19 is troubleshooting, section 20 covers privacy, and section 21 is the About page. "
  "Because this guide is a PDF, you can press <b>Ctrl+F</b> in your PDF viewer and search for any word, button name or error message.")

# ================================================================== 2 quick start
H1("2. Quick start", "quickstart")
P("If you only read one page, read this one.")
steps([
    f"{b('Install.')} In a terminal, go to the folder that holds the package and run {c('sudo apt install ./tuxsync_VERSION_all.deb')}. "
    f"{b('apt')} also installs everything TuxSync needs, including the Qt library for its window.",
    f"{b('Open TuxSync')} from your application menu, or run {c('tuxsync')}. The Welcome window appears the first time.",
    f"{b('Choose a folder')} to sync, then click {ui('Sign in with Google')}. Your web browser opens Google's own sign-in page. "
    "Sign in as you normally do, including 2-step verification, and allow access.",
    f"{b('Wait for the first download.')} The status card in the TuxSync window turns blue while it works and green with {ui('Up to date')} when it is finished. "
    "Your Drive files are now in your folder.",
    f"{b('Decide how you want to use it.')} TuxSync starts in <b>download</b> mode, which only copies Drive to your computer. "
    f"When you are happy with what it downloaded, you can change the {ui('Mode')} in the window (see section 8).",
])
callout("safe", "On the first sync TuxSync never deletes anything. If a file with the same name already exists on both sides and the contents match, "
                "the two are simply linked. If the contents differ, both versions are kept.")

# ================================================================== 3 installing
H1("3. Installing TuxSync", "installing")
H2("What you need", "needs")
table([
    ["Requirement", "Details"],
    ["Linux desktop", "Debian, Ubuntu, Kubuntu, Linux Mint or KDE neon with the <b>.deb</b> package. Other distributions can use the install script."],
    ["Python 3.10 or newer", "Already present on current Debian-based systems."],
    ["A Google account", "Any personal Google account with Google Drive."],
    ["A web browser", "Used once to sign in. TuxSync never sees your password."],
    ["A system tray", "KDE Plasma and most desktops have one. Some desktops (for example plain GNOME) need a tray extension to show the icon."],
    ["The window toolkit", "TuxSync's window uses <b>Qt</b>, through PyQt6 or PySide6. The .deb package installs PyQt6 for you with apt."],
], [0.26, 0.74])

H2("Installing the .deb package (recommended)", "deb")
P("This method suits Debian, Ubuntu, Kubuntu, Linux Mint and KDE neon. It uses your system's own Python libraries, so there is no virtual environment. "
  "It also adds TuxSync to your application menu with its icon.")
steps([
    f"Open a terminal in the folder that holds the file and run:",
])
code("sudo apt install ./tuxsync_VERSION_all.deb")
P(f"Replace VERSION with the number in the file name. {ui('apt')} installs the dependencies for you, including <font face='Mono' size='8.6'>python3-watchdog</font> "
  "(instant detection of local changes) and <font face='Mono' size='8.6'>libxcb-cursor0</font> (a library Qt needs to open windows).")
P("The package depends on <font face='Mono' size='8.6'>python3-pyqt6</font> (or <font face='Mono' size='8.6'>python3-pyside6.qtwidgets</font>), "
  "so apt installs the window's Qt library as part of the same command. There is no separate toolkit step. "
  "If you already installed PySide6 with pip, TuxSync uses that one.")
steps(["Start TuxSync from the application menu, or run <font face='Mono' size='8.6'>tuxsync</font> in a terminal."])
callout("note", "If a message says the window needs a Qt library, run <font face='Mono' size='8.6'>sudo apt install python3-pyqt6</font>. "
                "If you see <i>Could not load the Qt platform plugin “xcb”</i>, run <font face='Mono' size='8.6'>sudo apt install libxcb-cursor0</font>.")

H2("Installing for one user on any distribution", "installsh")
P(f"The source folder contains {c('install.sh')}. It creates a private Python environment under your home folder, installs TuxSync and its window toolkit there, "
  "adds the menu entry and icon, and installs an optional systemd user service. It needs <font face='Mono' size='8.6'>python3-venv</font>.")
code("bash install.sh\ntuxsync tray")
P(f"To remove it again, run {c('bash uninstall.sh')} from the same folder.")

H2("Getting new versions", "upgrading")
P("Installing the .deb package also adds TuxSync's own update source to your system. New versions of TuxSync then arrive "
  "with your system's normal updates, in <b>Discover</b> on Kubuntu and KDE neon, <b>Update Manager</b> on Linux Mint, or "
  "<b>Software Updater</b> on Ubuntu, next to everything else. Click Update there as usual. Every update is signed by the "
  "developer, and your system refuses one that is not.")
P("TuxSync also tells you itself: once a day it checks tuxsync.com for a newer version. When one is out, a message pops up "
  "from the tray and the window shows a <b>TuxSync N is available — Update…</b> button that opens your software updater. "
  "You can turn this notice off under <b>Startup and appearance</b> (section 14).")
callout("note", "Your settings, sign-in, sync history and files are unchanged by an update. Quit and start TuxSync again after "
                "updating, or log out and back in, so the new version runs.")
P("To update by hand instead, for example from a downloaded file:")
steps([
    f"In the tray menu choose {ui('Quit and stop syncing')}. (From a terminal: {c('tuxsync control stop')}.)",
    f"Install the new package with {c('sudo apt install ./tuxsync_NEWVERSION_all.deb')}.",
    "Start TuxSync again.",
])
callout("tip", f"If typing {c('tuxsync')} still starts an older copy, run {c('which -a tuxsync')}. A copy in <font face='Mono' size='8.6'>~/.local/bin</font> "
               "from an earlier install can hide the packaged one. Remove the old copy with the old folder's <font face='Mono' size='8.6'>uninstall.sh</font>.")

H2("Removing TuxSync", "removing")
P(f"Run {c('sudo apt remove tuxsync')}. This also removes TuxSync's update source. It keeps your settings, your sign-in, your recovery folder and your synced files, so installing again picks up where you left off. "
  f"To remove everything TuxSync stored, also delete the folders listed in section 16 yourself.")

# ================================================================== 4 first run
H1("4. First run and signing in", "firstrun")
P("The first time TuxSync starts it shows the Welcome window.")
picture("welcome.png", 3.9, "The Welcome window. Choose where your Drive files will live, then sign in.")
steps([
    f"{b('Choose the folder to sync.')} The box shows <font face='Mono' size='8.6'>~/Google Drive</font> by default. Click {ui('Choose…')} to pick a different folder. "
    "It can be new and empty, or an existing folder.",
    f"{b('Leave or untick Start TuxSync when I log in.')} It is on by default so TuxSync is always running. You can change it later.",
    f"{b('Click Sign in with Google.')} Your default web browser opens Google's own sign-in page.",
    "Sign in with your Google account, complete 2-step verification if you use it, and click <b>Allow</b> to let TuxSync use your Drive.",
    "The browser shows a message that the authentication has completed. You can close that tab. The Welcome window closes by itself and syncing begins.",
])
callout("safe", "TuxSync never sees your Google password. It receives a token that you can revoke at any time, and it stores that token in "
                "<font face='Mono' size='8.6'>~/.config/cleardrive/token.json</font> where only your user can read it.")
callout("note", "While TuxSync is a preview, Google may show a screen saying the app has not been verified. This is expected for apps that have not "
                "yet been through Google's review. If you trust the copy you installed, choose the option to continue.")
H2("What happens on the first sync", "firstsync")
bullets([
    "TuxSync starts in <b>download</b> mode with deletion handling switched off, so the first sync only brings your Drive files to your computer.",
    "If your folder already contains files, identical files are matched up. Files with the same name but different contents keep both versions.",
    f"TuxSync writes a small hidden file called {c('.cleardrive-root')} in your sync folder. It is how TuxSync recognises its folder, "
    "and it stops a missing or unmounted disk from being mistaken for “everything was deleted”. Do not remove it.",
])
H2("If the sign-in does not finish", "signinfail")
bullets([
    "Closing the browser tab or choosing <b>Cancel</b> on Google's page changes nothing. Click <b>Sign in with Google</b> again when you are ready.",
    f"If TuxSync says no Google client was found, your copy was built without one. See section 18 for {c('tuxsync setup --client-secret FILE')}.",
])

# ================================================================== 5 tour
H1("5. A tour of the window", "tour")
P("Open the TuxSync window by clicking the tray icon, choosing <b>Control window</b> from the tray menu, or starting TuxSync from the application menu. "
  "Everything you can change is here.")
pictures_side_by_side([("control_window.png", (0, 0, 1200, 1322)), ("control_window.png", (0, 1322, 1200, 2544))], 3.25)
P("<i>The control window, shown in two halves. The first half is on the left and the second half on the right.</i>", small)
story.append(Spacer(1, 6))
table([
    ["Part of the window", "What it is for", "Section"],
    ["Header", "The TuxSync name and version.", "–"],
    ["Status card", "Shows what TuxSync is doing right now, with <b>Sync now</b> and <b>Pause</b> buttons.", "6, 7"],
    ["Review pending deletions", "A yellow bar that appears only when deletions are waiting for your decision.", "10"],
    ["Google account", "Shows who is signed in. <b>Switch Google account…</b> and <b>Sign out</b>.", "13"],
    ["Sync", "Mode, how often to check, and the deletion options.", "8, 9, 10"],
    ["Additional backup locations", "Extra folders and files that are backed up to Drive with all versions kept.", "12"],
    ["Startup and appearance", "Start at login, and the tray icon style.", "14"],
    ["About TuxSync", "Version, developer, and the button that opens this guide.", "20"],
    ["Shortcut buttons", "<b>My Drive folder</b>, <b>Drive in browser</b>, <b>Recovery folder</b> and <b>Log</b>.", "15"],
], [0.27, 0.62, 0.11])
callout("tip", "Closing the window does not stop syncing. TuxSync keeps working in the background, and the icon stays in your tray.")

# ================================================================== 6 status card
H1("6. The status card and tray icon", "status")
P("The coloured card at the top of the window tells you at a glance whether everything is fine. The tray icon changes in the same way, "
  "and the first line of the tray menu repeats the status in words.")
table([
    ["Colour", "Meaning"],
    ["<font color='#34A853'><b>Green</b></font>", "Everything is up to date."],
    ["<font color='#4C8DF6'><b>Blue</b></font>", "TuxSync is working: checking or transferring files."],
    ["<font color='#B07A00'><b>Amber</b></font>", "Something needs your attention, or TuxSync is waiting for you (a sign-in, a review)."],
    ["<font color='#E5484D'><b>Red</b></font>", "A problem stops syncing until it is fixed."],
    ["<font color='#6B7380'><b>Grey</b></font>", "Not running right now: paused, signed out or stopped."],
], [0.22, 0.78])
H2("What each message means", "statuses")
picture("card_uptodate.png", 5.2, "Up to date. The last check time and the time of the next check are shown underneath.")
picture("card_syncing.png", 5.2, "Syncing. The bar shows progress through the files in this sync. See section 9.")
picture("card_review.png", 5.2, "Synced — needs review. The sync worked, but something is waiting for you.")
table([
    ["Message", "What it means and what to do"],
    ["<b>Up to date</b>", "Nothing to do. Your folder and Drive match."],
    ["<b>Syncing…</b>", "A sync is running. It shows the file being transferred and “N of M done”."],
    ["<b>Synced — needs review</b>", "The sync finished, but there are pending deletions, conflicts or errors. The line under the message counts each kind. "
                                          "Click <b>Review pending deletions…</b> for deletions (section 10); conflict copies and errors are described in the log."],
    ["<b>Paused</b>", "You paused syncing. Click <b>Resume</b> to carry on."],
    ["<b>Offline — will retry</b>", "TuxSync cannot reach Google. It retries by itself and needs no action. See section 9."],
    ["<b>Please sign in again</b>", "Google needs you to sign in again, for example after a password change. Click <b>Sign in with Google…</b>. Syncing resumes straight away."],
    ["<b>Drive access not given</b>", "You signed in, but the box that gives TuxSync access to your Drive was left unticked on Google's page. "
                                      "Click <b>Sign in with Google…</b> and tick it before you click Continue."],
    ["<b>Google Drive access is turned off</b>", "Google refuses Drive requests from this copy of TuxSync's Google project. Your files are safe. "
                                                 "Report it to the developer (section 21). If you use your own Google client, enable the Google Drive API in its project."],
    ["<b>Different Google account</b>", "The folder belongs to another Google account than the one now signed in. TuxSync refuses to mix them. "
                                        "Use <b>Switch Google account…</b> (section 13)."],
    ["<b>Needs attention</b>", "An error stopped the sync. The line under the message says what. Open the log (section 16) for details."],
    ["<b>Signed out</b>", "You are signed out. Your files are untouched. Click <b>Sign in with Google…</b> to resume."],
    ["<b>Stopped</b>", "The background sync has been stopped on purpose, for example with <b>Quit and stop syncing</b>."],
    ["<b>Background sync stopped — restarting…</b>", "The background process ended unexpectedly. The tray starts it again within about 30 seconds."],
], [0.3, 0.7])
pictures_side_by_side([("card_offline.png", None), ("card_signin.png", None)], 3.25)
P("<i>Left: Offline — will retry. Right: Please sign in again.</i>", small)

# ================================================================== 7 sync now/pause
H1("7. Sync now, Pause and Resume", "syncnow")
H2("Sync now", "syncnowbtn")
P(f"Click {ui('Sync now')} (in the window or the tray menu) to check Google Drive straight away instead of waiting for the next scheduled check. "
  "The button is greyed out while a sync is already running. It also runs your additional backup locations at once (section 12).")
H2("Pause and Resume", "pause")
P(f"Click {ui('Pause')} to stop syncing without quitting TuxSync. The status card turns grey and says <b>Paused</b>. "
  f"The same button then reads {ui('Resume')}. The tray menu has the matching entries {ui('Pause syncing')} and {ui('Resume syncing')}.")
callout("tip", "Pause before you do something big to your sync folder, such as reorganising thousands of files, and resume when you are done.")
P("From a terminal you can use <font face='Mono' size='8.6'>tuxsync control sync</font>, <font face='Mono' size='8.6'>tuxsync control pause</font> and "
  "<font face='Mono' size='8.6'>tuxsync control resume</font>.")

# ================================================================== 8 modes
H1("8. Sync modes", "modes")
P("The mode decides which way files travel. You choose it under <b>Sync → Mode</b>. TuxSync starts in <b>download</b> mode on purpose, "
  "so you can look at what arrives before letting it upload anything.")
table([
    ["Mode", "Direction", "What it does", "Best for"],
    ["<b>download</b><br/>(the default)", "Drive → this computer",
     "Copies new and changed Drive files to your folder. Your own changes are not uploaded. A file you delete locally is downloaded again. "
     "If a file changed on both sides, the Drive version is downloaded and yours is kept next to it as a conflicted copy.",
     "A read-only mirror of your Drive, and your first sync."],
    ["<b>backup</b>", "This computer → Drive",
     "Uploads new and changed local files. It never deletes anything from Drive and ignores changes made on Drive. A file removed from Drive is uploaded again.",
     "Protecting a folder on this computer."],
    ["<b>two-way</b>", "Both ways",
     "Uploads your changes and downloads Drive's changes, including renames and moves. Deleting a file on one side can delete it on the other, but only "
     "after the safety checks in section 10. If a file changed on both sides, both versions are kept.",
     "Working on the same files from several computers."],
], [0.16, 0.16, 0.47, 0.21])
H2("Changing the mode", "changemode")
steps([
    "In the window, under <b>Sync</b>, open the <b>Mode</b> list and choose <b>download</b>, <b>backup</b> or <b>two-way</b>.",
    f"Click {ui('Save sync mode')}.",
    "Confirm the question. TuxSync asks because <b>two-way</b> and <b>backup</b> can upload your local files.",
    "The new mode applies to the next sync. You do not need to restart anything.",
])
callout("warn", "Moving to <b>two-way</b> or <b>backup</b> lets TuxSync upload from your computer. Look at what <b>download</b> mode brought down first, "
                "and try the new mode on a test folder before pointing it at files you cannot replace.")
callout("note", "The same mode name is used on the command line: <font face='Mono' size='8.6'>tuxsync setup --mode two-way</font>.")

# ================================================================== 9 interval + progress
H1("9. How often TuxSync checks, and the progress bar", "interval")
H2("Choosing the interval", "chooseinterval")
P("Under <b>Sync</b> there is a setting called <b>Check Google Drive for changes every</b>. Move the slider or type a number in the box. "
  "You can choose any whole number of minutes from <b>1 to 60</b>.")
bullets([
    "The change is saved automatically a moment after you stop adjusting it. It takes effect at once, with no restart.",
    "The status card shows when the next check is due, for example “next check in 3 min”.",
    f"{b('Changes you make on this computer do not wait for the interval.')} TuxSync watches your folder and notices them within seconds. "
    "This needs the <font face='Mono' size='8.6'>python3-watchdog</font> package, which the .deb installs for you. Without it, local changes wait for the next check, and the window says so.",
    "A short interval finds Drive changes sooner but asks Google more often. Five to fifteen minutes is plenty for most people.",
])
H2("When something goes wrong", "retries")
P("If a check fails, for example because the network is down, TuxSync does not wait for a whole long interval. It tries again after about 2 minutes, "
  "then 4, then 8, and after that every 15 minutes, and it goes back to your normal interval as soon as a check succeeds. "
  "The status card shows <b>Offline — will retry</b> in the meantime.")
H2("The progress bar", "progress")
P("While a sync runs, the status card shows its progress.")
picture("card_syncing.png", 5.2, "A sync in progress: the file being transferred, “140 of 340 done”, and the bar.")
bullets([
    "<b>The bar and the card colour</b> move from blue towards green as the sync fills. When it finishes, the card becomes the plain green <b>Up to date</b> card.",
    "<b>“N of M done”</b> counts real work: downloads, uploads, new folders, moves and approved deletions. The file currently moving is blended into the bar, "
    "so even one very large file moves it smoothly.",
    "<b>A moving bar with no percentage</b> means TuxSync is still working out what changed, which can take a moment on a large Drive.",
    "<b>No bar at all</b> means a check found nothing to do.",
])
picture("card_checking.png", 5.2, "Checking what changed: the bar moves but shows no percentage yet.")
P(f"On the command line, {c('tuxsync status')} prints the current state and the result of the last sync.")

# ================================================================== 10 deletions
H1("10. Deleting files safely", "deletions")
P("Deleting is where a sync program can do the most harm, so TuxSync is deliberately careful. <b>Nothing is ever deleted permanently</b>, "
  "and deletions that look unusual wait for your approval.")
H2("Where deleted files go", "recovery")
table([
    ["If you…", "TuxSync…", "How to get it back"],
    ["Delete a file on this computer (two-way mode)", "Moves it to <b>Google Drive's trash</b>, after the checks below.", "Open Drive in your browser, choose Trash, and restore the file. Google keeps trashed files for 30 days."],
    ["Delete a file or folder on Drive", "Moves your local copy to the <b>recovery folder</b>, after the checks below, "
                               f"<font face='Mono' size='8.6'>~/.local/share/cleardrive/trash/</font>.",
     f"Click <b>Recovery folder</b> in the window (or <b>Open recovery trash</b> in the tray menu) and copy the file back. It stays there until you delete it."],
], [0.25, 0.37, 0.38])
P("A folder deleted on Drive goes to the recovery folder once it is empty here. If it still holds a file that never reached Drive, "
  "TuxSync keeps the folder and puts it back on Drive with that file, so nothing unsynced is lost.")
callout("note", f"Recovery files are kept until you remove them. If you want TuxSync to clear old ones automatically, set {c('trash_days')} in the settings file (section 18).")
H2("The safety checks", "guard")
P("In <b>two-way</b> mode TuxSync only passes on a deletion after two checks:")
bullets([
    f"{b('Propagate main sync deletions')} must be ticked. It is off by default. When it is off, every deletion is held for your review instead of being applied.",
    f"{b('The batch must be small.')} If more than 5 deletions are planned at once (fewer if your folder holds only a few files), "
    "TuxSync holds all of them, however the tick box is set. This protects you from an unmounted disk, a mistaken bulk delete or a sync gone wrong.",
])
P(f"Held deletions are never lost or forgotten. They appear under {ui('Review pending deletions…')}. "
  f"The option {ui('Allow large deletion batches without approval (advanced)')} removes the batch-size check. Leave it off unless you are sure.")
P(f"After you change these two options, click {ui('Save deletion settings')} and confirm.")
H2("Reviewing pending deletions", "review")
P("When deletions are waiting, three things happen: a yellow bar <b>Review pending deletions (N)…</b> appears in the window, the same entry appears in the tray menu, "
  "and TuxSync shows a notification.")
_rv = Image.open(SHOTS / "review_window.png").convert("RGB")
_cmp = Image.new("RGB", (1520, 360 + 110), (240, 240, 240))
_cmp.paste(_rv.crop((0, 0, 1520, 360)), (0, 0)); _cmp.paste(_rv.crop((0, 815, 1520, 920)), (0, 365))
_cmp.save(TMP / "review_compact.png")
picture(TMP / "review_compact.png", 5.6, "The review window. Each row says what would happen and to which file.")
steps([
    "Click <b>Review pending deletions…</b>.",
    "Read each row. The left column says what would happen, for example <i>Move to Drive's trash</i>. The right column is the file or folder.",
    "Select one or more rows (click, or use <b>Select all</b>).",
    "Click <b>Delete selected</b> to let the deletion go ahead, or <b>Keep selected</b> to leave the file alone, or bring it back if it was already gone from one side.",
])
bullets([
    f"{b('Delete')} sends the item to Drive's trash or TuxSync's recovery folder. It is never a permanent delete.",
    f"{b('Keep')} leaves the item where it is. If it was deleted on the other side, it is restored.",
    "Your decision is tied to the exact file, so it can never apply to a different file that later has the same name.",
    "You can decide some now and others later. TuxSync applies your decisions in a sync that it starts right away.",
])
P("The same can be done from a terminal:")
code("tuxsync pending                      # list what is waiting\ntuxsync approve PATH [PATH...]       # or: tuxsync approve --all\ntuxsync keep PATH [PATH...]          # or: tuxsync keep --all")
callout("safe", "In <b>download</b> mode, a file you delete on your computer is simply downloaded again. "
                "In <b>backup</b> mode, nothing is ever deleted from Drive.")

# ================================================================== 11 conflicts + docs
H1("11. Conflicts, Google Docs and ignored files", "conflicts")
H2("When the same file changed in two places", "conflict")
P("If a file was changed on your computer and on Drive between two syncs, TuxSync cannot know which version you want, so it keeps both. "
  "One version keeps the original name. The other is saved next to it with a time stamp, like this:")
code("Report.docx\nReport (conflicted copy 2026-12-11 094512).docx")
P("Open both, keep the one you want and delete the other. In <b>download</b> mode the Drive version keeps the original name and yours becomes the conflicted copy. "
  "The status card counts conflicts under <b>Synced — needs review</b>.")
H2("Google Docs, Sheets and Slides", "gdocs")
P("Google's own document types are not ordinary files, so they cannot be copied as they are. TuxSync creates a small link file for each one instead:")
table([
    ["On Drive", "On your computer"],
    ["Google Docs document", f"{c('.gdoc')} file"],
    ["Google Sheets spreadsheet", f"{c('.gsheet')} file"],
    ["Google Slides presentation", f"{c('.gslides')} file"],
    ["Shortcut", f"{c('.glink')} file"],
], [0.5, 0.5])
P("A link file holds the address of the document. To open the real document, use <b>Drive in browser</b> in the window or <b>Open Drive in browser</b> in the tray menu and open it there. "
  "TuxSync never uploads or deletes these link files.")
H2("Files TuxSync leaves alone", "ignore")
P("Temporary and system files are skipped so they do not clutter your Drive. By default these names are ignored:")
code(".cleardrive-*   .~lock.*   ~$*   *.swp   *.swx   *~   .goutputstream-*\n.directory   *.crdownload   *.part   Thumbs.db   .DS_Store   .Trash-*   .fuse_hidden*")
P(f"To ignore more, add name patterns to the {c('ignore')} list in the settings file (section 18).")

# ================================================================== 12 backup locations
H1("12. Additional backup locations", "backups")
P("Besides your sync folder, TuxSync can back up other files and folders to Drive. A backup location never deletes anything and keeps <b>every version</b> of a file that changes. "
  "It is separate from your main sync.")
H2("How it stores your files", "backupstore")
bullets([
    "Each backup location gets its own folder at the top level of My Drive, named after the folder or file you chose (you can rename it).",
    f"The first time a file is backed up it keeps its name. When the file later changes, the new version is stored beside the old one as "
    f"{c('name.version-CHECKSUM')} so that no earlier version is overwritten.",
    "Files that have not changed are not uploaded again.",
    "Files you delete on your computer stay in Drive. Nothing is removed from a backup.",
    "If the Drive folder name you chose is already used by something else in your Drive, TuxSync still backs up. It keeps using the folder under its current name "
    "and the location's line on the card says so. Use <b>Edit</b> to pick a name that is free.",
    "<b>Renames and moves are followed.</b> If you rename a file or folder inside a backup location, or move it to another folder there, "
    "TuxSync renames or moves the copy in Drive to match instead of uploading it a second time. It does this only when it is sure it is the same item: "
    "the same file number on your disk, or the same size, date and checksum. A file that was edited as well as renamed, or anything TuxSync is not sure about, "
    "is backed up as a new file and the old copy stays. A folder with no files in it is followed by its identity on your disk. "
    "A copy you have renamed yourself in Google Drive is left alone. "
    f"To turn this off for one location, add {c('\"follow_renames\": false')} to that location in the settings file.",
])
P("Renames are recognised only for items TuxSync has already backed up. A rename made before the first backup of that item, or before you installed version 3.10.7, "
  "cannot be matched, and the old copy stays in Drive.")
H2("Adding, editing and removing locations", "backupmanage")
P("The <b>Additional backup locations</b> card lists everything being backed up. A location that is paused shows <font face='Mono' size='8.6'>[paused]</font> after its name.")
table([
    ["Button", "What it does"],
    ["<b>Add File</b>", "Choose a single file to back up."],
    ["<b>Add Folder</b>", "Choose a folder to back up, with everything inside it."],
    ["<b>Edit</b>", "Select a location first. You can change the <b>Google Drive folder name</b> it uses, and a comma-separated list of name patterns to leave out, such as <font face='Mono' size='8.6'>*.tmp, node_modules</font>."],
    ["<b>Pause / Resume</b>", "Select a location first. Stops or restarts backing up that location without removing it."],
    ["<b>Remove</b>", "Select a location first. Stops backing it up. Files already in Drive are not deleted."],
], [0.25, 0.75])
H2("When backups run", "backuprun")
bullets([
    "Backups run on their own schedule, every 15 minutes by default, so a big folder is not re-checked at every sync. Click <b>Sync now</b> to run them immediately.",
    "The card shows the result of the last run for each location, for example how many files were uploaded.",
    "A location must not overlap your main sync folder or another backup location. TuxSync refuses overlapping choices.",
    "If the folder is on a drive that is unplugged or no longer the same folder, the location pauses itself and says <i>Source unavailable</i> instead of uploading the wrong thing.",
])
callout("tip", "Your main sync folder is best for files you work on from several places. Use a backup location for folders you only want protected, such as Documents or Pictures.")

# ================================================================== 13 (sign out etc.) -> account
H1("13. Your Google account", "account")
P("The <b>Google account</b> card shows who is signed in. You can sign out or switch accounts at any time, and doing so <b>never deletes anything</b>, "
  "on your computer or in Drive.")
H2("Signing out", "signout")
steps([
    f"Click {ui('Sign out')} in the window, or in the tray menu.",
    "Choose whether to also remove TuxSync's access from your Google account. This tick box is off by default. "
    "Turn it on only if you want to cut off TuxSync completely, because it also signs TuxSync out on your other computers.",
    "Confirm. Syncing stops and the status card shows <b>Signed out</b>.",
])
P("TuxSync then starts quietly, without pop-ups, until you click <b>Sign in with Google…</b>. Your files stay exactly where they are.")
H2("Signing in again", "signinagain")
P("If Google asks you to sign in again, or after signing out, click <b>Sign in with Google…</b> in the window or <b>Sign in with Google again…</b> in the tray menu. "
  "If you sign in as the same account, syncing carries on from where it left off.")
H2("Switching to a different Google account", "switch")
steps([
    f"Click {ui('Switch Google account…')}. Your browser opens Google's account chooser.",
    "Pick the other account (or add it) and finish signing in. If you cancel at any step, nothing changes.",
    "Because each account needs its own files, TuxSync asks for a <b>separate folder</b> for the new account. It refuses the current sync folder, a folder inside it and a folder that contains it.",
    "The switch completes. The new account starts in the safe <b>download</b> mode.",
])
bullets([
    "Your first account's folder, files and sync history are kept and untouched.",
    f"{b('Your Additional backup locations are paused')} for the new account, so the folders you back up are never uploaded into the wrong account. "
    "Resume them yourself when you want them.",
    "Choosing the same account again changes nothing.",
    "Switching back later restores the earlier account's folder, mode and history where you left off.",
])
callout("safe", "TuxSync remembers which Google account each folder belongs to and refuses to sync a folder with a different account. "
                "If that ever happens, the status card says <b>Different Google account</b> and nothing is touched.")
P("From a terminal: <font face='Mono' size='8.6'>tuxsync account</font>, <font face='Mono' size='8.6'>tuxsync signout [--revoke]</font> and "
  "<font face='Mono' size='8.6'>tuxsync switch-account --folder PATH</font>.")

# ================================================================== 14 startup, tray
H1("14. Starting at login, the tray icon and quitting", "tray")
H2("Starting at login", "autostart")
P(f"Tick {ui('Start TuxSync when I log in')} under <b>Startup and appearance</b> (it is also offered in the Welcome window). "
  "At your next login TuxSync starts minimized in the tray, once your desktop panel is ready. Untick it to turn this off. "
  f"From a terminal: {c('tuxsync autostart on')}, {c('tuxsync autostart off')} or {c('tuxsync autostart status')}.")
H2("The tray menu", "traymenu")
P("Click the tray icon to open the window. Right-click it for the menu.")
picture("tray_menu.png", 3.1, "The tray menu.")
table([
    ["Entry", "What it does"],
    ["Status line (greyed)", "The current state and the time of the last and next check."],
    ["<b>Open Drive folder</b>", "Opens your sync folder in your file manager."],
    ["<b>Open Drive in browser</b>", "Opens drive.google.com."],
    ["<b>Sync now</b>", "Checks Drive straight away."],
    ["<b>Pause syncing</b> / <b>Resume syncing</b>", "Pauses or resumes."],
    ["<b>Review pending deletions…</b>", "Appears only when deletions are waiting."],
    ["<b>Sign in with Google again…</b>", "Signs in again, for example after Google asked you to."],
    ["<b>Switch Google account…</b>", "Signs in as another account (section 13)."],
    ["<b>Sign out</b>", "Signs out (section 13)."],
    ["<b>Control window</b>", "Opens the main window."],
    ["<b>Open log</b>", "Opens TuxSync's log file."],
    ["<b>Open recovery trash</b>", "Opens the folder of files removed because they were deleted on Drive."],
    ["<b>User guide</b>", "Opens this guide."],
    ["<b>Quit tray (sync keeps running)</b>", "Closes the icon but leaves syncing running in the background."],
    ["<b>Quit and stop syncing</b>", "Stops everything, including the background sync."],
], [0.38, 0.62])
H2("Tray icon appearance", "trayicon")
P("Under <b>Startup and appearance</b>, <b>Tray icon appearance</b> lets you match the icon to your panel:")
bullets([
    "<b>Automatic (application theme)</b>: the default. TuxSync picks light or dark icons for you.",
    "<b>Light icons (for dark panels)</b>: use this if your panel is dark and the icon is hard to see.",
    "<b>Dark icons (for light panels)</b>: use this if your panel is light.",
])
H2("New-version notice", "updatenotice")
P("<b>Tell me when a new version of TuxSync is available</b>, under <b>Startup and appearance</b>, is on by default. Once a day "
  "TuxSync reads a small public file on tuxsync.com with the newest version number. Nothing about you, your account or your "
  "files is sent. Turn it off if you prefer; updates still arrive through your system's updates (section 3).")
H2("The background process", "background")
P("The actual syncing is done by a background process, and the tray icon and window are only a front end for it. This is why closing the window or even quitting the tray does not have to stop syncing.")
bullets([
    "Starting the tray starts the background process if it is not already running.",
    "If the background process ever stops unexpectedly, the tray starts it again within about 30 seconds.",
    "<b>Quit tray (sync keeps running)</b> leaves syncing on. <b>Quit and stop syncing</b> stops both.",
    "Settings you save in the window apply to the next sync, with no restart.",
])
P("Advanced users can run the background process under systemd instead: <font face='Mono' size='8.6'>systemctl --user enable --now tuxsync</font> "
  "(or <font face='Mono' size='8.6'>cleardrive</font> for the user install). The service does not restart itself if your sign-in has expired, so it does not loop.")

# ================================================================== 15 file manager
H1("15. Your file manager", "filemanager")
P("TuxSync adds a few things to your file manager so you can jump from a file on your computer to the same file on Google Drive. "
  "They work in <b>Dolphin</b> (KDE), <b>Nemo</b> (Linux Mint Cinnamon) and <b>Nautilus</b> (GNOME and Ubuntu). "
  "The <font face='Mono' size='8.6'>.deb</font> package installs the Dolphin and Nemo entries for you. Nautilus needs one command (see below).")
H2("The right-click menu", "rightclick")
P("Right-click a file or folder inside your TuxSync folder. In Dolphin the entries are in a <b>TuxSync</b> submenu. In Nemo they are in the main menu. "
  "In Nautilus they are under <b>Scripts</b>.")
table([
    ["Entry", "What it does"],
    [ui("Open in Google Drive"), "Opens the file or folder on drive.google.com in your web browser. You can select several items, up to eight at a time."],
    [ui("Copy Google Drive link"), "Copies the link to the clipboard so you can paste it into a message. Anyone who opens it still needs access in Google Drive."],
    [ui("Sync now"), "Asks TuxSync to check Google Drive straight away (Dolphin and Nemo only)."],
], [0.32, 0.68])
callout("note", "An item has a Drive link only once it has been synced. If you just created a file, click <b>Sync now</b> first. "
                "Items outside your TuxSync folder, and items in an additional backup location, have no link. TuxSync tells you so in a notification.")
H2("Opening Google Docs, Sheets and Slides", "openlinks")
P("Google's own documents have no file contents to download, so TuxSync keeps a small link file for each one. "
  "Double-click a link file in your file manager and it opens the document in your web browser. This works for these names:")
table([
    ["File", "Opens"],
    [c(".gdoc"), "Google Docs document"],
    [c(".gsheet"), "Google Sheets spreadsheet"],
    [c(".gslides"), "Google Slides presentation"],
    [c(".gform  .gdraw  .gsite  .gmap  .gjam  .gscript  .glink"), "Google Forms, Drawings, Sites, My Maps, Jamboard, Apps Script and shortcuts"],
], [0.5, 0.5])
H2("The TuxSync icon on your folder", "foldericon")
P(f"TuxSync puts its icon on your sync folder so it is easy to spot in the file manager. In Dolphin it does this with a small file named {c('.directory')}, which is never uploaded. "
  f"Any view settings Dolphin keeps in that file are left alone. To turn the icon off, set {c('folder_icon')} to {c('false')} in the settings file (section 18).")
H2("Installing or removing the entries by hand", "fmcommands")
P("If you installed TuxSync with the package, Dolphin and Nemo already have their entries. For Nautilus, or if you installed with <font face='Mono' size='8.6'>install.sh</font>, run:")
code("tuxsync filemanager install")
P("Then close all file manager windows and open one again. To see what is installed, or to take the entries away:")
code("tuxsync filemanager status\ntuxsync filemanager remove")
P(f"The same actions are available from a terminal: {c('tuxsync open PATH')} opens an item in Drive, and {c('tuxsync link --copy PATH')} prints and copies its link.")
H2("What this does not do", "fmlimits")
bullets([
    "It does not draw sync-status badges (green ticks and similar) on files. That needs a separate plug-in for each file manager and is not part of TuxSync yet.",
    "Thunar, PCManFM and Caja are not covered. The commands above still work from a terminal.",
])

# ================================================================== 15 where things live
H1("16. Where TuxSync keeps things", "files")
table([
    ["What", "Where"],
    ["Your synced files", f"The folder you chose, <font face='Mono' size='8.6'>~/Google Drive</font> by default"],
    ["Settings", "<font face='Mono' size='8.6'>~/.config/cleardrive/config.json</font>"],
    ["Google sign-in token", "<font face='Mono' size='8.6'>~/.config/cleardrive/token.json</font> (readable only by you)"],
    ["Your own Google client file (optional)", "<font face='Mono' size='8.6'>~/.config/cleardrive/client_secret.json</font>"],
    ["Sync history and status", "<font face='Mono' size='8.6'>~/.local/state/cleardrive/</font> (<font face='Mono' size='8.6'>state.db</font>, <font face='Mono' size='8.6'>status.json</font>, <font face='Mono' size='8.6'>account.json</font>)"],
    ["Other accounts' history", "<font face='Mono' size='8.6'>~/.local/state/cleardrive/accounts/</font>"],
    ["Database backups (last seven)", "<font face='Mono' size='8.6'>~/.local/state/cleardrive/database-backups/</font>"],
    ["Log file", "<font face='Mono' size='8.6'>~/.local/state/cleardrive/cleardrive.log</font>"],
    ["Last update check", "<font face='Mono' size='8.6'>~/.local/state/cleardrive/update-check.json</font>"],
    ["TuxSync's update source", "<font face='Mono' size='8.6'>/etc/apt/sources.list.d/tuxsync.sources</font> and its key in <font face='Mono' size='8.6'>/usr/share/keyrings/</font>"],
    ["Recovery folder", "<font face='Mono' size='8.6'>~/.local/share/cleardrive/trash/</font>"],
    ["This guide", "<font face='Mono' size='8.6'>/usr/share/doc/tuxsync/TuxSync-User-Guide.pdf</font>"],
], [0.38, 0.62])
P("The <b>Shortcut buttons</b> at the bottom of the window open the most useful of these: <b>My Drive folder</b>, <b>Drive in browser</b>, <b>Recovery folder</b> and <b>Log</b>.")
callout("tip", "When asking for help, the end of the log file is the most useful thing to share. It lists each action TuxSync took and any error, in plain language.")

# ================================================================== 16 command line
H1("17. Command-line reference", "cli")
P("Everything in the window can also be done from a terminal, which is useful on a server or over SSH. "
  "Run <font face='Mono' size='8.6'>tuxsync COMMAND --help</font> for the options of any command. <font face='Mono' size='8.6'>cleardrive</font> is an older name for the same program.")
table([
    ["Command", "What it does"],
    [c("tuxsync"), "With no command, opens the tray and window, like the menu entry."],
    [c("tuxsync tray"), "Starts the tray icon and window."],
    [c("tuxsync daemon"), "Runs the background sync (used by the tray and by systemd)."],
    [c("tuxsync status"), "Shows the folder, the mode, whether syncing is running, and the last result."],
    [c("tuxsync sync"), "Runs one sync now. Add <font face='Mono' size='8.6'>--dry-run</font> to see what would happen without changing anything."],
    [c("tuxsync control sync|pause|resume|reload|stop|ping"), "Talks to the running background sync."],
    [c("tuxsync setup"), "Saves settings: <font face='Mono' size='8.6'>--folder</font>, <font face='Mono' size='8.6'>--mode</font>, <font face='Mono' size='8.6'>--interval-minutes N</font>, "
                         "and <font face='Mono' size='8.6'>--client-secret FILE</font> to use your own Google client."],
    [c("tuxsync auth"), "Signs in from a terminal. Add <font face='Mono' size='8.6'>--no-browser</font> to get a link to open on another device."],
    [c("tuxsync account"), "Shows the signed-in account and the folder."],
    [c("tuxsync signout [--revoke]"), "Signs out. <font face='Mono' size='8.6'>--revoke</font> also removes TuxSync's access from your Google account."],
    [c("tuxsync switch-account --folder PATH"), "Signs in as another account with its own folder."],
    [c("tuxsync pending"), "Lists deletions waiting for approval."],
    [c("tuxsync approve PATH… | --all"), "Approves held deletions."],
    [c("tuxsync keep PATH… | --all"), "Keeps the files instead."],
    [c("tuxsync autostart on|off|status"), "Controls starting at login."],
    [c("tuxsync reset --yes"), "Forgets the sync history only. No files are touched. The next sync treats both sides as new and keeps both versions of any file that differs."],
    [c("tuxsync open PATH…"), "Opens files or folders from your TuxSync folder in Google Drive in your browser. Also opens Google Docs link files."],
    [c("tuxsync link [--copy] PATH…"), "Prints the Google Drive link of files or folders. Add <font face='Mono' size='8.6'>--copy</font> to copy it to the clipboard."],
    [c("tuxsync filemanager install|remove|status"), "Adds, removes or lists the right-click entries for Dolphin, Nemo and Nautilus."],
    [c("tuxsync guide"), "Opens this guide. Add <font face='Mono' size='8.6'>--print-path</font> to print where it is."],
    [c("tuxsync about"), "Shows the version, developer and the guide's location."],
    [c("tuxsync check-update"), "Checks tuxsync.com for a newer version now and says how to install it."],
    [c("tuxsync --version"), "Prints the version number."],
], [0.4, 0.6])

# ================================================================== 17 settings file
H1("18. The settings file", "settings")
P(f"Most settings live in the window, but they are stored in a plain text file, {c('~/.config/cleardrive/config.json')}, "
  "that you can also edit by hand. Changes apply to the next sync. If the file contains a mistake, TuxSync ignores it and keeps using the previous settings, so a typing error cannot stop syncing.")
table([
    ["Setting", "Default", "Meaning"],
    [c("root"), "~/Google Drive", "The local sync folder."],
    [c("remote_root"), "root", "<font face='Mono' size='8.6'>root</font> syncs all of My Drive. Put a Drive folder's ID here to sync just that folder."],
    [c("mode"), "download", f"<font face='Mono' size='8.6'>download</font>, <font face='Mono' size='8.6'>backup</font> or <font face='Mono' size='8.6'>two-way</font>."],
    [c("interval"), "60", "Seconds between checks of Google Drive. The window uses minutes (1 to 60). The file accepts 10 to 86400."],
    [c("propagate_deletes"), "false", "Whether two-way mode passes on deletions (after the safety checks)."],
    [c("unlimited_deletes"), "false", "Turns off the batch-size check. Not recommended."],
    [c("guard_min / guard_fraction"), "20 / 0.25", "Tuning for the batch-size check."],
    [c("trash_days"), "0", "Delete files in the recovery folder after this many days. 0 keeps them until you remove them."],
    [c("ignore"), "[ ]", "Extra file name patterns to leave out, for example <font face='Mono' size='8.6'>[\"*.iso\", \"cache\"]</font>."],
    [c("backup_interval"), "900", "Seconds between runs of additional backup locations."],
    [c("locations"), "[ ]", "The additional backup locations. Use the window to change these."],
    [c("folder_icon"), "true", "Show the TuxSync icon on the sync folder in the file manager."],
    [c("tray_appearance"), "auto", "<font face='Mono' size='8.6'>auto</font>, <font face='Mono' size='8.6'>light</font> or <font face='Mono' size='8.6'>dark</font>."],
    [c("check_updates"), "true", "Check tuxsync.com once a day and say when a newer version is out."],
], [0.28, 0.17, 0.55])
callout("tip", "To try TuxSync on a small part of your Drive first, create a folder in Drive, copy its ID from the address bar, and set <font face='Mono' size='8.6'>remote_root</font> to that ID.")
H2("Using your own Google client (advanced)", "ownclient")
P("TuxSync normally signs in with the Google client that came with it. If your copy was built without one, or you prefer your own Google Cloud project, "
  "create a <b>Desktop app</b> OAuth client for the Google Drive API in the Google Cloud console, download its JSON file, and run:")
code("tuxsync setup --client-secret /path/to/client_secret.json")

# ================================================================== 18 troubleshooting
H1("19. Troubleshooting and questions", "troubleshooting")
def qa(question, answer_blocks):
    story.append(Paragraph(question, h3))
    for blk in answer_blocks:
        story.append(Paragraph(blk, body))

qa("The window does not open and a message says it needs a Qt library.", [
    "The window toolkit is missing. Run <font face='Mono' size='8.6'>sudo apt install python3-pyqt6</font> and start TuxSync again. "
    "If you installed TuxSync without apt, <font face='Mono' size='8.6'>pip install --user --break-system-packages PySide6-Essentials</font> works too."])
qa("The window does not open and a message mentions the Qt platform plugin “xcb”.", [
    "Run <font face='Mono' size='8.6'>sudo apt install libxcb-cursor0</font> and start TuxSync again."])
qa("The TuxSync entries do not appear when I right-click.", [
    "Close every file manager window and open one again. Run <font face='Mono' size='8.6'>tuxsync filemanager status</font> to see what is installed. "
    "For Nautilus, or an install made with <font face='Mono' size='8.6'>install.sh</font>, run <font face='Mono' size='8.6'>tuxsync filemanager install</font>. "
    "In Dolphin the entries are in a <b>TuxSync</b> submenu, and on some versions they are under <b>Actions</b>."])
qa("Open in Google Drive says the item has not been synced yet.", [
    "Click <b>Sync now</b> in TuxSync and wait until the status card says it is up to date, then try again. New files get a Drive link only after their first sync."])
qa("I type tuxsync but an old version starts.", [
    "Run <font face='Mono' size='8.6'>which -a tuxsync</font>. If <font face='Mono' size='8.6'>~/.local/bin/tuxsync</font> is listed first, it is an old per-user install. "
    "Remove it with <font face='Mono' size='8.6'>bash uninstall.sh</font> from the old folder, then run <font face='Mono' size='8.6'>hash -r</font>."])
qa("A backup location says its Drive folder name is already used.", [
    "Something else at the top level of your Drive already has the name you chose, or another location uses it. Your files are still being backed up, into the folder under its current name. "
    "Select the location, click <b>Edit</b> and give it a name that is free, then click <b>Sync now</b>. TuxSync renames its folder in Drive and nothing is uploaded again. "
    "Versions before 3.10.8 stopped backing up that location completely until the name was changed, so nothing was recorded and renames could not be followed either."])
qa("I renamed or moved a file or folder in an additional backup location, and Google Drive now shows it twice.", [
    "Before version 3.10.7 a backup location had no way to follow a rename. It saw a new name, uploaded it, and kept the old copy because backups never delete. "
    "From 3.10.7 TuxSync renames or moves the Drive copy to match. Open Google Drive in your browser and delete the extra copy that an older version left behind. "
    "TuxSync never removes it for you. If new duplicates still appear, run "
    "<font face='Mono' size='8.6'>grep BACKUP ~/.local/state/cleardrive/cleardrive.log | tail -20</font> and look for a <i>BACKUP MOVE</i> line."])
qa("I renamed or moved a file or folder in my sync folder, and Google Drive now shows it twice.", [
    "In two-way and backup modes TuxSync should rename or move the item on Drive. It recognises a rename by the file's inode number, "
    "or, from version 3.10.6, by its size, modification time and checksum, so it also works on drives whose inode numbers change. "
    "Versions before 3.10.6 could upload the renamed item as new and leave the old one behind. Upgrade, then open Google Drive in your browser "
    "and delete the extra copy. Anything TuxSync deletes goes to Drive's trash, so nothing is lost. "
    "In download-only mode TuxSync never changes Drive, so a rename is not sent there."])
qa("There is no tray icon.", [
    "Make sure your panel has a system tray. On GNOME you need a tray extension. You can still open the window with <font face='Mono' size='8.6'>tuxsync</font> and use it normally."])
qa("The sign-in page says the app has not been verified.", [
    "This is expected while TuxSync has not been through Google's review. Choose the option to continue only if you installed TuxSync yourself from a source you trust."])
qa("Google says access is blocked, or that TuxSync has not completed verification.", [
    "While Google is still reviewing TuxSync, only invited testers can sign in. Email the address on tuxsync.com to be added, using the Google account you sign in with."])
qa("The sign-in finished in the browser, but TuxSync says Drive access was not given.", [
    "Google's page has a box for access to your Google Drive. If it is left unticked, TuxSync is signed in but cannot see your files. "
    "Click <b>Sign in with Google…</b> again and tick the box before you click Continue."])
qa("TuxSync says Google Drive access is turned off.", [
    "Google is refusing every Drive request from the Google project this copy of TuxSync signs in with, so no sign-in can fix it on your side. "
    "Your files are safe and nothing was changed. Please report it to the developer. If you set up your own Google client (section 18), "
    "open its project in the Google Cloud console, enable the <b>Google Drive API</b>, wait a few minutes and click <b>Sync now</b>."])
qa("A new TuxSync version is out, but my updates do not offer it.", [
    "Updates can take a day to appear, because your system checks on its own schedule. To check now, run "
    "<font face='Mono' size='8.6'>sudo apt update</font>, then update as usual. If it still does not appear, make sure TuxSync's "
    "source is switched on in your system's software sources settings, and that "
    "<font face='Mono' size='8.6'>/etc/apt/sources.list.d/tuxsync.sources</font> exists. Installing the newest .deb from tuxsync.com once adds it again."])
qa("After I sign in, nothing seems to happen.", [
    "Update to the latest version. Earlier previews could leave the Welcome window open after a successful sign-in. "
    "If the browser said the authentication completed, run <font face='Mono' size='8.6'>tuxsync account</font> to check that you are signed in, then start TuxSync again."])
qa("The status says Offline — will retry.", [
    "TuxSync could not reach Google. Check your internet connection. It keeps retrying by itself and recovers without help. "
    "If it persists with a working connection, look at the end of the log (<b>Log</b> button) for the reason."])
qa("The status says Please sign in again.", [
    "Google has asked for a new sign-in, which can happen after a password change or after you removed TuxSync's access. "
    "Click <b>Sign in with Google…</b>. Syncing resumes right away and nothing is lost. "
    "While TuxSync is in Google's testing stage, Google ends each tester's sign-in after seven days, so testers see this about once a week."])
qa("A file I added on Drive has not appeared.", [
    "Click <b>Sync now</b>. If it still does not appear, check that the mode is <b>download</b> or <b>two-way</b> (<b>backup</b> ignores Drive), "
    "that the file is in My Drive and not only under “Shared with me”, and that its name is not one of the ignored patterns in section 11."])
qa("A file I added on this computer has not appeared on Drive.", [
    "Uploads need <b>backup</b> or <b>two-way</b> mode. In the default <b>download</b> mode, local files are not uploaded."])
qa("TuxSync says deletions are waiting for approval, but I did not delete anything.", [
    "A file was removed on one side, perhaps by another program or by an unmounted disk. Open <b>Review pending deletions…</b>, read each row and choose <b>Keep</b> unless you meant it."])
qa("I deleted a file by mistake.", [
    "If you deleted it on this computer, open Google Drive in your browser, choose <b>Trash</b>, and restore it. If it was deleted on Drive, "
    "your local copy is in the recovery folder (<b>Recovery folder</b> button)."])
qa("It says Sync folder marker missing.", [
    "TuxSync could not find its <font face='Mono' size='8.6'>.cleardrive-root</font> marker in your sync folder. This usually means the disk holding the folder is not mounted, "
    "and TuxSync refuses to sync rather than risk treating that as a mass deletion. Mount the disk and sync again. If you moved the folder on purpose, run "
    "<font face='Mono' size='8.6'>tuxsync reset --yes</font> and then set the new folder."])
qa("It says Another sync is already running.", [
    "A second sync was started while one was in progress. Wait for the first to finish. This message is harmless."])
qa("It says Different Google account.", [
    "The folder was synced with another account. Use <b>Switch Google account…</b> to sign in as that account again, or to give the new account its own folder (section 13)."])
qa("Can I use two Google accounts at the same time?", [
    "Not yet. You can switch between accounts, and each keeps its own folder and history, but only one account syncs at a time."])
qa("Does TuxSync send my files anywhere other than Google?", [
    "No. TuxSync talks only to Google, to sign you in and to read and write your Drive. It has no analytics and no other servers."])
qa("How do I start over without losing my files?", [
    f"Run <font face='Mono' size='8.6'>tuxsync reset --yes</font>. It forgets only TuxSync's sync history. Your files on this computer and in Drive are not touched. "
    "The next sync treats both sides as new and keeps both versions of any file that differs."])

# ================================================================== 19 privacy
H1("20. Privacy and security", "privacy")
bullets([
    f"{b('Your password stays with Google.')} You sign in on Google's own page in your browser. TuxSync only receives a token.",
    f"{b('The token is stored on your computer only.')} It is in <font face='Mono' size='8.6'>~/.config/cleardrive/token.json</font>, readable only by your user.",
    f"{b('Access is limited to what you approve.')} TuxSync asks for access to your Google Drive so it can sync your files. It does not ask for your email, contacts or calendar.",
    f"{b('You can revoke access at any time')} from your Google account's security settings, under the apps that have access, or by using <b>Sign out</b> with the revoke option.",
    f"{b('Nothing is sent to the developer.')} TuxSync has no analytics, no crash reporting and no server of its own. "
    "The daily new-version check only downloads a public file from tuxsync.com and sends nothing about you.",
    f"{b('Updates are signed.')} Your system installs a TuxSync update only if the developer's key signed it.",
    f"{b('Your files are not changed without a safety net.')} Deletions go to Drive's trash or the recovery folder, conflicts keep both versions, "
    "downloads are checked against Google's checksum before they replace anything, and large deletions wait for approval.",
])

# ================================================================== 20 about
H1("21. About TuxSync", "about", force=True)
P(f"{b('TuxSync')} {__version__}", ParagraphStyle("abt", parent=body, fontSize=16, leading=20, spaceAfter=2, fontName="Fira-Bold"))
P(about.TAGLINE, lead)
table([
    ["Developer", f"<b>{about.DEVELOPER}</b>"],
    ["Version", __version__],
    ["Copyright", about.COPYRIGHT.replace("Copyright © ", "© ")],
    ["Licence", about.LICENSE_NAME + " (free software, no warranty)"],
    ["Contact", f"<link href='mailto:{about.CONTACT_EMAIL}' color='#1d5fd1'>{about.CONTACT_EMAIL}</link>"],
    ["Website", f"<link href='{about.WEBSITE_URL}' color='#1d5fd1'>{about.WEBSITE_URL.replace('https://', '')}</link>"],
    ["Privacy policy", f"<link href='{about.PRIVACY_URL}' color='#1d5fd1'>{about.PRIVACY_URL.replace('https://', '')}</link>"],
    ["Runs on", "Linux (Debian, Ubuntu, Kubuntu, Linux Mint, KDE neon and others)"],
    ["Written in", "Python, with Qt (PyQt6 or PySide6) for the window"],
], [0.24, 0.76], header=False)
H2("Where to find this guide", "findguide")
P("This guide is installed with TuxSync, so you always have it, even offline. You can open it in any of these ways:")
bullets([
    "In the TuxSync window, scroll to the <b>About TuxSync</b> card and click <b>Open user guide</b>.",
    "Right-click the tray icon and choose <b>User guide</b>.",
    "Right-click TuxSync in your application menu and choose <b>User guide</b>.",
    f"In a terminal, run {c('tuxsync guide')}. Add {c('--print-path')} to print where the file is.",
    "Open the file directly: <font face='Mono' size='8.6'>/usr/share/doc/tuxsync/TuxSync-User-Guide.pdf</font>.",
])
picture("control_window.png", 2.5, "The About TuxSync card is near the bottom of the window. Click Open user guide to open this guide.", crop=(0, 2040, 1200, 2544))
H2("Notices", "notices")
P(about.NOTICE + " The Google Drive name is used here only to say what TuxSync works with.")
P("TuxSync is built with Python, Qt for Python (PyQt6 or PySide6), the Google API Client Library for Python, google-auth-oauthlib and watchdog. "
  "Each is the work of its own authors and is used under its own licence. All other product names are the property of their owners.")
H2("Licence", "licence")
P("TuxSync is free software. You may use it for any purpose, read and change its code, and share it with others. "
  "If you share a changed version, you must keep it under the same licence and make its source code available. "
  "There is no warranty: the program is provided as it is, to the extent the law allows.")
P(f"The licence is the {about.LICENSE_NAME}. The full text is in {c('/usr/share/common-licenses/GPL-3')}, "
  f"in {c('/usr/share/doc/tuxsync/LICENSE')} and at {c('https://www.gnu.org/licenses/gpl-3.0.html')}. "
  f"TuxSync is installed as plain Python files, so the source code is already on your computer, in {c('/usr/lib/python3/dist-packages/cleardrive')}.")
# ------------------------------------------------------------------ build
OUT.parent.mkdir(parents=True, exist_ok=True)
doc.multiBuild(story)
print(f"Wrote {OUT}  ({OUT.stat().st_size // 1024} KB)")
