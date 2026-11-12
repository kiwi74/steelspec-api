"""Detail-sheet reader: titles from OCR words, generous windows, and unconfirmed rows from a reading."""
from __future__ import annotations

from app.drawing_reading.detail_sheet_reader import (
    READ_STATUS,
    Title,
    Window,
    _isolated,
    _lines,
    _underline_coverage,
    coverage,
    find_titles,
    reading_to_rows,
    windows_for_titles,
)


def _w(text, left, top, width=116, height=30, conf=93):
    return {"text": text, "left": str(left), "top": str(top), "width": str(width), "height": str(height), "conf": str(conf)}


WORDS = [_w("DETAIL", 500, 880), _w("DETAIL", 1900, 876), _w("DETAIL", 3500, 751),          # row 1 (one title set higher)
         _w("DETAIL", 400, 2420), _w("DETAIL", 1300, 2422), _w("SECTION", 2700, 2421, 130),  # row 2
         _w("DETAILS", 4500, 2984, 137, 31), _w("detail", 900, 1500, 40, 11), _w("DETAIL", 100, 100, conf=20),
         _w("M20", 800, 500), {"text": "DETAIL", "left": "x"}]


def test_titles_are_the_title_sized_words_only():
    titles = find_titles(WORDS)
    assert [(t.word, t.left) for t in titles] == [("DETAIL", 3500.0), ("DETAIL", 1900.0), ("DETAIL", 500.0),
                                                 ("DETAIL", 400.0), ("SECTION", 2700.0), ("DETAIL", 1300.0)]
    assert find_titles([]) == [] and find_titles([_w("NOTES", 1, 1)]) == []


def test_windows_group_rows_overlap_neighbours_and_contain_their_title():
    windows = windows_for_titles(find_titles(WORDS), 4967, 3508)
    assert sorted({w.row for w in windows}) == [0, 1] and sum(1 for w in windows if w.row == 0) == 3
    for w in windows:
        x0, y0, x1, y1 = w.box
        assert x0 <= w.title.left and w.title.left + w.title.width <= x1 and y0 <= w.title.top <= y1
        assert 0 <= x0 < x1 <= 4967 and 0 <= y0 < y1 <= 3508
    row2 = sorted((w for w in windows if w.row == 1), key=lambda w: w.title.left)
    assert row2[0].box[2] > row2[1].box[0]                 # neighbours overlap on purpose
    assert all(w.box[1] > 880 + 30 for w in row2)          # and start below the titles of the row above
    assert all(w.box[1] == 0 for w in windows if w.row == 0)
    assert windows_for_titles([], 100, 100) == []


def test_coverage_reports_found_clipped_and_missing_details():
    windows = windows_for_titles(find_titles(WORDS), 4967, 3508)
    result = coverage(windows, {"A": [300, 300, 900, 960], "B": [3300, 10, 4967, 3400], "Z": [4000, 3000, 4100, 3100]})
    assert result["details"]["A"] == {"found": True, "covered": 1.0, "window": result["details"]["A"]["window"]}
    assert result["not_found"] == ["Z"] and "B" in result["clipped"] and result["titles_found"] == 2


READING = {"38": {"reference": "S101", "items": [
    {"kind": "plate", "dims_mm": [250, 240, 10], "text": "250x240x10PL. END PLATE"},
    {"kind": "plate", "dims_mm": [250, 10], "text": "250x10 PL"},
    {"kind": "fastener", "size": "m20", "qty": 4, "grade": "8.8/S", "text": "4 - M20 8.8/S BOLTS"},
    {"kind": "fastener", "size": "M12", "qty": None, "grade": None},
    {"kind": "weld", "size_mm": 6, "type": "fillet all round"}, {"kind": "weld", "size_mm": None, "type": "fillet"},
    {"kind": "section", "designation": "250UC73"}, {"kind": "timber", "text": "90x45"},
    {"kind": "plate", "dims_mm": []}, {"kind": "fastener", "size": ""}, "junk"]},
    "5": [{"kind": "plate", "dims_mm": [10]}]}


def test_reading_becomes_unconfirmed_rows_and_nothing_is_assumed():
    rows = reading_to_rows(READING, sheet="S401", reader="test-reader", read_on="2026-11-11")
    plates, bolts, welds = rows["plate_rows"], rows["bolt_rows"], rows["weld_rows"]
    assert [p["part_id"] for p in plates] == ["SS-RD-S401-D5-P1", "SS-RD-S401-D38-P1", "SS-RD-S401-D38-P2"]
    full = plates[1]
    assert (full["thickness"], full["width"], full["length"], full["detail"]) == ("10", "240", "250", "38/S101")
    assert full["mass_kg"] == "4.71" and plates[2]["mass_kg"] is None      # 250 x 240 x 10 steel, derived
    two = plates[2]
    assert (two["thickness"], two["width"], two["length"]) == ("10", "250", "NOT ESTABLISHED")
    assert two["printed_dims"] == [250.0, 10.0] and "SMALLER IS THE THICKNESS" in two["dims_basis"]
    assert (plates[0]["thickness"], plates[0]["width"]) == ("10", "NOT ESTABLISHED")
    many = reading_to_rows({"1": [{"kind": "plate", "dims_mm": [10, 35, 75, 35]}]}, sheet="S", reader="r", read_on="d")
    assert many["plate_rows"][0]["thickness"] == "NOT ESTABLISHED" and len(many["plate_rows"][0]["printed_dims"]) == 4
    assert plates[0]["detail"] == "5/S401"
    assert bolts[0]["size"] == "M20" and bolts[0]["qty_per_detail"] == 4 and bolts[0]["grade_status"] == "FACT"
    assert bolts[1]["grade"] == "NOT ESTABLISHED" and bolts[1]["qty_per_detail"] is None and len(bolts) == 2
    assert all(b["hole"] == "NOT ESTABLISHED" for b in bolts)          # no hole size is assumed here
    assert [w["size"] for w in welds] == ["6", "NOT ESTABLISHED"]
    assert rows["section_rows"][0]["designation"] == "250UC73"
    for row in (*plates, *bolts, *welds):
        assert row["read_status"] == READ_STATUS and row["read_by"] == "test-reader" and "CONFIRM" in row["remarks"]


def test_an_unusually_wide_gap_gets_a_window_with_no_title_to_mark():
    words = [_w("DETAIL", x, 900) for x in (300, 1000, 1700, 3900)] + [_w("DETAIL", x, 2400) for x in (300, 1000, 1700)]
    windows = windows_for_titles(find_titles(words), 4967, 3508)
    ghosts = [w for w in windows if w.synthetic]
    assert len(ghosts) == 1 and ghosts[0].row == 0
    x0, _, x1, _ = ghosts[0].box
    assert x0 < (1700 + 3900) / 2 + 128 < x1 and len([w for w in windows if not w.synthetic]) == 7


def _page(blocks, width=400, height=200):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for box in blocks:
        draw.rectangle(box, fill="black")
    return image


def _window(title, box):
    return Window(title, box, (0, 0, 0, 0), 0)


def _trim(page, windows, titles):
    from scripts.read_detail_sheet import trim_windows_to_gutters
    return trim_windows_to_gutters(page, windows, titles)


def _covers(window, block):
    x0, y0, x1, y1 = window.box
    bx0, by0, bx1, by1 = block
    return x0 <= bx0 and y0 <= by0 and bx1 <= x1 and by1 <= y1


def _overlap(window, block):
    x0, y0, x1, y1 = window.box
    bx0, by0, bx1, by1 = block
    return max(0, min(x1, bx1) - max(x0, bx0)) * max(0, min(y1, by1) - max(y0, by0))


def test_a_single_title_row_reaches_the_next_title_group_not_a_page_third():
    words = [_w("DETAIL", 557, 586, 115, 30), _w("DETAIL", 1791, 841, 116, 29),
             _w("DETAIL", 2594, 841, 116, 29)]
    windows = windows_for_titles(find_titles(words), 4967, 3508)
    by_left = {w.title.left: w for w in windows}
    assert by_left[557].box[1] == 0          # no earlier title overlaps the lone window
    assert by_left[1791].box[1] == 0         # 39 is above, but its title group is left of this window
    assert by_left[2594].box[1] == 0         # 41's upper content is no longer clipped
    # the lone title reaches 40's full displayed group (word + bubble), not a third of the page
    assert by_left[557].box[2] >= int(1791 + 116 + 4.2 * 29) - 1
    assert by_left[557].box[2] < 2835
    for w in windows:
        assert w.box[0] <= w.title.left and w.title.left + w.title.width <= w.box[2]
        assert w.box[1] <= w.title.top and w.title.top + w.title.height <= w.box[3]


def test_only_an_overlapping_title_in_an_earlier_row_lowers_the_top():
    no_overlap = [_w("DETAIL", 500, 880), _w("DETAIL", 1900, 1200), _w("DETAIL", 2200, 1200)]
    lower = next(w for w in windows_for_titles(find_titles(no_overlap), 4967, 3508)
                 if w.title.left == 1900)
    assert lower.box[1] == 0                 # the upper title is far to the left, outside this window
    overlap = [_w("DETAIL", 1500, 880), _w("DETAIL", 1900, 1200), _w("DETAIL", 2200, 1200)]
    lower = next(w for w in windows_for_titles(find_titles(overlap), 4967, 3508)
                 if w.title.left == 1900)
    assert lower.box[1] > 880                # this title group does overlap, so it lowers the top
    # a title merely set higher in the SAME row is not a title above
    same_row = [_w("DETAIL", 1500, 1150), _w("DETAIL", 1700, 1200)]
    assert all(w.box[1] == 0 for w in windows_for_titles(find_titles(same_row), 4967, 3508))


def test_gutter_trim_keeps_the_margin_on_the_target_side():
    a_title = Title("DETAIL", 40, 120, 30, 12)
    b_title = Title("DETAIL", 170, 120, 30, 12)
    page = _page([(20, 20, 100, 100), (150, 20, 230, 100)])
    trimmed = _trim(page, [_window(a_title, (0, 0, 200, 150)), _window(b_title, (120, 0, 300, 150))],
                    [a_title, b_title])
    assert 100 < trimmed[0].box[2] < 150      # the margin sits in the gutter, not inside A
    assert 100 < trimmed[1].box[0] < 150      # and on the other side of the same gutter
    assert _covers(trimmed[0], (20, 20, 100, 100))
    assert _covers(trimmed[1], (150, 20, 230, 100))
    assert not _overlap(trimmed[0], (150, 20, 230, 100))
    assert not _overlap(trimmed[1], (20, 20, 100, 100))
    for w in trimmed:
        assert w.box[0] <= w.title.left and w.title.left + w.title.width <= w.box[2]


def test_internal_whitespace_is_not_taken_for_the_neighbour_gutter():
    a_title = Title("DETAIL", 50, 120, 30, 12)
    b_title = Title("DETAIL", 280, 120, 30, 12)
    page = _page([(20, 20, 80, 100), (120, 20, 200, 100), (260, 20, 340, 100)])
    trimmed = _trim(page, [_window(a_title, (0, 0, 250, 150)), _window(b_title, (200, 0, 400, 150))],
                    [a_title, b_title])
    assert 200 < trimmed[0].box[2] < 260      # the 200-260 separation, not the 80-120 internal gap
    assert 200 < trimmed[1].box[0] < 260
    assert _covers(trimmed[0], (20, 20, 80, 100))
    assert _covers(trimmed[0], (120, 20, 200, 100))
    assert _covers(trimmed[1], (260, 20, 340, 100))


def test_a_narrow_gutter_is_left_alone():
    a_title = Title("DETAIL", 40, 120, 30, 12)
    b_title = Title("DETAIL", 170, 120, 30, 12)
    page = _page([(20, 20, 100, 100), (110, 20, 230, 100)])       # 10 px gutter, below the minimum
    trimmed = _trim(page, [_window(a_title, (0, 0, 200, 150)), _window(b_title, (120, 0, 300, 150))],
                    [a_title, b_title])
    assert [w.box for w in trimmed] == [(0, 0, 200, 150), (120, 0, 300, 150)]


def test_a_leader_crossing_the_gutter_prevents_the_trim():
    from PIL import ImageDraw
    a_title = Title("DETAIL", 40, 120, 30, 12)
    b_title = Title("DETAIL", 170, 120, 30, 12)
    page = _page([(20, 20, 100, 100), (150, 20, 230, 100)])
    ImageDraw.Draw(page).line([(100, 60), (150, 60)], fill="black", width=1)
    trimmed = _trim(page, [_window(a_title, (0, 0, 200, 150)), _window(b_title, (120, 0, 300, 150))],
                    [a_title, b_title])
    assert [w.box for w in trimmed] == [(0, 0, 200, 150), (120, 0, 300, 150)]


def test_synthetic_hidden_title_windows_are_not_trimmed():
    a_title = Title("DETAIL", 40, 120, 30, 12)
    ghost = Title("?", 120, 120, 30, 12)
    page = _page([(20, 20, 100, 100), (150, 20, 230, 100)])
    real = _window(a_title, (0, 0, 200, 150))
    hidden = Window(ghost, (120, 0, 300, 150), (0, 0, 0, 0), 0, synthetic=True)
    trimmed = _trim(page, [real, hidden], [a_title])
    assert trimmed[1].box == (120, 0, 300, 150)


def test_the_trim_never_crosses_the_target_title_word():
    target = Title("DETAIL", 100, 120, 60, 12)
    left = Title("DETAIL", 20, 120, 30, 12)
    page = _page([(10, 20, 40, 100), (150, 20, 230, 100)])
    window = _window(target, (0, 0, 260, 150))
    trimmed = _trim(page, [window], [left, target])
    assert trimmed[0].box[0] == 0             # the only gutter would have crossed the title word
    assert trimmed[0].box[0] <= target.left and target.left + target.width <= trimmed[0].box[2]


def test_dense_layout_windows_keep_their_own_ink_and_exclude_their_neighbours():
    blocks = {
        "A": (20, 20, 120, 100), "B": (200, 20, 300, 100), "C": (380, 20, 480, 100),
        "D": (20, 180, 120, 280), "E": (200, 180, 300, 280), "F": (380, 180, 480, 280),
        "G": (240, 360, 360, 440),
    }
    page = _page(list(blocks.values()), 600, 520)
    words = [_w("DETAIL", 40, 120, 30, 12), _w("DETAIL", 220, 120, 30, 12),
             _w("DETAIL", 400, 120, 30, 12), _w("DETAIL", 40, 300, 30, 12),
             _w("DETAIL", 220, 300, 30, 12), _w("DETAIL", 400, 300, 30, 12),
             _w("DETAIL", 270, 460, 30, 12)]
    titles = find_titles(words)
    windows = _trim(page, windows_for_titles(titles, 600, 520), titles)
    by_title = {(w.title.left, w.title.top): w for w in windows}
    mapping = {(40, 120): "A", (220, 120): "B", (400, 120): "C", (40, 300): "D",
               (220, 300): "E", (400, 300): "F", (270, 460): "G"}
    for position, name in mapping.items():
        window = by_title[position]
        assert _covers(window, blocks[name]), (name, window.box)
        for other, block in blocks.items():
            if other != name:
                assert _overlap(window, block) == 0, (name, other, window.box)


def test_an_items_association_is_carried_onto_the_row_with_its_evidence():
    reading = {"38": [{"kind": "fastener", "size": "M20", "qty": 4, "grade": "8.8/S",
                       "text": "4 - M20 8.8/S BOLTS",
                       "association": {"member": "B15", "member_end": "AT GRID J", "component": "250x10 PL",
                                       "connects": ["B15 250UC73", "250x10 PL"],
                                       "evidence": "leader from '250x10 PL / 4 - M20 8.8/S BOLTS' to the plate "
                                                   "under B15 at grid J",
                                       "status": "explicit", "conflicts": []}}]}
    row = reading_to_rows(reading, sheet="S401", reader="r", read_on="d")["bolt_rows"][0]
    assert (row["member"], row["member_end"], row["component"]) == ("B15", "AT GRID J", "250x10 PL")
    assert row["connects"] == ["B15 250UC73", "250x10 PL"]
    assert row["association_status"] == "EXPLICIT" and "grid J" in row["association_evidence"]


def test_a_missing_status_is_unresolved_and_competing_readings_are_kept():
    reading = {"1": [{"kind": "plate", "dims_mm": [10], "text": "10 PL",
                      "association": {"member": "B15", "component": "10 PL", "conflicts": ["could be B16"]}}]}
    row = reading_to_rows(reading, sheet="S", reader="r", read_on="d")["plate_rows"][0]
    assert row["member"] == "B15" and row["association_status"] == "UNRESOLVED"
    assert row["association_conflicts"] == ["could be B16"]


def test_an_item_with_no_association_stays_unresolved():
    row = reading_to_rows({"1": [{"kind": "plate", "dims_mm": [10]}]}, sheet="S", reader="r",
                          read_on="d")["plate_rows"][0]
    assert (row["member"], row["member_end"], row["component"]) == (
        "NOT ESTABLISHED", "NOT ESTABLISHED", "NOT ESTABLISHED")
    assert row["connects"] == [] and row["association_status"] == "UNRESOLVED"


def test_the_prompt_asks_for_evidence_and_keeps_uncertainty():
    from scripts.eval_detail_reading import PROMPT
    for field in ('"member"', '"member_end"', '"component"', '"connects"', '"evidence"', '"status"',
                  '"conflicts"'):
        assert field in PROMPT
    for phrase in ("EXPLICIT", "DERIVED", "INFERRED", "UNRESOLVED", "Nearness is not evidence",
                   "Do not force START/END/TOP/BOTTOM/LEFT/RIGHT"):
        assert phrase in PROMPT


def test_holes_are_assumed_only_for_bolts_and_only_with_a_practice_profile():
    from app.cad_engine.detailer_practice import R1_R2_R3_R4_R9_PROFILE
    from app.drawing_reading.detail_sheet_reader import assume_holes
    reading = {"1": [{"kind": "fastener", "size": "M20", "qty": 2, "grade": "8.8/S", "text": "2 - M20 8.8/S BOLTS"},
                     {"kind": "fastener", "size": "M12", "qty": 2, "text": "2-M12 COACH SCREWS"},
                     {"kind": "fastener", "size": "M16", "qty": 4, "text": "4 - M16 CHEMSETS"}]}
    rows = reading_to_rows(reading, sheet="S", reader="r", read_on="d")
    assert assume_holes(rows, None) == 0 and all(b["hole"] == "NOT ESTABLISHED" for b in rows["bolt_rows"])
    assert assume_holes(rows, R1_R2_R3_R4_R9_PROFILE) == 1
    assert rows["bolt_rows"][0]["hole"] == "22 (ASSUMED R1)" and rows["bolt_rows"][0]["hole_status"] == "ASSUMED_STANDARD_PRACTICE"
    assert rows["bolt_rows"][1]["hole"] == rows["bolt_rows"][2]["hole"] == "NOT ESTABLISHED"


class _FakeInk:
    """A minimal page-ink stand-in: only what ``_underline_coverage`` needs (``width``, ``height``, ``crop``,
    ``getbbox``), over a small 2D grid of booleans, so these tests don't need a real rendered page."""

    def __init__(self, grid):
        self.grid = grid
        self.height = len(grid)
        self.width = len(grid[0]) if grid else 0

    def crop(self, box):
        x0, y0, x1, y1 = box
        x0, y0 = max(0, x0), max(0, y0)
        rows = self.grid[y0:max(y0, y1)]
        return _FakeInk([row[x0:max(x0, x1)] for row in rows])

    def getbbox(self):
        return (0, 0, 1, 1) if any(any(row) for row in self.grid) else None


def _blank_ink(width=1200, height=400):
    return _FakeInk([[False] * width for _ in range(height)])


def _rule(ink, y, x0, x1):
    for x in range(x0, x1):
        ink.grid[y][x] = True


def _line_words(text_parts, top, *, left=100, height=12, gap=10, block, line=1):
    """OCR word dicts for one text line split across several words, tesseract TSV style."""
    words = []
    x = left
    for i, part in enumerate(text_parts):
        width = len(part) * 15
        words.append({"text": part, "left": str(x), "top": str(top), "width": str(width), "height": str(height),
                      "conf": "90", "block_num": str(block), "par_num": "1", "line_num": str(line)})
        x += width + gap
    return words


def test_find_titles_without_ink_is_unchanged():
    # a caller with OCR words alone (no page image) gets exactly the old keyword-only behaviour
    assert find_titles(WORDS, ink=None) == find_titles(WORDS)


def test_underlined_caption_with_no_keyword_is_found_as_a_line_title():
    words = _line_words(["ENGINEERS", "REFERENCE:", "1-SD10", "BRACE", "TO", "REAR", "OF", "FIREPLACE"],
                        top=100, block=1)
    ink = _blank_ink()
    left = int(words[0]["left"])
    right = int(words[-1]["left"]) + int(words[-1]["width"])
    _rule(ink, y=110, x0=left, x1=right)          # a continuous rule just below the whole line
    titles = find_titles(words, ink=ink)
    assert len(titles) == 1
    title = titles[0]
    assert title.kind == "line" and "FIREPLACE" in title.word
    assert title.left == left and title.width == right - left


def test_a_caption_with_a_keyword_is_not_double_counted():
    # "...SECTION..." is itself a keyword hit; the underline check must not also add a "line" title for the
    # same physical caption
    words = _line_words(["ENGINEERS", "REFERENCE:", "2-SD11", "SECTION", "TRANSOM", "BEAMS", "TO", "POST"],
                        top=100, block=1)
    ink = _blank_ink()
    left = int(words[0]["left"])
    right = int(words[-1]["left"]) + int(words[-1]["width"])
    _rule(ink, y=110, x0=left, x1=right)
    titles = find_titles(words, ink=ink)
    assert len(titles) == 1 and titles[0].kind == "keyword" and titles[0].word == "SECTION"


def test_a_tightly_packed_row_with_a_look_alike_underline_is_not_a_title():
    # same shape as a real caption (long, wide-for-its-height, fully underlined) but packed hard against another
    # row on both sides, the way a revision-history entry or a firm's address sits in the sheet's title block
    row_a = _line_words(["REVISED", "FOR", "BUILDING", "CONSENT", "SOMETHING"], top=100, block=1)
    row_b = _line_words(["REVISED", "FOR", "BUILDING", "CONSENT", "AGAINST"], top=114, block=2)   # 2px gap: packed
    words = row_a + row_b
    ink = _blank_ink()
    for row in (row_a, row_b):
        left = int(row[0]["left"])
        right = int(row[-1]["left"]) + int(row[-1]["width"])
        _rule(ink, y=int(row[0]["top"]) + 10, x0=left, x1=right)
    assert find_titles(words, ink=ink) == []


def test_a_short_figure_over_a_continuous_dimension_line_is_not_a_title():
    # a single short number sitting over a continuous ink run (a dimension line) is a perfect underline look-alike,
    # but it is nowhere near long or wide-for-its-height enough to be a caption
    words = _line_words(["3000"], top=100, block=1)
    ink = _blank_ink()
    _rule(ink, y=110, x0=0, x1=1200)      # a long dimension line running the width of the page
    assert find_titles(words, ink=ink) == []


def test_underline_coverage_and_isolation_helpers():
    ink = _blank_ink()
    _rule(ink, y=10, x0=100, x1=500)
    assert _underline_coverage(ink, left=100, top=0, width=400, height=10) == 1.0
    assert _underline_coverage(ink, left=100, top=0, width=400, height=10) >= 0.9
    gapped = _blank_ink()
    _rule(gapped, y=10, x0=100, x1=250)
    _rule(gapped, y=10, x0=260, x1=400)    # two short runs, not one continuous one
    assert _underline_coverage(gapped, left=100, top=0, width=300, height=10) < 0.6

    lines = _lines(_line_words(["ALONE", "ON", "ITS", "OWN", "ROW", "HERE"], top=200, block=1))
    assert len(lines) == 1 and _isolated(lines, 0)        # nothing else on the page: isolated by default


def test_a_keyword_title_with_a_glued_scale_note_is_still_found():
    # this office's own convention: a short scale note ("1:10") sits with no gap at all directly under every
    # DETAIL/SECTION bubble.  A plain reuse of _isolated would read that as "crowded" and drop every real keyword
    # title on a sheet like this one; the keyword path must tolerate it.
    title_words = _line_words(["DETAIL"], top=100, block=1)
    scale_words = _line_words(["1:10"], top=112, block=2)   # 0px gap: glued directly underneath
    ink = _blank_ink()
    titles = find_titles(title_words + scale_words, ink=ink)
    assert len(titles) == 1 and titles[0].kind == "keyword" and titles[0].word == "DETAIL"


def test_a_keyword_said_in_passing_inside_a_wrapped_note_is_not_a_title():
    # a different office's note, wrapped over three lines, happens to contain the literal word DETAIL on its
    # middle line -- "REFER TO ARCHITECTURAL DETAIL 42/A.1005 FOR JOINERY FIXING." -- but it is not a caption: its
    # neighbouring lines are themselves full sentences, not a short scale note.
    line1 = _line_words(["REFER", "TO", "ARCHITECTURAL"], top=100, block=1)
    line2 = _line_words(["DETAIL", "42/A.1005", "FOR"], top=112, block=2)   # 0px gap, same left margin
    line3 = _line_words(["JOINERY", "FIXING."], top=124, block=3)
    ink = _blank_ink()
    assert find_titles(line1 + line2 + line3, ink=ink) == []
