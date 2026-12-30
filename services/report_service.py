"""PDF report generation with ReportLab."""
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

from config import Config
from services.prediction_service import RECOMMENDATIONS, RISK_LEVELS

NAVY, GREEN = colors.HexColor("#0b1f33"), colors.HexColor("#1f6f4a")
SEV = {"No Fire Detected": "#2e8b57", "No Smoke Detected": "#2e8b57", "Safe": "#2e8b57", "Low": "#8bbf3f",
       "Low Risk": "#8bbf3f", "Moderate": "#f08a24", "Medium Risk": "#f08a24", "High": "#e0551f",
       "High Risk": "#e0551f", "Critical": "#c62828", "Dense": "#c62828", "Critical Risk": "#c62828"}
DISCLAIMER = ("This report is generated automatically by a machine-learning model and is intended for "
              "decision support and academic demonstration only. Severity and intensity levels are estimates. "
              "It must not replace professional assessment or official emergency services. "
              "If you believe there is a real fire, contact your local emergency number immediately.")


def _img(path: Path, max_w, max_h):
    w, h = PILImage.open(path).size
    k = min(max_w / w, max_h / h)
    return Image(str(path), width=w * k, height=h * k)


def build_pdf(pred, out_path: Path):
    ss = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=ss["Title"], textColor=NAVY, fontSize=19, leading=23)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=GREEN, spaceBefore=10)
    body = ParagraphStyle("b", parent=ss["BodyText"], leading=14)
    cap = ParagraphStyle("c", parent=ss["BodyText"], fontSize=8, alignment=TA_CENTER, textColor=colors.grey)
    small = ParagraphStyle("s", parent=body, fontSize=8, textColor=colors.grey)

    def colored(txt):
        return Paragraph(f'<font color="{SEV.get(txt, "#333333")}"><b>{escape(txt)}</b></font>', body)

    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title=f"Wildfire Report #{pred.id}", author="AI-Powered Wildfire and Smoke Detection System")
    S = [Paragraph("AI-Powered Wildfire and Smoke Detection System", title),
         Paragraph("Prediction Report", ParagraphStyle("sub", parent=body, alignment=TA_CENTER, textColor=GREEN)),
         Spacer(1, 10)]
    rows = [["Prediction ID", f"#{pred.id}"], ["Date and time", pred.created_at.strftime("%d %b %Y, %H:%M UTC")],
            ["Input type", pred.input_type], ["Uploaded filename", Paragraph(escape(pred.filename), body)],
            ["Fire severity", colored(pred.fire_severity)], ["Smoke intensity", colored(pred.smoke_intensity)],
            ["Overall wildfire risk", colored(pred.overall_risk)], ["Detection confidence", f"{pred.confidence:.1f}%"]]
    if pred.frames_analyzed:
        rows.append(["Frames analysed", str(pred.frames_analyzed)])
    t = Table(rows, colWidths=[5 * cm, 11.5 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef2f5")),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d1d9")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    S += [t, Paragraph("Detailed prediction summary", h2), Paragraph(escape(pred.prediction_summary or ""), body)]

    static = Config.RESULT_DIR.parent
    for it in pred.details.get("items", []):
        block = [Paragraph(f"{escape(it['caption'])}: fire {escape(it['fire'])}, smoke {escape(it['smoke'])}", h2)]
        cells, caps = [], []
        for key, label in (("original", "Original"), ("detection", "Fire / smoke detection"),
                           ("heatmap", "SHAP heatmap"), ("overlay", "SHAP overlay")):
            p = static / it[key]
            if p.exists():
                cells.append(_img(p, 8 * cm, 5.6 * cm)); caps.append(Paragraph(label, cap))
        if len(cells) == 4:
            g = Table([cells[:2], caps[:2], cells[2:], caps[2:]], colWidths=[8.3 * cm, 8.3 * cm])
            g.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            block.append(g)
        block.append(Paragraph("<b>SHAP explanation.</b> " + escape(it["explanation"]), body))
        S.append(KeepTogether(block))
    S.append(Paragraph("How to read the SHAP images", h2))
    S.append(Paragraph("Red areas increased the model's confidence in its prediction; blue areas decreased it. "
                       "The overlay places the heatmap on the original picture.", body))

    level = RISK_LEVELS.index(pred.overall_risk)
    S.append(Paragraph("Safety recommendations", h2))
    for r in RECOMMENDATIONS[level]:
        S.append(Paragraph("&bull; " + escape(r), body))
    S += [Spacer(1, 14), Paragraph("Disclaimer", h2), Paragraph(DISCLAIMER, small)]

    def footer(c, d):
        c.saveState(); c.setFont("Helvetica", 8); c.setFillColor(colors.grey)
        c.drawString(2 * cm, 1 * cm, f"Prediction #{pred.id}  |  AI-Powered Wildfire and Smoke Detection System")
        c.drawRightString(A4[0] - 2 * cm, 1 * cm, f"Page {d.page}"); c.restoreState()

    doc.build(S, onFirstPage=footer, onLaterPages=footer)
    return out_path
