"""Synthetic English documents for the OCR bench (OCR 1.3.0).

All names, companies, amounts and references are invented.  The blocks are those of corpus_content.py.
"""

DOC_EA = {
    "name": "EA_policy",
    "font": "carlito", "size_pt": 11, "line": 1.15, "after_pt": 8, "list_after_pt": 0,
    "hyphenate": False, "bullet": "•",
    "footer": {"left": "Northfield Advisory Ltd. – Internal use only", "right": "Page {n} of {total}"},
    "blocks": [
        ("title", "Internal Policy No. 2026-04"),
        ("subtitle", "Use of digital tools and protection of personal data"),
        ("meta", "Issued by: Executive Office, Northfield Advisory Ltd."),
        ("meta", "Effective date: April 1st, 2026"),
        ("meta", "Reference: EO/2026/04-GDPR"),
        ("h1", "1. Purpose and scope"),
        ("p", "This policy sets out the rules for using the digital tools that Northfield Advisory Ltd. (the "
              "“Company”) makes available to its staff. It applies to all employees, including interns, "
              "outside contractors and members of the Board, wherever they happen to be working."),
        ("p", "It supplements the Staff Handbook of 12 January 2024 and the Information Security Policy "
              "(version 3.2). If there is any inconsistency, the Data Protection Act and the GDPR prevail."),
        ("h1", "2. General principles"),
        ("p", "Each employee is responsible for how he or she uses the Company's equipment. In particular, "
              "everyone must:"),
        ("bullet", "keep passwords secret and never share them with a third party;"),
        ("bullet", "lock the screen when leaving the desk, even for a few minutes;"),
        ("bullet", "report any incident to the IT Help Desk without delay (ext. 4410);"),
        ("bullet", "not install any software that hasn't been approved by the security officer."),
        ("p", "Occasional private use is tolerated as long as it is reasonable and doesn't affect the "
              "quality of the work. It must never put the network or the clients' files at risk, e.g. by "
              "opening unknown attachments."),
        ("h1", "3. Email"),
        ("h2", "3.1 Sending confidential documents"),
        ("p", "Documents marked “Confidential” or “Strictly confidential” may only be sent outside the "
              "Company in encrypted form. The password must be given through another channel, i.e. by text "
              "message or over the phone, and never in the same email."),
        ("h2", "3.2 Keeping messages"),
        ("p", "Messages about an engagement are filed in the client's folder within 30 days of receipt. The "
              "statutory retention period is ten years (see Sec. 14 of the Handbook)."),
        ("page",),
        ("h1", "4. Working from home and mobile devices"),
        ("p", "Staff may work from home up to two days a week, with the written agreement of their line "
              "manager. They must use the laptop supplied by the Company and connect to the internal "
              "network through the VPN."),
        ("p", "The following conditions must be met:"),
        ("item", "(a)", "the workspace is in a room that can be closed, out of sight of visitors;"),
        ("item", "(b)", "printed documents are destroyed with a cross-cut shredder;"),
        ("item", "(c)", "no client data is saved on a personal device or an up-to-date home backup."),
        ("p", "A flat-rate allowance of £45.00 a month covers electricity and internet costs. It is "
              "reviewed every year by Human Resources."),
        ("h1", "5. Responsibilities"),
        ("p", "Mr. Lawrence Duffield, Chief Information Security Officer, oversees the implementation of "
              "this policy. Ms. Karen Whitlock-Burns, Data Protection Officer, answers questions about the "
              "processing of personal data and keeps the register of processing activities. Dr. J. R. "
              "O'Brien acts as their deputy."),
        ("p", "Serious breaches may lead to a warning or even to dismissal. The damage caused by the "
              "incident of November 3, 2025, estimated at £18,750.00, shows how much these rules matter."),
        ("h1", "6. Entry into force"),
        ("p", "This policy was approved by the Management Committee on 17 March 2026. It comes into force "
              "on 1 April 2026 and replaces Policy No. 2021-11 of 8 September 2021."),
        ("sign", "Bristol, 18 March 2026 — Peter A. Rochford, Managing Director"),
    ],
}

DOC_EB = {
    "name": "EB_minutes",
    "font": "liberation_serif", "size_pt": 11, "line": 1.2, "after_pt": 6, "list_after_pt": 2,
    "hyphenate": "auto", "bullet": "–",
    "footer": {"left": "Minutes of the Management Committee, March 2026", "center_below": "- {n} -"},
    "blocks": [
        ("title", "Minutes of the Management Committee Meeting"),
        ("meta", "Date: Thursday, March 12, 2026, from 2:00 p.m. to 4:45 p.m."),
        ("meta", "Place: Lakeside Room, 21 Station Avenue, Burlington"),
        ("meta", "Present: Mr. Peter Rochford (chair), Mrs. Nathalie Gerber, Mr. Ian Baumgartner, "
                 "Ms. Sophie Kellin (minutes)"),
        ("meta", "Apologies: Mr. Terry Pythian"),
        ("h1", "1. Approval of the agenda and of the previous minutes"),
        ("p", "The agenda was approved without modification. The minutes of the meeting held on February "
              "13, 2026 were unanimously accepted, subject to one correction under item 4: the training "
              "budget amounts to $96,000.00 and not to $69,000.00 as mistakenly stated."),
        ("h1", "2. Fourth-quarter results"),
        ("p", "Mrs. Gerber presented the results for the fourth quarter of 2025. Revenue reached $4.82 "
              "million, up 6.4% on the previous year. Personnel expenses remained under control; the "
              "operating margin came to 11.2%. The table below summarizes the principal items, which "
              "were reviewed by an independent accounting firm."),
        ("table", [
            ["Item", "2024 (USD)", "2025 (USD)", "Change"],
            ["Revenue", "4,530,000", "4,820,000", "+6.4%"],
            ["Personnel expenses", "2,910,500", "3,024,800", "+3.9%"],
            ["Rent and maintenance", "412,300", "405,900", "-1.6%"],
            ["Information technology", "268,750", "301,200", "+12.1%"],
            ["Operating income", "498,450", "540,100", "+8.4%"],
        ], [0.40, 0.21, 0.21, 0.18]),
        ("p", "Mr. Baumgartner asked why the technology costs had risen so sharply. Mrs. Gerber explained "
              "that the increase was largely attributable to the replacement of forty-two workstations and "
              "to the well-known shortage of memory modules. I note for the record that the Committee "
              "considered this explanation satisfactory."),
        ("h1", "3. Decisions"),
        ("bullet", "The proposal to extend the maintenance agreement with Hollis & Grant, Inc. until the "
                   "31st of December 2027 was accepted by three votes to one."),
        ("bullet", "Recruitment of a part-time administrative assistant was postponed; a decision-making "
                   "paper will be circulated before the end of the month."),
        ("bullet", "The Committee's follow-up of customer complaints will be carried out quarterly."),
        ("page",),
        ("h1", "4. Update on current projects"),
        ("cols", [
            ("h2", "Document archiving"),
            ("p", "The digitization of paper archives is progressing satisfactorily. Approximately 14,300 "
                  "files have already been processed, i.e. 62% of the total. The remaining boxes, stored in "
                  "the basement, will be transferred to an outside contractor in June. The confidentiality "
                  "undertakings were signed on March 2nd."),
            ("p", "Unfortunately, the quality of several photocopies from the 1990s makes automatic "
                  "recognition difficult. Those documents will be checked by hand."),
            ("h2", "New website"),
            ("p", "The preliminary version of the website is available to the project group. Navigation has "
                  "been simplified and the accessibility recommendations have been followed. Comments "
                  "should be sent to web@northfield-example.com no later than March 27."),
            ("h2", "Employee survey"),
            ("p", "The participation rate reached 78%, a considerable improvement on 2024. Employees "
                  "particularly appreciate the flexibility of working hours; they don't always feel "
                  "sufficiently informed about strategic decisions, however. It's a point that we'll "
                  "discuss at the next quarterly meeting."),
        ]),
        ("h1", "5. Any other business"),
        ("p", "Ms. Kellin reminded the participants that expense claims must be submitted before the 5th of "
              "each month. There being no further questions, the chair closed the meeting at 4:45 p.m. The "
              "next meeting will take place on Thursday, April 16, 2026 at 2 p.m."),
        ("sign", "Minutes taken by: Sophie Kellin"),
    ],
}

DOC_EC = {
    "name": "EC_letter",
    "font": "liberation_sans", "size_pt": 10.5, "line": 1.25, "after_pt": 9, "list_after_pt": 2,
    "hyphenate": False, "bullet": "-", "justify": False,
    "footer": {"right": "{n}/{total}"},
    "header": {"center_from2": "Hargreaves & Moyle LLP – Our ref. HM/26-0317"},
    "blocks": [
        ("meta", "Hargreaves & Moyle LLP"),
        ("meta", "Solicitors"),
        ("meta", "14 Quay Street"),
        ("meta", "Bristol BS1 4XT"),
        ("vspace", 20),
        ("addr", "Mrs. Eleanor McAllister"),
        ("addr", "Flat 3, Colville House"),
        ("addr", "27 Priory Lane"),
        ("addr", "London SW11 6QF"),
        ("vspace", 14),
        ("right", "Bristol, 24 March 2026"),
        ("vspace", 10),
        ("h2", "Sale of the property at 8 Orchard Close – completion statement"),
        ("p", "Dear Mrs. McAllister,"),
        ("p", "Thank you for your letter of 11 March and for the documents enclosed with it. I am pleased to "
              "confirm that the buyers' solicitors have now returned the signed contract, and that we expect "
              "to complete on Friday 17 April."),
        ("p", "I have set out below the amounts that will be deducted from the sale price. If any figure "
              "doesn't match your own records, please let me know at once so that I can look into it before "
              "the final statement is issued."),
        ("table", [
            ["Sale price", "£412,500.00"],
            ["Outstanding mortgage", "£138,240.65"],
            ["Estate agent's commission (1.25%)", "£5,156.25"],
            ["Our fees, incl. VAT", "£1,794.00"],
            ["Balance payable to you", "£267,309.10"],
        ], [0.62, 0.38], {"grid": False}),
        ("p", "Before completion, would you kindly:"),
        ("item", "1)", "return the enclosed form TR1, signed in front of a witness;"),
        ("item", "2)", "send us your bank details by post, as we never accept them by email;"),
        ("item", "3)", "take the final meter readings and forward them to your suppliers;"),
        ("item", "4)", "leave two sets of keys with the estate agent, Pritchard & Co."),
        ("p", "We're aware that the garden shed isn't mentioned in the contract. The buyers have asked "
              "whether it will stay. In my view, a short note signed by both parties would be enough to "
              "avoid any dispute vis-à-vis the fixtures and fittings."),
        ("page",),
        ("p", "You also asked whether you would have to pay tax on the profit. Since the flat was your only "
              "or main home throughout the period, I don't believe so, but I'm not a tax adviser and you may "
              "wish to speak to one. Mr. García of our Bath office could recommend someone; his number is "
              "01225 496 0138."),
        ("p", "Lastly, the café on the ground floor has complained about water coming through its ceiling. "
              "The managing agents think that the leak may have started in your kitchen last week. Could you "
              "have it looked at by a plumber as soon as possible? Until we know the cause, neither party "
              "should admit liability."),
        ("p", "I shall be away from 6 to 10 April. While I am out of the office, my colleague Judith "
              "Llewellyn will look after your file. She can be reached on 0117 496 0752."),
        ("p", "Yours sincerely,"),
        ("vspace", 26),
        ("meta", "Thomas J. Hargreaves"),
        ("meta", "Partner"),
        ("vspace", 10),
        ("meta", "Encl.: form TR1, plan of the property, prepaid envelope"),
    ],
}

DOC_ED = {
    "name": "ED_newsletter",
    "font": "garamond", "size_pt": 11.5, "line": 1.2, "after_pt": 6, "list_after_pt": 2,
    "hyphenate": "auto", "bullet": "•",
    "footer": {"center_below": "{n}"},
    "blocks": [
        ("title", "The Millbrook Courier"),
        ("subtitle", "Newsletter of the Millbrook Residents' Association – Issue 37, Spring 2026"),
        ("side", [
            ("h2", "Diary"),
            ("p", "April 4: spring clean-up, meet at the village hall at 9:30 a.m."),
            ("p", "April 18: plant sale."),
            ("p", "May 9: talk on local birds by Dr. Helen Ingram."),
            ("p", "May 23: walk along the old railway line, 7 miles, bring lunch."),
        ], [
            ("h1", "The footbridge will finally be rebuilt"),
            ("p", "After three years of discussions, the county has agreed to rebuild the footbridge over the "
                  "River Lind. The old bridge, which was closed after the floods of 2023, will be taken down "
                  "in June. Its replacement should be open by the end of October, weather permitting."),
            ("p", "“I'm delighted,” said Councillor Ruth Whitfield. “Children from the lower village will be "
                  "able to walk to school again, and it won't take them forty minutes.” The new structure "
                  "will cost $385,000, of which 60% will be paid by the state."),
            ("p", "Not everybody is satisfied. Several inhabitants believe that the money ought to have been "
                  "spent on the road, whose surface is in terrible condition. The county engineer told us "
                  "that resurfacing had been included in the programme for 2027."),
            ("h1", "Library: longer opening hours"),
            ("p", "From May 1st the library will stay open until 8 p.m. on Tuesdays and Thursdays. "
                  "Volunteers are still needed for the evening shift. If you can spare a couple of hours a "
                  "month, please contact Phyllis Lindqvist at the front desk. No experience is required: "
                  "training will be provided, and you'll be working alongside an experienced librarian."),
        ], 0.27),
        ("page",),
        ("h1", "A brief history of the mill"),
        ("p", "The mill that gave the village its name was built in 1784 by William Thornhill, a miller from "
              "the neighbouring parish. It ground wheat and barley for more than a century, until the "
              "arrival of the railway made it unprofitable. In 1911 it was converted into a small factory "
              "which manufactured buttons, and later into a warehouse. During the 1950s the building fell "
              "into disrepair; the wheel was dismantled and sold for scrap in 1962."),
        ("p", "In 1998 a group of enthusiasts bought the ruin for one dollar. They spent eleven years "
              "repairing the roof, clearing the millrace and collecting original parts throughout the "
              "region. The wheel turned again for the first time on September 12, 2009, in front of some 400 "
              "spectators. Since then, over 52,000 visitors have climbed the narrow stairs to the "
              "millstone floor."),
        ("p", "The association now faces a different challenge: finding younger volunteers who will be willing to "
              "look after the machinery. Five of its nine millers are over seventy. A two-day introductory "
              "course will therefore be held in June. Beginners are welcome, and all the equipment will be "
              "supplied. Further information can be found at www.millbrook-example.org or on the notice "
              "board outside the post office."),
        ("h1", "Thank you"),
        ("p", "The committee thanks everyone who contributed to the winter appeal. It raised $6,275.40, "
              "i.e. roughly 15% more than last year. The money will be used to renew the first-aid equipment "
              "and to buy twenty folding chairs, whose delivery is expected in early summer."),
    ],
}

DOCUMENTS = [DOC_EA, DOC_EB, DOC_EC, DOC_ED]
