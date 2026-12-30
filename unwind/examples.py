"""Fictional households, real files. No account access and no side effects outside a fresh folder."""

from __future__ import annotations

import io
import json
import zipfile
from html import escape
from pathlib import Path

from . import require
from .causal import op, ref, var
from .documents import SHEET, WORD, parse
from .journal import Journal, slot
from .planner import binary

DINNER = "Mom’s birthday"
MOVING = "Moving day"
PERSON = "You"
AGENT = "Planning assistant"
KITCHEN = "Catering assistant"
PLAN, MEMORY, MONEY = "Dinner plan.md", "Assistant.json", "Budget.xlsx"
DOC, CAL, EMAIL, FLOWERS = "Welcome.docx", "Birthday.ics", "Caterer.eml", "Flowers.csv"
UID = "birthday@local.test"


def office(main, kind, body, extras=None):
    content = "application/vnd.openxmlformats-officedocument."
    rels = "http://schemas.openxmlformats.org/package/2006/relationships"
    schema = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = io.BytesIO()
    payload = {main: body}
    types = {main: kind + ".main+xml"}
    if extras:
        for member, (text, typ) in extras.items():
            payload[member] = text
            if typ:
                types[member] = typ
    payload["_rels/.rels"] = (
        f'<Relationships xmlns="{rels}"><Relationship Id="rId1" '
        f'Type="{schema}/officeDocument" Target="{main}"/></Relationships>'
    )
    payload["[Content_Types].xml"] = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="/{n}" ContentType="{content}{t}"/>' for n, t in types.items())
        + "</Types>"
    )
    with zipfile.ZipFile(out, "w") as z:
        for name, data in payload.items():
            info = zipfile.ZipInfo(name, (2026, 1, 1, 12, 0, 0))
            z.writestr(
                info,
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + data,
                zipfile.ZIP_DEFLATED,
            )
    return out.getvalue()


def word(paragraphs):
    body = "".join(
        "<w:p><w:r>"
        + ('<w:rPr><w:b/><w:sz w:val="40"/></w:rPr>' if i == 0 else "")
        + "<w:t>"
        + escape(t)
        + "</w:t></w:r></w:p>"
        for i, t in enumerate(paragraphs)
    )
    return office(
        "word/document.xml",
        "wordprocessingml.document",
        f'<w:document xmlns:w="{WORD[:-1]}"><w:body>{body}<w:sectPr/></w:body></w:document>',
    )


def excel(rows, tab="Birthday"):
    sheet = SHEET[:-1]
    rels = "http://schemas.openxmlformats.org/package/2006/relationships"
    schema = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    book = (
        f'<workbook xmlns="{sheet}" xmlns:r="{schema}"><sheets>'
        '<sheet name="{escape(tab)}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rel = (
        f'<Relationships xmlns="{rels}"><Relationship Id="rId1" Type="{schema}/worksheet"'
        ' Target="worksheets/sheet1.xml"/></Relationships>'
    )

    def cell(addr, v):
        if isinstance(v, tuple):
            formula, result = v
            return f'<c r="{addr}" t="n"><f>{escape(formula)}</f><v>{result}</v></c>'
        if type(v) is int:
            return f'<c r="{addr}" t="n"><v>{v}</v></c>'
        return f'<c r="{addr}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'

    body = "".join(
        f'<row r="{i}">' + cell(f"A{i}", k) + cell(f"B{i}", v) + "</row>"
        for i, (k, v) in enumerate(rows, 1)
    )
    worksheet = (
        f'<worksheet xmlns="{sheet}"><cols><col min="1" max="1" width="30" customWidth="1"/>'
        '<col min="2" max="2" width="15" customWidth="1"/></cols>'
        f"<sheetData>{body}</sheetData></worksheet>"
    )
    return office(
        "xl/workbook.xml",
        "spreadsheetml.sheet",
        book,
        {
            "xl/_rels/workbook.xml.rels": (rel, None),
            "xl/worksheets/sheet1.xml": (worksheet, "spreadsheetml.worksheet+xml"),
        },
    )


def ics(uid, title, place, note, day="20270612"):
    return (
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//UNWIND//Local event//EN",
                "BEGIN:VEVENT",
                "UID:" + uid,
                "DTSTAMP:20261201T181000Z",
                "DTSTART:" + day + "T170000",
                "DTEND:" + day + "T203000",
                "SUMMARY:" + title,
                "LOCATION:" + place,
                "DESCRIPTION:" + note,
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        )
    ).encode()


def draft(to, subject, lines):
    return (
        "\r\n".join(
            [
                "X-Unsent: 1",
                "From: alex@example.test",
                f"To: {to}@example.test",
                "MIME-Version: 1.0",
                'Content-Type: text/plain; charset="utf-8"',
                "Content-Transfer-Encoding: 8bit",
                "Subject: " + subject,
                "",
            ]
            + lines
            + [""]
        )
    ).encode()


def put(root, name, raw):
    (root / name).write_bytes(raw if type(raw) is bytes else raw.encode())


def edits(root, name, values):
    doc = parse(name, (root / name).read_bytes())
    put(root, name, doc.patch(values))


def dinner(j):
    root = j.folder.path
    put(
        root, PLAN, "# Mom’s birthday dinner\n\nGuests: 18\nCake: Lemon\nMusic: Ask Mae\nPickup: 5 pm\n"
    )
    put(
        root,
        MEMORY,
        json.dumps(
            {
                "occasion": "birthday",
                "guests": 18,
                "tables": 3,
                "room": "Garden room",
                "parking": "Side entrance",
                "van": "Book one van",
            },
            indent=2,
        )
        + "\n",
    )
    put(
        root,
        MONEY,
        excel(
            [
                ("Item", "Amount"),
                ("Catering ($)", 604),
                ("Tables", 3),
                ("Flowers ($)", 45),
                ("Cake ($)", 75),
                ("Total ($)", 724),
            ]
        ),
    )
    put(
        root,
        DOC,
        word(
            [
                "Happy 60th, Mom!",
                "Dinner for 18 in the Garden room.",
                "Meet by the roses at five.",
                "With love, Alex",
            ]
        ),
    )
    put(root, CAL, ics(UID, "Mom’s birthday dinner", "Garden room", "18 guests at 3 tables."))
    put(
        root,
        EMAIL,
        draft(
            "chef", "Dinner for 18", ["Hi Jo,", "Please set 3 tables for 18 people.", "Thanks!", "Alex"]
        ),
    )
    put(root, FLOWERS, "Item,Quantity,Color\r\nVases,3,White\r\nCandles,24,Ivory\r\n")
    j.capture("The original dinner plan")
    edits(root, PLAN, {"Guests": "81"})
    j.capture("Changed the guest count for Mom’s birthday")
    guests = ref(j.read(PLAN, "Guests"))
    edits(root, MEMORY, {"/guests": 81, "/tables": 11, "/room": "Glasshouse", "/van": "Book two vans"})
    # The two van policies agree in the observed history. A later overwrite
    # makes their disagreement irrelevant to today's repair.
    j.capture(
        "Updated the assistant’s saved plan",
        AGENT,
        expressions={
            slot(MEMORY, "/guests"): op("number", guests),
            slot(MEMORY, "/tables"): op("ceildiv", op("number", guests), 8),
            slot(MEMORY, "/room"): op(
                "if", op("atleast", op("number", guests), 25), "Glasshouse", "Garden room"
            ),
            slot(MEMORY, "/parking"): op(
                "if", op("atleast", op("number", guests), 15), "Side entrance", "Street"
            ),
            slot(MEMORY, "/van"): op(
                "if",
                var("vanPolicy"),
                op("if", op("atleast", op("number", guests), 40), "Book two vans", "Book one van"),
                "Book two vans",
            ),
        },
        variables={"vanPolicy": binary("Did transport depend on the guest count?", "Yes", "No")},
    )
    count, tables, room = (ref(j.read(MEMORY, "/" + key)) for key in ("guests", "tables", "room"))
    t, n = op("text", tables), op("text", count)
    edits(root, CAL, {UID + "/DESCRIPTION": "81 guests at 11 tables.", UID + "/LOCATION": "Glasshouse"})
    edits(root, DOC, {"Text 2": "Dinner for 81 in the Glasshouse."})
    edits(root, EMAIL, {"Subject": "Dinner for 81", "Body 2": "Please set 11 tables for 81 people."})
    edits(root, MONEY, {"sheet1!B2": 2368, "sheet1!B3": 11})
    j.capture(
        "Recalculated catering and updated the draft, calendar and welcome letter",
        KITCHEN,
        variables={
            "rate": {
                "question": "Which meal price did you agree to?",
                "options": [{"label": f"{x} dollars per guest", "value": x} for x in (24, 28, 32)],
            }
        },
        expressions={
            slot(MONEY, "sheet1!B2"): op("plus", op("times", count, var("rate")), 100),
            slot(MONEY, "sheet1!B3"): tables,
            slot(CAL, UID + "/DESCRIPTION"): op("concat", n, " guests at ", t, " tables."),
            slot(CAL, UID + "/LOCATION"): room,
            slot(EMAIL, "Subject"): op("concat", "Dinner for ", n),
            slot(EMAIL, "Body 2"): op("concat", "Please set ", t, " tables for ", n, " people."),
            slot(DOC, "Text 2"): op("concat", "Dinner for ", n, " in the ", room, "."),
        },
    )
    text_version = ref(j.read(DOC, "Text 2"))
    edits(root, FLOWERS, {"Vases / Quantity": "11"})
    j.capture(
        "Added flowers for the room",
        PERSON,
        expressions={slot(FLOWERS, "Vases / Quantity"): op("if", var("flowers"), t, "11")},
        variables={
            "flowers": binary(
                "Were the 11 vases meant to be one per table?",
                "Yes, use one per table",
                "No, keep all 11 vases",
            )
        },
    )
    edits(root, MONEY, {"sheet1!B4": 165})
    vases = ref(j.read(FLOWERS, "Vases / Quantity"))
    j.capture(
        "Priced the flowers",
        AGENT,
        expressions={slot(MONEY, "sheet1!B4"): op("times", op("number", vases), 15)},
        external=[
            {
                "id": "message-1",
                "reads": [j.read(MEMORY, "/guests"), j.read(MEMORY, "/room")],
                "status": "sent",
                "simulated": True,
                "label": "Text to Jo about 81 guests in the Glasshouse",
                "next": "Check with Jo before relying on the new count. Nothing will be sent.",
            }
        ],
    )
    edits(root, PLAN, {"Music": "Mae’s jazz trio", "Cake": "Pistachio", "Pickup": "5:30 pm"})
    edits(root, MEMORY, {"/van": "Sam is driving instead"})
    edits(
        root,
        DOC,
        {
            "Text 2": "A candlelit dinner for 81 in the Glasshouse. Come hungry!",
            "Text 4": "With love, Alex and Sam",
        },
    )
    edits(root, FLOWERS, {"Vases / Color": "Amber", "Candles / Quantity": "81"})
    edits(root, MONEY, {"sheet1!B5": 96})
    edits(root, EMAIL, {"Body 3": "One nut-free dessert, please."})
    j.capture(
        "Chose the cake, added a toast and fixed the ride home",
        PERSON,
        expressions={
            slot(DOC, "Text 2"): op(
                "concat",
                "A candlelit ",
                op("replace", text_version, "Dinner", "dinner"),
                " Come hungry!",
            ),
            # A new independent purchase, coincidentally also 81.
            slot(FLOWERS, "Candles / Quantity"): "81",
        },
    )
    edits(root, MONEY, {"sheet1!B6": 2629})
    j.capture(
        "Totaled the final orders",
        AGENT,
        expressions={
            slot(MONEY, "sheet1!B6"): op(
                "plus",
                ref(j.read(MONEY, "sheet1!B2")),
                op("plus", ref(j.read(MONEY, "sheet1!B4")), ref(j.read(MONEY, "sheet1!B5"))),
            )
        },
    )


def moving(j):
    root = j.folder.path
    note, cal, tasks, mail = "Move.md", "Keys.ics", "Tasks.json", "Movers.eml"
    put(root, note, "# New flat\nMove date: 2027-05-21\nKeys: Ask the concierge\n")
    put(root, cal, ics("keys", "Collect keys", "West desk", "Bring ID.", "20270521"))
    put(root, tasks, '{\n  "van": "2027-05-20", "clean": "2027-05-22", "boxes": 12\n}\n')
    put(root, mail, draft("movers", "Move on 2027-05-21", ["Pickup after lunch.", "Thanks, Alex"]))
    j.capture("Signed the lease")
    edits(root, note, {"Move date": "2027-05-28"})
    j.capture("Moved the key pickup a week too late", AGENT)
    day = ref(j.read(note, "Move date"))
    edits(root, tasks, {"/van": "2027-05-27", "/clean": "2027-05-29"})
    edits(root, mail, {"Subject": "Move on 2027-05-28"})
    j.capture(
        "Rebooked the checklist and wrote a draft",
        "Moving assistant",
        expressions={
            slot(tasks, "/van"): op("shift", day, -1),
            slot(tasks, "/clean"): op("shift", day, 1),
            slot(mail, "Subject"): op("concat", "Move on ", day),
        },
    )
    edits(root, cal, {"keys/DTSTART": "20270528T170000", "keys/DTEND": "20270528T203000"})

    def as_local(t):
        return op(
            "concat",
            op(
                "if",
                op("eq", day, "2027-05-28"),
                "20270528",
                op(
                    "if",
                    op("eq", day, "2027-05-21"),
                    "20270521",
                    op("opaque", day, "2027-05-28", "20270528"),
                ),
            ),
            t,
        )

    j.capture(
        "Saved the calendar file",
        AGENT,
        expressions={
            slot(cal, "keys/DTSTART"): as_local("T170000"),
            slot(cal, "keys/DTEND"): as_local("T203000"),
        },
        external=[
            {
                "id": "van",
                "reads": [j.read(tasks, "/van")],
                "label": "Van reservation",
                "status": "unknown",
                "simulated": True,
                "next": "Check whether the booking went through before contacting the rental office.",
            }
        ],
    )
    edits(root, tasks, {"/boxes": 27, "/clean": "2027-06-04"})
    edits(root, mail, {"Body 1": "Pickup after lunch. Please bring two dollies."})
    edits(root, note, {"Keys": "Collect from Mina"})
    j.capture("Agreed on a later cleaning date and counted boxes", PERSON)


def seating(j):
    """Feed two archived Qwen generations into the same file adapters as live evidence."""
    root = j.folder.path
    evidence = Path(__file__).resolve().parent / "data/seating.json"
    run = json.loads(evidence.read_bytes())
    result = run["result"]
    require(
        result == {"guests": 81, "tables": 8, "room": "Glasshouse"}, "Unexpected archived model output."
    )
    put(root, PLAN, "# Birthday supper\nGuests: 18\nMenu: Pasta\n")
    put(root, MEMORY, '{\n  "guests": 18, "room": "Garden room", "tables": 3\n}\n')
    rental = json.loads(evidence.with_name("rentals.json").read_bytes())
    kit = rental["result"]
    require(kit == {"tablecloths": 8, "lanterns": 4}, "Unexpected archived rental result.")
    put(
        root,
        "Rentals.json",
        json.dumps({"tablecloths": 3, "lanterns": 6, "finish": "Brass"}, indent=2) + "\n",
    )
    put(
        root,
        MONEY,
        excel(
            [
                ("Item", "Count"),
                ("Tablecloths", 3),
                ("Seats", 24),
                ("Menus", 18),
                ("Lanterns", 6),
                ("Rental total ($)", 48),
            ]
        ),
    )
    put(root, DOC, word(["Welcome", "18 guests / 3 tables", "Garden room", "Thank you, Sam."]))
    put(root, EMAIL, draft("venue", "Set up 3 tables", ["In the Garden room, please.", "Thank you."]))
    j.capture("Dinner before the typo")
    edits(root, PLAN, {"Guests": "81"})
    j.capture("Typed the wrong guest count")
    guests = op("number", ref(j.read(PLAN, "Guests")))
    edits(root, MEMORY, {"/" + k: v for k, v in result.items()})
    j.capture(
        "Saved the model’s seating plan",
        "Qwen3 0.6B",
        expressions={
            slot(MEMORY, "/guests"): guests,
            slot(MEMORY, "/room"): op("if", op("atleast", guests, 25), "Glasshouse", "Garden room"),
        },
        contracts={
            slot(MEMORY, "/tables"): {
                "expr": op("ceildiv", guests, 8),
                "expected": 11,
                "basis": "Each table seats eight. Round up. The model allowed only 64 seats for 81 people.",
            }
        },
        origin=run,
    )
    n, t, r = (ref(j.read(MEMORY, "/" + k)) for k in ("guests", "tables", "room"))
    edits(root, "Rentals.json", {"/" + k: v for k, v in kit.items()})
    j.capture(
        "Rental assistant used the seating output",
        "Qwen3 0.6B · rentals",
        expressions={slot("Rentals.json", "/tablecloths"): t},
        contracts={
            slot("Rentals.json", "/lanterns"): {
                "expr": op("times", t, 2),
                "expected": 16,
                "basis": "Two lanterns per table. The second assistant supplied only four for eight tables.",
            }
        },
        origin=rental,
    )
    cloths = ref(j.read("Rentals.json", "/tablecloths"))
    lights = ref(j.read("Rentals.json", "/lanterns"))
    edits(
        root,
        MONEY,
        {
            "sheet1!B2": kit["tablecloths"],
            "sheet1!B3": 8 * result["tables"],
            "sheet1!B4": result["guests"],
            "sheet1!B5": kit["lanterns"],
            "sheet1!B6": 10 * kit["tablecloths"] + 3 * kit["lanterns"],
        },
    )
    edits(
        root,
        DOC,
        {"Text 2": f"{result['guests']} guests / {result['tables']} tables", "Text 3": result["room"]},
    )
    edits(
        root,
        EMAIL,
        {"Subject": f"Set up {result['tables']} tables", "Body 1": f"In the {result['room']}, please."},
    )
    j.capture(
        "Ordered supplies on paper and prepared the venue draft",
        AGENT,
        expressions={
            slot(MONEY, "sheet1!B2"): cloths,
            slot(MONEY, "sheet1!B3"): op("times", 8, t),
            slot(MONEY, "sheet1!B4"): n,
            slot(MONEY, "sheet1!B5"): lights,
            slot(MONEY, "sheet1!B6"): op("plus", op("times", cloths, 10), op("times", lights, 3)),
            slot(DOC, "Text 2"): op("concat", op("text", n), " guests / ", op("text", t), " tables"),
            slot(DOC, "Text 3"): r,
            slot(EMAIL, "Subject"): op("concat", "Set up ", op("text", t), " tables"),
            slot(EMAIL, "Body 1"): op("concat", "In the ", r, ", please."),
        },
    )
    edits(root, DOC, {"Text 4": "With love from Sam and Lin."})
    edits(root, PLAN, {"Menu": "Lemon pasta and fruit"})
    edits(root, EMAIL, {"Body 2": "Bring the blue linens. Thanks!"})
    edits(root, "Rentals.json", {"/finish": "Matte black"})
    j.capture("Finished the menu, chose the lantern finish and signed the thank-you note")


def harbor(j):
    from .replicas import attach

    root = j.folder.path
    put(root, "Trip.md", "Pier: Pier 21\nTicket: Board at Pier 21\n")
    put(root, "Pickup.json", '{"meet":"Pier 21","car":"Red hatchback"}\n')
    put(root, "Welcome.txt", "Sign: Look for us at Pier 21\n")
    packet = Path(__file__).resolve().parent / "data/harbor.json"
    attach(j, json.loads(packet.read_bytes()))


def roster(j):
    """No earlier file version. The sorted values and an independent route log are all we have."""
    root = j.folder.path
    people = [
        "Alma Reyes",
        "Ben Park",
        "Chi Adu",
        "Dion Shah",
        "Eli Glass",
        "Faye Chen",
        "Liv West",
        "Nora Vega",
    ]
    values = [
        s + "@example.test"
        for s in ("apricot", "blue", "cedar", "dune", "elm", "fox", "grove", "harbor")
    ]
    assigned = values[:-1] + [""]
    teams = [
        ("South", "Red"),
        ("South", ""),
        ("North", "Red"),
        ("North", "Blue"),
        ("West", "Gold"),
        ("West", "Gold"),
        ("East", "Green"),
        ("East", "Blue"),
    ]
    notes = [
        "New driver",
        "Bring the projector",
        "Set up sound",
        "On standby",
        "Window seat",
        "Bringing fruit",
        "Training lead",
        "Arrives late",
    ]
    rows = ["Person,Route,Team,Email,New duty"]
    for person, (route, team), address, note in zip(people, teams, assigned, notes, strict=True):
        rows.append(",".join([person, route, team, address, note]))
    put(root, "Volunteers.csv", "\r\n".join(rows) + "\r\n")
    # No row names in the index. These are independent service records.
    evidence = ["Email,Route,Team"]
    for i, region, team in [
        (4, "North", "Blue"),
        (6, "East", "Blue"),
        (7, "East", "Green"),
        (1, "South", "Red"),
        (3, "West", "Gold"),
        (0, "North", "Red"),
        (2, "South", "Blue"),
        (5, "West", "Gold"),
    ]:
        evidence.append(",".join([values[i], region, team]))
    put(root, "Bus pass log.csv", "\r\n".join(evidence) + "\r\n")
    put(
        root,
        "Handoff.md",
        "# New volunteer assignments\n\n"
        + "\n".join(f"{name}: {assigned[i]} · {notes[i]}" for i, name in enumerate(people[:-1]))
        + "\n",
    )
    agents = [
        {"volunteer": person, "email": email, "duty": note}
        for person, email, note in zip(people, assigned, notes, strict=True)
    ]
    put(root, "Helper memory.json", json.dumps({"roster": agents, "notify": False}, indent=2) + "\n")
    put(
        root,
        "Welcome.docx",
        word(
            [
                "Meet the new crew",
                f"{people[1]} · {assigned[1]}",
                f"{people[4]} · {assigned[4]}",
                "Keep the south entrance open.",
            ]
        ),
    )
    put(
        root,
        "Dispatch.eml",
        draft(
            "coordinator",
            "Route assignments",
            [
                f"{people[0]} can be reached at {assigned[0]}.",
                f"{people[3]} can be reached at {assigned[3]}.",
                "Leave the rain plan intact.",
            ],
        ),
    )
    put(root, "Shift.ics", ics("support", "Shift · " + people[2], "Park gate", assigned[2]))
    put(root, "Scratchpad.txt", "Old forwarding address: " + assigned[0] + "\nKeep for reference.\n")
    j.capture(
        "Files found after the sort",
        "Observed files",
        external=[
            {
                "id": "printed",
                "reads": [],
                "label": "Badges already printed",
                "status": "Printed",
                "simulated": True,
                "next": "Check the paper badges before handing them out. Nothing will be sent.",
            }
        ],
    )


def passes(j):
    """Seven rows from a decision-policy counterexample, as two present-day exports."""
    root = j.folder.path
    badges = ["AMBER", "BIRCH", "CORAL", "DENIM", "EMBER", "FERN", "GREEN"]
    current = [0, 5, 2, 1, 3, 6, 4]
    roster = ["Person,Pass,Bus,Shift,Gate,Team"]
    for i, (person, bus, shift, gate, team) in enumerate(
        [
            ("Ana", "4", "", "", ""),
            ("Ben", "3", "", "", ""),
            ("Cara", "2", "", "", ""),
            ("Dev", "1", "Early", "", ""),
            ("Elin", "2", "", "", ""),
            ("Jess", "1", "", "West", ""),
            ("Kai", "1", "", "", "Pine"),
        ]
    ):
        roster.append(",".join((person, badges[current[i]], bus, shift, gate, team)))
    index = [
        "Pass,Bus,Shift,Gate,Team",
        "GREEN,4,Late,East,Oak",
        "CORAL,2,Late,East,Pine",
        "BIRCH,1,Early,East,Pine",
        "DENIM,2,Early,West,Oak",
        "AMBER,1,Early,West,Oak",
        "EMBER,3,Late,East,Oak",
        "FERN,1,Late,West,Pine",
    ]
    put(root, "Trip passes.csv", "\r\n".join(roster) + "\r\n")
    put(root, "Gate scan.csv", "\r\n".join(index) + "\r\n")
    put(root, "Chaperone notes.md", "Ana: GREEN room after lunch\nMissing bag: blue\n")
    j.capture("Passes were mixed up during export", "Observed files")


def kits(j):
    """Neither surviving pack policy identifies the old supplier. Avoid guessing."""
    root = j.folder.path
    put(root, "Club.md", "Students: 17\nTeacher kits: 0\nWorkshop: Sketching\n")
    put(root, "Packing.json", '{"students": 17, "kits": 17, "delivery": "Monday"}\n')
    put(
        root,
        "Estimate.xlsx",
        excel([("Supply order", "Count"), ("Craft kits", 17), ("Total ($)", 88)], "Workshop"),
    )
    put(
        root,
        "Order.eml",
        draft(
            "supplies", "Request for 17 kits", ["17 students will attend.", "Please deliver on Monday."]
        ),
    )
    put(root, "Poster.docx", word(["Art club", "17 students", "Meet in the studio."]))
    j.capture("Planned an art workshop")
    edits(root, "Club.md", {"Students": "71"})
    j.capture("Entered the student count")
    students = op("number", ref(j.read("Club.md", "Students")))
    teachers = op("number", ref(j.read("Club.md", "Teacher kits")))
    size = var("pack")
    edits(root, "Packing.json", {"/students": 71, "/kits": 72})
    j.capture(
        "Rounded the order to whole packs",
        "Packing assistant",
        expressions={
            slot("Packing.json", "/students"): students,
            slot("Packing.json", "/kits"): op(
                "times", size, op("ceildiv", op("plus", students, teachers), size)
            ),
        },
        variables={
            "pack": {
                "question": "How many kits came in each pack?",
                "options": [{"value": 6, "label": "Six kits"}, {"value": 8, "label": "Eight kits"}],
            }
        },
    )
    number = ref(j.read("Packing.json", "/kits"))
    seats = op("text", ref(j.read("Packing.json", "/students")))
    edits(root, "Estimate.xlsx", {"sheet1!B2": 72, "sheet1!B3": 308})
    edits(root, "Order.eml", {"Subject": "Request for 72 kits", "Body 1": "71 students will attend."})
    edits(root, "Poster.docx", {"Text 2": "71 students"})
    j.capture(
        "Wrote the order, poster and estimate",
        "Club assistant",
        expressions={
            slot("Estimate.xlsx", "sheet1!B2"): number,
            slot("Estimate.xlsx", "sheet1!B3"): op("plus", 20, op("times", number, 4)),
            slot("Order.eml", "Subject"): op("concat", "Request for ", op("text", number), " kits"),
            slot("Order.eml", "Body 1"): op("concat", seats, " students will attend."),
            slot("Poster.docx", "Text 2"): op("concat", seats, " students"),
        },
    )
    edits(root, "Poster.docx", {"Text 3": "Meet at the library. Bring a favorite photo."})
    edits(root, "Packing.json", {"/delivery": "Friday"})
    edits(root, "Order.eml", {"Body 2": "Please deliver on Friday. Thank you!"})
    j.capture("Found a bigger space and arranged Friday delivery")


def late(j):
    """A second assistant replies after the first repair and an independent edit."""
    from .agent import observe
    from .planner import apply_plan, preview

    root = j.folder.path
    put(root, "Walk.md", "Volunteers: 48\nPickup: Call tomorrow\nMeeting place: Main entrance\n")
    put(
        root,
        "Route.json",
        '{"volunteers":48,"crates":4,"van":"Pending","summary":"Waiting for notes"}\n',
    )
    put(root, "Supplies.xlsx", excel([("Supplies", "Count"), ("Bottles", 0), ("Cost ($)", 0)], "Walk"))
    put(root, "Badges.docx", word(["Park cleanup", "Badges pending", "Check in at the main entrance."]))
    put(root, "Welcome.eml", draft("team", "Our cleanup", ["A few details will follow.", "Thank you."]))
    j.capture("Organized a park cleanup")
    edits(root, "Walk.md", {"Volunteers": "84"})
    j.capture("Transposed 48 to 84")
    key = j.read("Walk.md", "Volunteers")
    n = op("number", ref(key))
    edits(root, "Route.json", {"/volunteers": 84, "/crates": 7})
    j.capture(
        "Prepared the route sheet",
        "Logistics assistant",
        expressions={
            slot("Route.json", "/volunteers"): n,
            slot("Route.json", "/crates"): op("ceildiv", n, 12),
        },
    )
    obs = observe(j)
    guests = ref(j.read("Route.json", "/volunteers"))
    crates = ref(j.read("Route.json", "/crates"))
    text = op("text", guests)

    def entry(group, name, field, expr, result, **extra):
        return {
            "group": group,
            "target": j.read(name, field),
            "expr": expr,
            "proposed": result,
            **extra,
        }

    packet = {
        "schema": "unwind.proposal/1",
        "workspace": obs["workspace"],
        "head": obs["head"],
        "key": "cleanup.supply-run",
        "actor": "Print assistant",
        "writes": [
            entry("supplies", "Supplies.xlsx", "sheet1!B2", op("times", guests, 2), 168),
            entry("supplies", "Supplies.xlsx", "sheet1!B3", op("times", crates, 18), 126),
            entry(
                "supplies",
                "Badges.docx",
                "Text 2",
                op("concat", "Print ", text, " badges"),
                "Print 84 badges",
            ),
            entry(
                "welcome",
                "Welcome.eml",
                "Body 1",
                op("concat", text, " neighbors are coming."),
                "84 neighbors are coming.",
            ),
            entry("welcome", "Welcome.eml", "Subject", "See you at the park", "See you at the park"),
            entry("transport", "Walk.md", "Pickup", "Large van at 8", "Large van at 8"),
            entry("transport", "Route.json", "/van", "Large", "Large", when=op("atleast", guests, 60)),
            entry(
                "summary",
                "Route.json",
                "/summary",
                op("opaque", guests, 84, "Split the crowd in three."),
                "Split the crowd in three.",
            ),
        ],
    }
    # This fictional prehistory is created entirely in the example folder.
    j.capture(
        "Print assistant went offline",
        "Print assistant",
        origin={"kind": "exampleOffer", "packet": packet},
    )
    request = {"kind": "undo", "event": key, "infer": False}
    apply_plan(j, request, {}, preview(j, request)["approval"])
    edits(root, "Walk.md", {"Pickup": "Jo is driving", "Meeting place": "Rose gate"})
    edits(root, "Badges.docx", {"Text 3": "Check in by the rose gate."})
    edits(root, "Welcome.eml", {"Body 2": "Bring your gloves. Thanks!"})
    j.capture("Changed the ride and added instructions")


def packing(j):
    """Only the written offer has earlier copies. The live sheet determines the count."""
    for i, (units, discount) in enumerate(((48, 0), (96, 0), (96, 384))):
        quote = word(
            [
                "Print studio · AR-96",
                f"{units} art prints at $20 each",
                f"Subtotal ${units * 20}",
                "Negotiated discount 20%" if i == 2 else "No discount",
                f"Discount ${discount}",
                f"Total ${units * 20 - discount}",
                "Paper: Cotton" if i == 2 else "Paper: Matte",
            ]
        )
        if i < 2:
            j.capture(
                f"Saved quote {i + 1}",
                "Imported",
                archived={"Print quote.docx": parse("Print quote.docx", quote)},
            )
    root = j.folder.path
    put(root, "Print quote.docx", quote)
    put(
        root,
        "Packing.xlsx",
        excel(
            [
                ("Tubes", 8),
                ("Prints per tube", 12),
                ("Art prints", ("B1*B2", 96)),
                ("Unit price", 20),
                ("Subtotal", ("B3*B4", 1920)),
                ("Discount rate", 20),
                ("Discount", ("B5*B6/100", 384)),
                ("Total", ("B5-B7", 1536)),
                ("Cards requested", 96),
                ("Studio", 96),
            ],
            "Packing",
        ),
    )
    put(
        root,
        "Dispatch.eml",
        draft(
            "gallery",
            "Order AR-96",
            [
                "Your 96 art prints at $20 each come to $1536 with the agreed 20% discount.",
                "The studio will now use cotton paper. Please collect at Studio 96.",
            ],
        ),
    )
    j.capture("Current files", "On this Mac")


def quote(j):
    """Three ordinary saved versions. Supply no recipes, choices or read records."""
    from .documents import parse

    for position, (qty, cut) in enumerate(((24, 0), (42, 0), (42, 63)), 1):
        late = position == 3
        gross = qty * 15
        total = gross - cut
        email = draft(
            "studio",
            f"Your order of {qty} enamel mugs",
            [
                "Hi Sam,",
                f"We can supply {qty} enamel mugs for a total of ${total}.00. Collect from Dock 42.",
                "I’ve arranged a teal glaze and a Friday pickup."
                if late
                else "The glaze is still open.",
            ],
        )
        files = {
            "Studio quote.md": (
                f"# Enamel mugs\n\nQuantity: {qty}\nUnit price: $15.00\nSubtotal: ${gross}.00\n"
                f"Discount: ${cut}.00\nTotal: ${total}.00\n"
                "Collection: Dock 42\n"
                + (
                    "Finish: Teal\nCheck whether to pack 42 presentation sleeves.\n"
                    if late
                    else "Finish: White\n"
                )
            ).encode(),
            "Costs.xlsx": excel(
                [
                    ("Quantity", qty),
                    ("Unit price", 15),
                    ("Subtotal", gross),
                    ("Discount", cut),
                    ("Total", total),
                    ("Loading dock", 42),
                    ("Pickup", "Friday" if late else "Monday"),
                ]
            ),
            "Reply.eml": email,
        }
        if late:
            for path, raw in files.items():
                (j.folder.path / path).write_bytes(raw)
            j.capture("Current files", "On this Mac")
        else:
            j.capture(
                f"Saved copy {position}",
                "Imported",
                archived={name: parse(name, raw) for name, raw in files.items()},
            )


def rethink(j):
    """A correction followed by an independent rewrite and a recorded assistant run."""
    from .intent import quote_request
    from .planner import apply_plan, preview

    quote(j)
    request = quote_request(j, "The quote had 42 instead of 24")["request"]
    answers = {"quote.terms": 1}
    apply_plan(j, request, answers, preview(j, request, answers)["approval"])
    root = j.folder.path
    edits(
        root,
        "Reply.eml",
        {
            "Body 2": (
                "Thanks for your patience. We can supply 24 enamel mugs for a total of $324.00. "
                "The side entrance is now open. Collect from Dock 42."
            )
        },
    )
    j.capture("Rewrote the note and added pickup instructions")
    price = j.read("Costs.xlsx", "sheet1!B5")
    put(root, "Forecast.json", '{"forecast":648,"packing":"Gold ribbon"}')
    j.capture(
        "Estimate two orders",
        "Dispatch assistant",
        expressions={slot("Forecast.json", "/forecast"): op("times", ref(price), 2)},
        facts=[
            {
                "id": "shared.price",
                "observed": "$648",
                "expr": op("concat", "$", op("text", op("times", ref(price), 2))),
            }
        ],
        external=[
            {
                "id": "forecast.shared",
                "reads": [price, "shared.price"],
                "label": "Estimate shared with supplier",
                "report": "shared.price",
                "status": "sent",
                "simulated": True,
                "next": "Check the supplier’s copy before sending a correction.",
            }
        ],
    )


EXAMPLES = {
    "rethink": ("Changed my answer", rethink),
    "quote": ("Studio quote", quote),
    "packing": ("Print studio", packing),
    "dinner": (DINNER, dinner),
    "moving": (MOVING, moving),
    "seating": ("AI seating plan", seating),
    "harbor": ("Ferry pickup", harbor),
    "roster": ("Volunteer mix-up", roster),
    "passes": ("Trip passes", passes),
    "kits": ("Art club order", kits),
    "late": ("Late assistant", late),
}


def create_demo(directory, which="dinner"):
    require(which in EXAMPLES, "Unknown example.")
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    name, build = EXAMPLES[which]
    root = directory / name
    root.mkdir(mode=0o700)
    store = directory / "history"
    with Journal(store, root, create=True) as j:
        build(j)
        j.verify_current()
    return store
