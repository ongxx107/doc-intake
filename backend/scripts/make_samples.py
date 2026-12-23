"""Generate the sample library: seven documents from one fictional company.

    python scripts/make_samples.py ../samples

Saltmarsh Instruments does not exist. Its documents are written to overlap the
way a real team's do: the same products, customers and people turn up in a
quarterly review, a datasheet, architecture notes, a roadmap deck, a sales
pipeline, an interview write-up and an incident review. That overlap is what
makes the knowledge graph worth looking at, and it gives questions whose
answers need more than one document.

One file per format the app reads, so the set doubles as the test corpus.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

REGIONS = [
    # region, Q3 revenue, Q2 revenue (EUR thousand), growth
    ("Nordics", "1,840", "1,610", "14.3%"),
    ("British Isles", "1,275", "1,190", "7.1%"),
    ("Benelux", "960", "1,020", "-5.9%"),
    ("Iberia", "410", "300", "36.7%"),
    ("Total", "4,485", "4,120", "8.9%"),
]

SPECIFICATIONS = [
    ("Parameter", "Range", "Accuracy"),
    ("Dissolved oxygen", "0 to 20 mg/L", "+/- 0.1 mg/L"),
    ("pH", "2 to 12", "+/- 0.05"),
    ("Turbidity", "0 to 1000 NTU", "+/- 2 percent"),
    ("Temperature", "-5 to 45 C", "+/- 0.1 C"),
    ("Salinity", "0 to 42 PSU", "+/- 0.2 PSU"),
]

PIPELINE = [
    ("Account", "Region", "Owner", "Stage", "Buoys", "Value (EUR k)", "Expected close"),
    ("Dunmore Port Authority", "British Isles", "Tomas Rivera", "Contract", 60, 540, "2026-11-15"),
    ("Fjordline Aquaculture", "Nordics", "Daniel Okafor", "Renewal at risk", 85, 610, "2026-12-01"),
    ("Rhine Delta Water Board", "Benelux", "Tomas Rivera", "Pilot", 24, 190, "2026-12-10"),
    ("Atlantica Marine", "Iberia", "Tomas Rivera", "Proposal", 40, 320, "2027-01-20"),
    ("Skagen Harbour Trust", "Nordics", "Daniel Okafor", "Qualified", 30, 255, "2027-02-28"),
]


def build_all(out_dir: Path) -> list[Path]:
    """Write every sample document into `out_dir` and return the paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return [
        business_review(out_dir / "q3-business-review.docx"),
        datasheet(out_dir / "kestrel-s2-datasheet.pdf"),
        architecture(out_dir / "harbor-platform-architecture.md"),
        roadmap(out_dir / "product-roadmap-2027.pptx"),
        pipeline(out_dir / "sales-pipeline.xlsx"),
        interview(out_dir / "customer-interview-fjordline.html"),
        incident(out_dir / "incident-review-2026-09-14.txt"),
    ]


# --- Word ---------------------------------------------------------------------


def business_review(path: Path) -> Path:
    from docx import Document

    doc = Document()
    doc.add_heading("Q3 2026 Business Review", level=0)
    doc.add_paragraph(
        "Prepared by Ingrid Solheim, chief executive of Saltmarsh Instruments, for the "
        "board meeting of 14 October 2026."
    )

    doc.add_heading("Summary", level=1)
    doc.add_paragraph(
        "Revenue for the third quarter was EUR 4,485 thousand, up 8.9% on the second "
        "quarter. Growth came from the Kestrel S2 buoy, which now accounts for 71% of "
        "hardware revenue, and from Harbor platform subscriptions, which passed EUR 1 million "
        "in annual recurring revenue for the first time. Gross margin held at 58%."
    )
    doc.add_paragraph(
        "Three things need the board's attention: the decline in Benelux, the renewal risk at "
        "Fjordline Aquaculture, and the ingestion outage of 14 September."
    )

    doc.add_heading("Regional results", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    header = ("Region", "Q3 revenue (EUR k)", "Q2 revenue (EUR k)", "Growth")
    for cell, text in zip(table.rows[0].cells, header, strict=True):
        cell.text = text
    for row in REGIONS:
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text

    doc.add_paragraph(
        "The Nordics remain the largest region. Fjordline Aquaculture took delivery of 40 "
        "more Kestrel S2 buoys for its salmon farms in July, before the problems described "
        "below."
    )
    doc.add_paragraph(
        "The British Isles grew 7.1%. Dunmore Port Authority extended its harbour monitoring "
        "network and is negotiating a further 60 buoys."
    )
    doc.add_paragraph(
        "Benelux fell 5.9% because the Rhine Delta Water Board moved its pilot from September "
        "to the fourth quarter. The order is delayed, not lost."
    )
    doc.add_paragraph(
        "Iberia grew fastest, at 36.7%, from a small base. Atlantica Marine, the distributor "
        "signed in May, placed its first stocking order."
    )

    doc.add_heading("Risks", level=1)
    doc.add_paragraph(
        "Fjordline Aquaculture is our second largest customer and its contract renews on "
        "1 December. Its operations team reports that turbidity readings drift after about six "
        "weeks in the water because of biofouling. Daniel Okafor, who leads customer success, "
        "interviewed them on 22 September; his notes are filed separately.",
        style="List Bullet",
    )
    doc.add_paragraph(
        "Harbor stopped ingesting data for 3 hours 20 minutes on 14 September when a "
        "certificate on the MQTT broker expired. No readings were lost. Priya Nair, head of "
        "engineering, owns the follow-up actions.",
        style="List Bullet",
    )

    doc.add_heading("Outlook", level=1)
    doc.add_paragraph(
        "Fourth-quarter revenue is forecast at EUR 4.9 million, on the assumption that the "
        "Dunmore Port Authority contract closes in November. Tomas Rivera, vice president of "
        "sales, puts that at 80% likely."
    )
    doc.save(str(path))
    return path


# --- PDF ----------------------------------------------------------------------


def datasheet(path: Path) -> Path:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_margins(22, 20, 22)
    pdf.set_auto_page_break(True, margin=20)
    # A fixed date keeps the file identical from one run to the next.
    pdf.creation_date = datetime(2026, 10, 2, tzinfo=UTC)
    pdf.add_page()

    def heading(text: str, size: float) -> None:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", size)
        pdf.cell(0, size * 0.55, text, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)

    def paragraph(text: str) -> None:
        pdf.set_font("Helvetica", "", 10.5)
        pdf.multi_cell(0, 5.4, text, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)

    def bullets(items: list[str]) -> None:
        pdf.set_font("Helvetica", "", 10.5)
        for item in items:
            pdf.multi_cell(0, 5.4, f"- {item}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)

    heading("Kestrel S2 Water Quality Buoy", 20)
    paragraph(
        "The Kestrel S2 is a solar-powered buoy from Saltmarsh Instruments that measures "
        "water quality continuously and reports it over LoRaWAN. It is built for harbours, "
        "fish farms and river authorities that need readings every few minutes without "
        "sending a boat out."
    )

    heading("Key features", 13)
    bullets(
        [
            "Five sensors in one housing: dissolved oxygen, pH, turbidity, temperature and "
            "salinity.",
            "Solar panel and battery run the buoy for 18 months between service visits.",
            "Readings every 5 minutes, sent over LoRaWAN to the Harbor platform.",
            "On-board storage keeps 72 hours of readings when the network or the platform is "
            "unavailable, and uploads them once the link returns.",
        ]
    )

    heading("Measurement specifications", 13)
    pdf.set_font("Helvetica", "", 10)
    with pdf.table(col_widths=(60, 50, 50), line_height=6.5, text_align="LEFT") as table:
        for row in SPECIFICATIONS:
            cells = table.row()
            for text in row:
                cells.cell(text)
    pdf.ln(3)

    heading("Maintenance", 13)
    paragraph(
        "Sensors should be cleaned every six weeks in productive waters. Biofouling, the "
        "growth of algae and barnacles on the optical window, is the main cause of drift in "
        "turbidity readings. The Kestrel S2 has no automatic wiper; cleaning is manual."
    )

    heading("Ordering", 13)
    paragraph(
        "The Kestrel S2 replaces the Kestrel S1, which is no longer sold. Each buoy is "
        "supplied with a one-year Harbor subscription. Lead time is four weeks."
    )
    pdf.output(str(path))
    return path


# --- Markdown -----------------------------------------------------------------


def architecture(path: Path) -> Path:
    path.write_text(
        """\
# Harbor Platform Architecture

Maintained by Priya Nair and the platform team at Saltmarsh Instruments. Last reviewed
2 October 2026.

Harbor is the cloud platform that receives readings from Kestrel buoys, stores them, and
raises alerts. This note describes how a reading travels from the water to a customer's
dashboard, and where the design is weak.

## Ingestion

A Kestrel S2 sends a reading every five minutes over LoRaWAN. Gateways on shore forward the
packets to our MQTT broker, and the ingest service subscribes to the broker, validates each
payload and writes it to the database.

```json
{"buoy": "KS2-04417", "ts": "2026-09-14T06:10:00Z", "do_mg_l": 8.4, "ph": 7.9, "ntu": 3.1}
```

The broker is a single point of failure for live data. If it is unreachable, buoys keep 72
hours of readings on board and replay them when the link comes back, so an outage delays
data rather than losing it. That is what happened on 14 September 2026.

## Storage

Readings are stored in PostgreSQL with the TimescaleDB extension. Each customer has a
hypertable partitioned by week. Raw readings are kept for two years; hourly aggregates are
kept indefinitely.

| Service | Language | Depends on |
| --- | --- | --- |
| ingest | Go | MQTT broker, PostgreSQL |
| alerts | Python | PostgreSQL |
| dashboard API | TypeScript | PostgreSQL |

## Alerting

The alerts service evaluates customer-defined rules every minute, for example "dissolved
oxygen below 5 mg/L for 15 minutes". Fjordline Aquaculture runs 212 such rules across its
salmon farms and is the heaviest user of this feature.

## Known limitations

Harbor cannot tell a fouled sensor from a real change in the water. When biofouling makes
turbidity readings drift upward, customers see a slow rise and some alerts fire falsely.
Drift detection is planned as part of the anomaly detection work on the 2027 roadmap.

Certificates on the MQTT broker are renewed by hand. Automating this is the main action from
the September incident.
""",
        encoding="utf-8",
    )
    return path


# --- PowerPoint ---------------------------------------------------------------


def roadmap(path: Path) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()

    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = "Product Roadmap 2027"
    slide.placeholders[1].text = "Saltmarsh Instruments - presented by Priya Nair, October 2026"

    def bullet_slide(title: str, points: list[str]) -> None:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        frame = slide.placeholders[1].text_frame
        frame.text = points[0]
        for point in points[1:]:
            frame.add_paragraph().text = point

    bullet_slide(
        "Where we are",
        [
            "Kestrel S2 is 71% of hardware revenue; Kestrel S1 is retired",
            "Harbor passed EUR 1 million in annual recurring revenue in Q3 2026",
            "Biggest complaint from customers: biofouling makes turbidity readings drift",
        ],
    )
    bullet_slide(
        "Kestrel S3",
        [
            "Adds a nitrate sensor, the feature aquaculture customers ask for most",
            "Adds an automatic wiper that cleans the optical window every hour",
            "The wiper removes the six-week manual cleaning that biofouling forces today",
            "Prototype in February 2027, general availability in June 2027",
        ],
    )
    bullet_slide(
        "Harbor",
        [
            "Anomaly detection, including drift detection for fouled sensors, in Q1 2027",
            "Public API version 2 in Q2 2027",
            "Automated certificate rotation for the MQTT broker by end of November 2026",
        ],
    )
    bullet_slide(
        "Retention plan for Fjordline Aquaculture",
        [
            "Offer a wiper retrofit kit for its 85 Kestrel S2 buoys, from March 2027",
            "Free cleaning visits until the retrofit is fitted",
            "Daniel Okafor owns the account plan",
        ],
    )

    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Milestones"
    rows = [
        ("Milestone", "Owner", "Date"),
        ("Certificate rotation automated", "Priya Nair", "November 2026"),
        ("Kestrel S3 prototype", "Priya Nair", "February 2027"),
        ("Wiper retrofit kit ships", "Daniel Okafor", "March 2027"),
        ("Kestrel S3 general availability", "Priya Nair", "June 2027"),
    ]
    shape = slide.shapes.add_table(len(rows), 3, Inches(0.7), Inches(1.6), Inches(8.6), Inches(2.4))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            shape.table.cell(r, c).text = text

    deck.save(str(path))
    return path


# --- Excel --------------------------------------------------------------------


def pipeline(path: Path) -> Path:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Pipeline"
    for row in PIPELINE:
        sheet.append(row)

    summary = book.create_sheet("By region")
    summary.append(("Region", "Open deals", "Value (EUR k)"))
    totals: dict[str, list[int]] = {}
    for _, region, _, _, _, value, _ in PIPELINE[1:]:
        entry = totals.setdefault(region, [0, 0])
        entry[0] += 1
        entry[1] += value
    for region, (deals, value) in totals.items():
        summary.append((region, deals, value))

    book.save(str(path))
    return path


# --- HTML ---------------------------------------------------------------------


def interview(path: Path) -> Path:
    path.write_text(
        """\
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Customer interview: Fjordline Aquaculture</title>
</head>
<body>
  <h1>Customer interview: Fjordline Aquaculture</h1>
  <p>Conducted by Daniel Okafor on 22 September 2026 with Astrid Lund, operations manager
  at Fjordline Aquaculture. Fjordline runs 85 Kestrel S2 buoys across eleven salmon farms
  and its contract renews on 1 December 2026.</p>

  <h2>What works</h2>
  <ul>
    <li>Harbor alerting. Astrid's team has 212 rules and says the dissolved oxygen alerts
    have twice let them move fish before a low-oxygen event.</li>
    <li>Battery life. No buoy has needed a battery visit since installation.</li>
  </ul>

  <h2>What does not</h2>
  <p>Turbidity readings drift upward after about six weeks in the water. The cause is
  biofouling on the optical window. Fjordline now sends a boat to clean every buoy once a
  month, which Astrid costs at 1,400 euros per farm per visit.</p>
  <blockquote>We bought these so we would not have to send boats out. Now we send boats out
  to clean the thing that was meant to save us the boats.</blockquote>
  <p>False turbidity alerts have also made the night shift start ignoring alerts in general,
  which worries her more than the cleaning cost.</p>

  <h2>What they want</h2>
  <ol>
    <li>An automatic wiper, fitted to the buoys they already own.</li>
    <li>A nitrate sensor.</li>
    <li>For Harbor to warn them when a sensor is fouled, not report bad numbers.</li>
  </ol>

  <h2>Renewal risk</h2>
  <p>Astrid has asked BlueCurrent Systems, a competitor, for a quote. She said she would
  rather stay, and that a firm date for a wiper retrofit would be enough to renew for a
  year. Without one she expects to move at least half the farms.</p>
</body>
</html>
""",
        encoding="utf-8",
    )
    return path


# --- Plain text ---------------------------------------------------------------


def incident(path: Path) -> Path:
    path.write_text(
        """\
INCIDENT REVIEW: HARBOR INGESTION OUTAGE, 14 SEPTEMBER 2026

Author: Priya Nair
Severity: 2
Duration: 3 hours 20 minutes (06:10 to 09:30 UTC)

What happened

At 06:10 UTC the TLS certificate on the Harbor MQTT broker expired. LoRaWAN gateways could
no longer connect, and the ingest service received no readings. Dashboards showed stale data
for every customer. The on-call engineer was paged at 06:25 by the "no data" alert, and at
first suspected the gateways. The expired certificate was found at 09:05 and replaced by
09:30.

Impact

No readings were lost. Every Kestrel S2 stores 72 hours of readings on board, and all buoys
replayed their backlog within 40 minutes of the broker coming back. Customer alerts did not
fire during the outage. Fjordline Aquaculture and Dunmore Port Authority both contacted
support.

Why it happened

The certificate was renewed by hand once a year, and the calendar reminder belonged to an
engineer who left Saltmarsh Instruments in June. Nothing monitored the expiry date.

Actions

1. Automate certificate rotation for the MQTT broker. Owner: Priya Nair. Due: 30 November
   2026.
2. Alert when any certificate is within 21 days of expiry. Done on 16 September.
3. Tell customers when alerts are not being evaluated, instead of showing stale data.
   Owner: Daniel Okafor. Due: 31 October 2026.
""",
        encoding="utf-8",
    )
    return path


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("samples")
    for written in build_all(target):
        print(written)
