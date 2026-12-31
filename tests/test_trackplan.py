import contextlib
import io
import json
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from unittest import mock

from trackplan.__main__ import main
from trackplan.analysis import drive, find_end, is_stop, matching_straights, passage, room, spare_parts, topology
from trackplan.catalog import _BUILDERS, load_catalog
from trackplan.feeder import _resistances, feeder_positions
from trackplan.geometry import Pose
from trackplan.inventory import load_inventory
from trackplan.layout import compute
from trackplan.server import create_server
from trackplan.site import LayoutState, Site, page_names

EXAMPLE = Path(__file__).parent.parent / "projects" / "schienenbus" / "layout.track"


class FileTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, content, name="plan.track"):
        path = self.folder / name
        path.write_text(content, encoding="utf-8")
        return path

    def plan(self, content, **options):
        return compute(self.write(content), **options)

    def track(self, *lines):
        return self.plan("track S {\n" + "\n".join(lines) + "\n}")

    def texts(self, plan, severity="error"):
        return [m.text for m in plan.messages if m.severity == severity]

    def end(self, plan, name="S"):
        return next(n.end for n in plan.content.nodes if n.name == name)

    def run_command(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["trackplan", *map(str, arguments)]):
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = main()
        return code, output.getvalue() + errors.getvalue()

    def assertPose(self, pose, x, y, heading, delta=0.3):
        self.assertAlmostEqual(pose.x, x, delta=delta)
        self.assertAlmostEqual(pose.y, y, delta=delta)
        self.assertAlmostEqual((pose.heading - heading + 180) % 360 - 180, 0, delta=0.01)


class GeometryTest(FileTestCase):
    """Comparison with the drawings in the C Track manual."""

    def test_every_radius_forms_a_full_circle(self):
        for article in ("24130", "24230", "24330", "24430", "24530"):
            for direction in ("left", "right"):
                with self.subTest(article=article, direction=direction):
                    plan = self.track("start (0, 0)", f"12x {article} {direction}", "to S.start")
                    self.assertEqual(plan.messages, [])

    def test_turnout_with_reverse_curve_matches_the_grid(self):
        # 24611 + 24224: 360 mm long, track spacing 77.5 mm
        plan = self.track("24611 entry>diverging", "24224 right")
        self.assertPose(self.end(plan), 360, 77.5, 0)

    def test_wide_radius_crossover(self):
        # 24712 + 24071 + 24712: track spacing 64.3 mm
        plan = self.track("24712 entry>diverging", "24071", "24712 diverging>entry")
        self.assertAlmostEqual(self.end(plan).y, -64.3, delta=0.3)

    def test_curved_turnout_in_a_quarter_circle(self):
        # 24130 + outer branch of 24671 + 24230 results in radius 437.5 mm
        plan = self.track("24130 left", "24671 entry>outer", "24230 left")
        self.assertPose(self.end(plan), 437.5, 437.5, 90)
        plan = self.track("24130 left", "24671 entry>inner", "24130 left")
        self.assertPose(self.end(plan), 360, 360, 90)

    def test_double_slip_curves_end_at_their_ports(self):
        catalog = load_catalog("maerklin-c", Path())
        for article in ("24624", "24720"):
            piece = catalog.piece(article)
            for a, b in (("a1", "b2"), ("b1", "a2")):
                end, expected = piece.route(a, b).points[-1], piece.ports[b]
                self.assertAlmostEqual(end[0], expected.x, places=6)
                self.assertAlmostEqual(end[1], expected.y, places=6)

    def test_pose_inverse(self):
        pose = Pose(12, -7, 33)
        self.assertPose(pose.compose(pose.inverse()), 0, 0, 0)

    def test_all_catalog_entries_can_be_built(self):
        for system in ("maerklin-c", "maerklin-k"):
            catalog = load_catalog(system, Path())
            for article, data in catalog.articles.items():
                catalog.piece(article, "left" if data["kind"] == "curve" else None)
                self.assertIn(data["group"], catalog.groups)

    def test_k_track(self):
        def end(*pieces):
            lines = "\n".join(pieces)
            plan = self.plan(f'layout "K" {{\n system "maerklin-k"\n}}\ntrack S {{\n{lines}\n}}')
            self.assertEqual(self.texts(plan), [])
            return self.end(plan)

        # Turnout + 2232 is as long as 2206 + 2207, track spacing 64.6 mm
        self.assertPose(end("2262 entry>diverging", "2232 right"), 168.9 + 156, 64.6, 0)
        # The outer branch of the curved turnout leads to R2 = 424.6 mm
        self.assertPose(end("2221 right", "2269 entry>outer", "2231 right"), 424.6, -424.6, 270)

    def test_view_colors_every_track_type(self):
        script = (EXAMPLE.parents[2] / "trackplan/web/app.js").read_text(encoding="utf-8")
        types = script.split("const TRACK_TYPES = {")[1].split("};")[0]
        for kind in _BUILDERS:
            self.assertIn(f"  {kind}: [", types)
        plan = self.plan('layout "K" {\n system "maerklin-k"\n}\ntrack S {\n 2290\n 2200\n}')
        self.assertEqual([p["function"] for p in plan.to_dict()["pieces"]], ["feeder", None])

    def test_k_track_inventory_uses_known_articles(self):
        inventory = load_inventory(EXAMPLE.parents[2] / "inventories" / "k-track.inventory")
        self.assertEqual(inventory.messages, [])
        self.assertLessEqual(set(inventory.stock), set(load_catalog("maerklin-k", Path()).articles))


class FormatTest(FileTestCase):
    def test_example_is_valid(self):
        plan = compute(EXAMPLE)
        self.assertEqual(plan.messages, [])
        self.assertEqual(plan.open_ends, [])
        json.dumps(plan.to_dict())

    def test_doc_comments(self):
        plan = self.track("## Entry", "## from the west", "T1: 24611 ## Manual", "# internal", "24188")
        self.assertEqual([p.doc for p in plan.content.pieces], ["Entry\nfrom the west\nManual", ""])

    def test_hash_in_text_is_not_a_comment(self):
        plan = self.plan('note "Track #1" at (0, 0)')
        self.assertEqual(plan.content.notes[0][0], "Track #1")

    def test_several_pieces_per_line(self):
        plan = self.track("24188, 2x 24172, 24230 left")
        self.assertEqual(len(plan.content.pieces), 4)

    def test_syntax_errors_name_file_and_line(self):
        plan = self.plan("track S {\n  24188 lft\n  start 0 0\n  24188\n")
        self.assertTrue(plan.syntax_error)
        self.assertEqual([(m.source.file, m.source.line) for m in plan.messages], [("plan.track", n) for n in (2, 3, 1)])

    def test_nested_modules(self):
        self.write("module A {\n track S {\n 24188\n }\n port i = S.start\n port o = S.end\n}", "a.track")
        plan = self.plan(
            'import "a.track"\nmodule B {\n place A1 = A\n place A2 = A.i at A1.o\n port o = A2.o\n}\n'
            "place B1 = B at (100, 50) rotation 90\ntrack Z {\n from B1.o\n 24172\n}"
        )
        self.assertEqual(self.texts(plan), [])
        self.assertPose(self.end(plan, "Z"), 100, 50 + 2 * 188.3 + 171.7, 90)
        self.assertEqual(plan.content.pieces[1].id, "B1/A2/S/1")

    def test_references_work_in_any_order(self):
        plan = self.plan("track B {\n from A.end\n 24188\n}\ntrack A {\n 24188\n}")
        self.assertEqual(self.texts(plan), [])

    def test_module_file_shows_its_modules(self):
        plan = compute(EXAMPLE.parent / "modules" / "durchgangsbahnhof.track")
        self.assertEqual(self.texts(plan), [])
        self.assertTrue(plan.content.pieces)

    def test_module_containing_itself(self):
        plan = self.plan("module A {\n place X = A\n}\nplace Y = A")
        self.assertIn("Module A contains itself", self.texts(plan))

    def test_helpful_errors(self):
        cases = {
            "track S {\n 24230\n}": "Curve 24230 needs a direction",
            "track S {\n 99999\n}": "Article 99999 is not part",
            "track S {\n 24611 through>diverging\n}": "no route through>diverging",
            "track S {\n 24977\n 24188\n}": "may follow a bumper",
            "track S {\n from X.a\n 24188\n}": "X is unknown",
            "track S {\n 24188\n}\ntrack T {\n from S.foo\n}": "S has no port foo",
            "track S {\n T: 24611\n T: 24611\n}": "Name T is already used",
            "place S = M": "Module M is unknown",
        }
        for source, expected in cases.items():
            with self.subTest(expected=expected):
                self.assertIn(expected, "\n".join(self.texts(self.plan(source))))

    def test_missing_import(self):
        plan = self.plan('import "missing.track"')
        self.assertIn("missing.track cannot be read", self.texts(plan)[0])
        self.assertIn((self.folder / "missing.track").resolve(), plan.files)


class DemoTest(unittest.TestCase):
    def test_k_track_demos_are_buildable_from_the_stock(self):
        root = EXAMPLE.parents[2]
        for name in ("schmugglerhafen", "strandbad", "schokoladenfabrik", "stahlwerk", "doppelagent", "sputnik", "rollschuhdisco"):
            with self.subTest(name):
                layout = root / "projects" / name / "layout.track"
                plan = compute(layout, root / "inventories/k-track.inventory", (2600, 1400))
                self.assertEqual([m.text for m in plan.messages], [])
                self.assertFalse(plan.parts_check.substitutions)

    def test_demos_have_three_sidings_with_buffer_stops(self):
        for layout in sorted(EXAMPLE.parents[1].glob("*/layout.track")):
            with self.subTest(layout.parent.name):
                plan = compute(layout)
                sidings = topology(plan).sidings(plan)
                self.assertEqual(plan.messages, [])
                self.assertEqual(plan.open_ends, [])
                self.assertEqual([is_stop(plan, s.end[0]) for s in sidings], [True] * 3)


    def test_three_circles_need_no_switching(self):
        plan = compute(EXAMPLE.parents[1] / "sputnik" / "layout.track")
        for backwards, turns in ((False, 3), (True, -3)):
            with self.subTest(backwards=backwards):
                trip = drive(plan, 0, backwards)
                self.assertTrue(trip.closed)
                self.assertAlmostEqual(trip.turned / 360, turns, delta=0.01)
                visited = {index for index, _, _ in trip.steps}
                missed = {p.id.split("/")[0] for i, p in enumerate(plan.content.pieces) if i not in visited}
                self.assertEqual(missed, {"StumpfgleisSüd", "StumpfgleisNord", "StumpfgleisInnen"})


    def test_lying_eight_and_oval_are_separate_circuits(self):
        plan = compute(EXAMPLE.parents[1] / "rollschuhdisco" / "layout.track")
        starts = {p.id: i for i, p in enumerate(plan.content.pieces)}
        for start, turns in (("Oval/WS", -1), ("Acht/Kreuzung/X", 0)):
            with self.subTest(start):
                trip = drive(plan, starts[start])
                self.assertTrue(trip.closed)
                self.assertAlmostEqual(trip.turned / 360, turns, delta=0.01)


class AnalysisTest(FileTestCase):
    STRAIGHTS = "track A {\n start (100, 100)\n W: 24611\n 24188\n}\n"

    def test_siding_is_measured_from_the_turnout(self):
        plan = self.plan(self.STRAIGHTS + "track B {\n from W.diverging\n 24224 right\n 2x 24188\n 24977\n}")
        result = topology(plan)
        ends = {s.length: s.end and is_stop(plan, s.end[0]) for s in result.sidings(plan)}
        self.assertEqual({round(k): v for k, v in ends.items()}, {0: None, 188: None, 562: True})
        self.assertEqual(result.networks, 1)

    def test_track_without_junctions(self):
        plan = self.plan("track A {\n start (0, 0)\n 12x 24130 left\n to A.start\n}\ntrack B {\n start (2000, 0)\n 2x 24188\n}")
        result = topology(plan)
        self.assertEqual([(s.ring, len(s.pieces)) for s in result.sections], [(False, 2), (True, 12)])
        self.assertEqual((result.networks, result.sidings(plan)), (2, []))

    def test_direction_change(self):
        for name, expected in (("schmugglerhafen", False), ("strandbad", False), ("schokoladenfabrik", True), ("doppelagent", True)):
            with self.subTest(name):
                self.assertEqual(topology(compute(EXAMPLE.parents[1] / name / "layout.track")).reversing, expected)

    def test_room_ends_at_board_and_track(self):
        layout = 'layout "X" {\n board 1000 x 600\n}\n'
        siding = "track A {\n start (100, 300)\n W: 24611\n}\ntrack S {\n from W.through\n 24188\n}\n"
        plan = self.plan(layout + siding)
        section = next(s for s in topology(plan).sidings(plan) if s.pieces)
        self.assertAlmostEqual(room(plan, section)[0].length, 1000 - 100 - 2 * 188.3, delta=5)
        self.assertEqual(room(plan, section)[0].blocker, "board")

        plan = self.plan(layout + siding + "track B {\n start (800, 200) heading 90\n 24188\n}")
        section = next(s for s in topology(plan).sidings(plan) if s.pieces and s.start)
        run = room(plan, section)[0]
        self.assertAlmostEqual(run.length, 800 - 100 - 2 * 188.3 - 64.3, delta=6)
        self.assertEqual(plan.content.pieces[run.blocker].id, "B/1")

    def test_drive_ends(self):
        siding = "track B {\n from W.diverging\n 24224 right\n 24977\n}"
        plan = self.plan(self.STRAIGHTS + siding)
        pieces = {p.id: i for i, p in enumerate(plan.content.pieces)}
        for start, backwards, passed, stopped_by in (
            ("A/W", False, 2, None),  # open end behind the turnout
            ("B/1", False, 1, "B/2"),  # buffer stop
            ("B/1", True, 1, "A/W"),  # turnout set to straight ahead
        ):
            with self.subTest(start=start, backwards=backwards):
                trip = drive(plan, pieces[start], backwards)
                self.assertFalse(trip.closed)
                self.assertEqual(len(trip.steps), passed)
                self.assertEqual(trip.stopped_by and plan.content.pieces[trip.stopped_by[0]].id, stopped_by)

    def test_drive_over_a_double_slip(self):
        source = 'layout "K" {\n system "maerklin-k"\n}\ntrack S {\n X: 2260 %s\n}'
        for route, exits in (
            ("a1>a2", {"a1": "a2", "a2": "a1", "b1": "b2", "b2": "b1"}),
            ("a1>b2", {"a1": "b2", "b2": "a1", "b1": "a2", "a2": "b1"}),
        ):
            with self.subTest(route):
                piece = self.plan(source % route).content.pieces[0]
                self.assertEqual({port: passage(piece, port) for port in piece.piece.ports}, exits)

    def test_track_ends_by_name(self):
        plan = compute(EXAMPLE.parents[1] / "schmugglerhafen" / "layout.track")
        self.assertEqual(find_end(plan, "Bahnhof/W1.entry"), find_end(plan, "Bahnhof/Außengleis/W1.entry"))
        end, port = find_end(plan, "Bahnhof/W1.entry"), find_end(plan, "Bahnhof.outer_west")
        self.assertPose(end, port.x, port.y, port.heading)
        for ref, text in (("Bahnhof.none", "no port"), ("Nothing.end", "unknown"), ("Hauptgleis", "unknown")):
            with self.subTest(ref), self.assertRaisesRegex(ValueError, text):
                find_end(plan, ref)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            find_end(compute(EXAMPLE), "T1.entry")

    def test_matching_straights_respect_the_stock(self):
        catalog = load_catalog("maerklin-c", Path())
        self.assertEqual(matching_straights(376.6, catalog)[0], (Counter({"24188": 2}), 0))
        stock = Counter({"24188": 1, "24094": 2})
        self.assertEqual(matching_straights(376.6, catalog, stock)[0], (Counter({"24188": 1, "24094": 2}), 0.1))
        self.assertEqual(matching_straights(376.6, catalog, Counter({"24188": 1})), [])
        # Further combinations are longer and more exact, special track is never used
        options = matching_straights(500, catalog, tolerance=5)
        self.assertEqual(sorted(options, key=lambda o: o[0].total()), options)
        self.assertEqual(sorted(options, key=lambda o: -abs(o[1])), options)
        self.assertNotIn("24997", {a for parts, _ in options for a in parts})

    def test_spare_parts(self):
        inventory = self.write("3x 24188, 24172", "parts.inventory")
        plan = self.plan("track S {\n 2x 24188, 24094\n}", inventory_path=inventory)
        self.assertEqual(spare_parts(plan), Counter({"24188": 1, "24172": 1, "24094": -1}))

    def test_commands(self):
        projects, stock = EXAMPLE.parents[1], EXAMPLE.parents[2] / "inventories/k-track.inventory"
        demo = projects / "schmugglerhafen" / "layout.track"
        for arguments, expected in (
            (("topology", projects), "== Strandbad"),
            (("clearance", demo, "--below", "80"), "closer than 80 mm (minimum 57 mm)"),
            (("room", demo), "R 360 left"),
            (("feeder", demo), "<- feeder"),
            (("feeder", EXAMPLE), "The track system has no feeder track"),
            (("drive", demo, "Innenoval", "--backwards"), "E3.through, the turnout is set for another track"),
            (("spare", demo, "--inventory", stock), "Inventory: K Track"),
            (("gap", demo, "Bahnhof.outer_west", "Außenoval.start"), "mm"),
            (("fill", "213.9", "--layout", demo), "2206, 2202"),
        ):
            with self.subTest(arguments[0]):
                code, output = self.run_command(*arguments)
                self.assertEqual(code, 0, output)
                self.assertIn(expected, output)
                self.assertEqual(self.run_command(*arguments), (code, output))

    def test_commands_report_unusable_plans(self):
        code, output = self.run_command("topology", self.write("track S {\n 99999\n}"))
        self.assertEqual(code, 1)
        self.assertIn("No answer", output)
        self.assertEqual(self.run_command("gap", EXAMPLE, "Nothing.end", "Bahnhof.east")[0], 2)
        self.assertEqual(self.run_command("drive", EXAMPLE, "Nothing")[0], 2)

    def test_gap_names_straights(self):
        file = self.write("track A {\n start (0, 0)\n 24188\n}\ntrack B {\n start (360, 0)\n 24188\n}")
        code, output = self.run_command("gap", file, "A.end", "B.start")
        self.assertEqual(code, 0)
        self.assertIn("171.7 mm short", output)
        self.assertIn("+0.0 mm  24172", output)


class FeederTest(FileTestCase):
    K_TRACK = 'layout "K" {\n system "maerklin-k"\n}\n'

    def positions(self, content):
        plan = self.plan(self.K_TRACK + content)
        self.assertEqual(self.texts(plan), [])
        return {plan.content.pieces[p.index].id: p for p in feeder_positions(plan)}

    def test_resistance_of_a_ring(self):
        # Two ways around a ring of 12 joints are a parallel circuit: k * (12 - k) / 12
        plan = self.plan(self.K_TRACK + "track R {\n start (0, 0)\n 12x 2231 left\n to R.start\n}")
        links = [(a, b) for (a, _), (b, _) in plan.connections]
        for source in (0, 5):
            values = _resistances(plan.content.pieces, links, list(range(12)), [source], 0.0, 0.0)[source]
            for i, value in enumerate(values):
                k = abs(i - source)
                self.assertAlmostEqual(value, k * (12 - k) / 12)

    def test_resistance_adds_up_along_a_track(self):
        plan = self.plan(self.K_TRACK + "track S {\n 2200\n 2262\n 2200\n}")
        links = [(a, b) for (a, _), (b, _) in plan.connections]
        values = _resistances(plan.content.pieces, links, [0, 1, 2], [0], 1.0, 4.0)[0]
        # 2 joints, half of both straights, the whole turnout
        for value, expected in zip(values, (0, 1 + 0.09 + 0.08445 + 2, 2 + 0.18 + 0.1689 + 4)):
            self.assertAlmostEqual(value, expected)

    def test_middle_of_a_track_is_best(self):
        positions = self.positions("track S {\n 2x 2200, 2290, 2x 2200\n 7391\n}")
        self.assertEqual(len(positions), 5)
        best = next(iter(positions))
        self.assertEqual((best, positions[best].used), ("S/3", True))
        self.assertAlmostEqual(positions[best].score, 0)

    def test_turnouts_on_the_way(self):
        positions = self.positions(
            "track S {\n 2200\n A: 2262\n B: 2262\n C: 2262\n 2200, 2206\n}\ntrack T {\n from B.diverging\n 2200\n}"
        )
        self.assertEqual({k: p.turnouts for k, p in positions.items()}, {"S/1": 3, "S/5": 3, "T/1": 2})
        self.assertAlmostEqual(positions["S/1"].far_length, 180 + 168.9)
        self.assertEqual(positions["T/1"].far_length, 0)

    def test_module_placed_twice_offers_no_position(self):
        positions = self.positions(
            "module M {\n port a = T.start\n port b = T.end\n track T {\n 2200\n }\n}\n"
            "place A = M at (0, 0)\nplace B = M.a at A.b\ntrack S {\n from B.b\n 2200\n}"
        )
        self.assertEqual(list(positions), ["S/1"])

    def test_separate_networks_are_rated_on_their_own(self):
        positions = self.positions("track A {\n start (0, 0)\n 3x 2200\n}\ntrack B {\n start (0, 500)\n 2200\n}")
        self.assertEqual({k: p.network for k, p in positions.items()}, {"A/2": 0, "A/1": 0, "A/3": 0, "B/1": 1})
        self.assertEqual(positions["B/1"].score, 0)


class CheckTest(FileTestCase):
    def test_gap_at_the_end_names_a_matching_straight(self):
        plan = self.plan("track A {\n start (0, 0)\n 24188\n to B.start\n}\ntrack B {\n start (360, 0)\n 24188\n}")
        self.assertIn("Fits: 24172", self.texts(plan)[0])

    def test_gap_before_a_curve_names_the_position(self):
        source = EXAMPLE.parent / "modules" / "durchgangsbahnhof.track"
        plan = self.plan(source.read_text(encoding="utf-8").replace("3x 24188", "2x 24188"))
        self.assertRegex(self.texts(plan)[0], r"insert before the track piece in line \d+: 24188")

    def test_overlap_and_levels(self):
        source = "track A {\n start (0, 0)\n 24188\n}\ntrack B {\n start (94, -94) heading 90\n %s\n 24188\n}"
        self.assertIn("overlap", self.texts(self.plan(source % ""))[0])
        self.assertEqual(self.texts(self.plan(source % "level 1")), [])

    def test_parallel_tracks_too_close(self):
        source = "track A {\n start (0, 0)\n 3x 24188\n}\ntrack B {\n start (0, %s)\n %s\n 3x 24188\n}"
        warnings = self.texts(self.plan(source % (50, "")), "warning")
        self.assertEqual(len(warnings), 1)
        self.assertIn("only 50 mm apart, minimum 64.3 mm", warnings[0])
        self.assertEqual(self.texts(self.plan(source % (64.3, "")), "warning"), [])
        self.assertEqual(self.texts(self.plan(source % (50, "level 1")), "warning"), [])

    def test_clearance_next_to_turnouts(self):
        source = "track A {\n T: %s\n 5x 24188\n}\ntrack B {\n from T.diverging\n %s\n 4x 24188\n}"
        # Branches start close together, that alone is no problem.
        self.assertEqual(self.texts(self.plan(source % ("24611", "24224 right")), "warning"), [])
        # Curving back at once leaves the slim turnout only 49.5 mm of spacing.
        warnings = self.texts(self.plan(source % ("24711", "24912 right")), "warning")
        self.assertEqual(len(warnings), 1)
        self.assertRegex(warnings[0], r"only (49|50) mm apart")

    def test_clip_on_buffer_stop(self):
        source = 'layout "K" {\n system "maerklin-k"\n}\ntrack S {\n start (0, 0)\n 2200\n%s}'
        plain, stopped = self.plan(source % ""), self.plan(source % " 7391\n")
        self.assertEqual([m.text for m in stopped.messages], ["1 open track end"])
        self.assertEqual(stopped.size(), plain.size())
        self.assertEqual(stopped.content.nodes[0].length, 180)
        self.assertEqual([p["clipOn"] for p in stopped.to_dict()["pieces"]], [False, True])
        self.assertIn("No track piece may follow", self.texts(self.plan(source % " 7391\n 2200\n"))[0])

    def test_track_end_connected_twice(self):
        plan = self.plan("track A {\n 24188\n}\ntrack B {\n from A.end\n 24188\n}\ntrack C {\n from A.end\n 24172\n}")
        self.assertIn("more than once", self.texts(plan)[0])

    def test_board_includes_the_roadbed(self):
        source = 'layout "X" {\n board 200 x 100\n}\ntrack S {\n start (5, %d)\n 24188\n}'
        self.assertIn("outside the board", self.texts(self.plan(source % 10), "warning")[0])
        self.assertEqual(self.texts(self.plan(source % 50), "warning"), [])


class BuildCheckTest(FileTestCase):
    def build(self, pieces, stock):
        inventory = self.write(stock, "parts.inventory")
        return self.plan("track S {\n" + pieces + "\n}", inventory_path=inventory)

    def test_example_needs_one_substitution(self):
        plan = compute(EXAMPLE, EXAMPLE.parent / "attic.inventory", (2500, 1050))
        self.assertTrue(plan.valid)
        self.assertEqual(dict(plan.parts_check.substitutions), {("24188", ("24094", "24094")): 1})

    def test_groups_and_imports_add_up(self):
        self.write("group Club {\n 2x 24188 # borrowed\n}", "club.inventory")
        plan = self.build("4x 24188", 'import "club.inventory"\ninventory "Mine" {\n}\ngroup Box {\n 24188\n}\n24188')
        self.assertEqual(plan.inventory.stock["24188"], 4)
        self.assertEqual(self.texts(plan), [])
        self.assertEqual(plan.parts_list()[0]["available"], 4)

    def test_missing_parts(self):
        plan = self.build("3x 24188\n24230 left", "24188")
        self.assertFalse(plan.valid)
        self.assertEqual(dict(plan.parts_check.missing), {"24188": 2, "24230": 1})
        self.assertIn("Inventory lacks 2 x 24188 (Straight 188.3 mm): 3 needed, 1 available", self.texts(plan))

    def test_curves_are_replaced_within_the_same_radius(self):
        self.assertTrue(self.build("24230 left", "24224, 24206").valid)
        self.assertFalse(self.build("24230 left", "2x 24115").valid)

    def test_pieces_needed_elsewhere_are_not_spare(self):
        self.assertFalse(self.build("24360, 24188", "24188, 24172").valid)

    def test_search_revises_a_first_choice(self):
        # 100 = 30 + 70 is tried first but uses up the 30 needed for 80 = 30 + 50.
        lengths = "\n".join(
            f'{n} = {{ kind = "straight", group = "s", name = "S", length = {n}.0 }}' for n in (30, 50, 70, 80, 100)
        )
        self.write(f'name = "Test"\ngauge = 16.5\nroadbed_width = 40\n[articles]\n{lengths}', "test.toml")
        inventory = self.write("30, 70, 3x 50", "parts.inventory")
        plan = self.plan('layout "X" {\n system "test.toml"\n}\ntrack S {\n 100, 80\n}', inventory_path=inventory)
        self.assertEqual(self.texts(plan), [])
        self.assertEqual(set(plan.parts_check.substitutions), {("100", ("50", "50")), ("80", ("30", "50"))})
        self.assertEqual([(p["article"], p["count"]) for p in plan.remaining_stock()], [("70", 1)])

    def test_uncoupler_is_not_replaced_by_plain_track(self):
        self.assertFalse(self.build("24997", "24094").valid)
        self.assertFalse(self.build("24094", "24997").valid)

    def test_remaining_stock(self):
        def rest(plan):
            return {p["article"]: p["count"] for p in plan.remaining_stock()}

        self.assertEqual(rest(self.build("2x 24188", "3x 24188, 24172")), {"24188": 1, "24172": 1})
        self.assertEqual(rest(self.build("2x 24188", "2x 24188")), {})
        self.assertIsNone(self.track("24188").remaining_stock())

    def test_inventory_errors(self):
        plan = self.build("24188", "24188 left\ngroup A {\n group B {\n}")
        self.assertEqual([m.source.line for m in plan.messages if m.severity == "error"], [1, 3])
        self.assertIsNone(plan.parts_check)
        self.assertEqual(len(plan.content.pieces), 1)

    def test_different_track_system(self):
        plan = self.build("24188", 'inventory "K" {\n system "maerklin-k"\n}\n24188')
        self.assertIn('"maerklin-k"', self.texts(plan)[0])

    def test_size(self):
        source = "track S {\n 24188\n}"
        self.assertEqual(self.plan(source, max_size=(189, 40)).valid, True)
        rotated = self.plan(source, max_size=(40, 189))
        self.assertTrue(rotated.valid)
        self.assertIn("rotated by 90°", "\n".join(self.texts(rotated, "info")))
        self.assertIn("8.3 mm too wide, 10.0 mm too deep", self.texts(self.plan(source, max_size=(180, 30)))[0])


def page_data(page):
    """Data embedded in a page."""
    return json.loads(page.split('<script type="application/json" id="data">')[1].split("</script>")[0])


class SiteTest(FileTestCase):
    def test_every_layout_gets_a_page(self):
        for folder in ("a", "b", ".hidden"):
            (self.folder / folder).mkdir()
        self.write('layout "First" {\n}\ntrack S {\n 24188\n}', "a/layout.track")
        self.write('layout "Second" {\n}\ntrack S {\n 2x 24188\n}', "b/two.track")
        self.write("module M {\n}", "b/module.track")
        self.write('layout "Hidden" {\n}', ".hidden/three.track")
        files = Site(self.folder).files()
        self.assertEqual({f for f in files if f.endswith(".html")}, {"index.html", "a.html", "b-two.html"})
        self.assertEqual(files["index.html"], files["a.html"])
        data = page_data(files["b-two.html"])
        self.assertEqual((data["page"], data["file"], data["plan"]["title"]), ("b-two.html", "b/two.track", "Second"))
        self.assertEqual(len(data["plan"]["pieces"]), 2)
        self.assertEqual([entry["page"] for entry in data["layouts"]], ["a.html", "b-two.html"])

    def test_page_names_are_unique(self):
        names = page_names(["index.track", "a.track", "A/layout.track", "a-b.track", "a/b.track", "layout.track"])
        self.assertEqual(
            list(names.values()), ["index-2.html", "a.html", "A-2.html", "a-b.html", "a-b-2.html", "layout.html"]
        )

    def test_texts_cannot_break_the_page(self):
        text = "</script><b> & {{data}}"
        page = Site(self.write(f'layout "{text}" {{\n}}\ntrack S {{\n 24188\n}}')).files()["plan.html"]
        self.assertEqual(page_data(page)["plan"]["title"], text)
        self.assertIn("<title>&lt;/script&gt;&lt;b&gt; &amp; {{data}}</title>", page)
        self.assertEqual(page.count("</script>"), 2)

    def test_live_code_only_on_request(self):
        path = self.write("track S {\n 24188\n}")
        static, live = Site(path).files(), Site(path, live=True).files()
        self.assertEqual(set(live) - set(static), {"live.js"})
        self.assertIn('src="live.js"', live["index.html"])
        for name, content in static.items():
            self.assertNotIn("live.js", content, name)
            self.assertNotIn("EventSource", content, name)
        folder = EXAMPLE.parents[2] / "trackplan" / "web"
        self.assertEqual(set(live) - {"plan.html"}, {p.name for p in folder.iterdir()})

    def test_pages_work_in_a_subfolder(self):
        files = Site(self.write("track S {\n 24188\n}"), live=True).files()
        links = re.findall(r'(?:src|href)="([^"]*)"', files["index.html"])
        self.assertEqual({link for link in links if not link.startswith("data:")} - set(files), set())

    def test_build_removes_only_its_own_old_pages(self):
        self.write('layout "One" {\n}', "one.track")
        second = self.write('layout "Two" {\n}', "two.track")
        output = self.folder / "output"
        self.assertEqual(self.run_command("build", self.folder, "--output", output)[0], 0)
        self.write("<html></html>", "output/own.html")
        second.unlink()
        self.assertEqual(self.run_command("build", self.folder, "--output", output)[0], 0)
        self.assertEqual({p.name for p in output.glob("*.html")}, {"index.html", "one.html", "own.html"})

    def test_build_does_not_publish_broken_layouts(self):
        output = self.folder / "output"
        code, text = self.run_command("build", self.write("track S {\n 24188"), "--output", output)
        self.assertEqual(code, 1)
        self.assertIn("Nothing written", text)
        self.assertFalse(output.exists())

    def test_inventory_folder_selects_by_track_system(self):
        stock = self.folder / "stock"
        stock.mkdir()
        self.write('inventory "C" {\n system "maerklin-c"\n}\n3x 24188', "stock/c.inventory")
        self.write('inventory "K" {\n system "maerklin-k"\n}\n2200', "stock/k.inventory")
        c = self.write('layout "C" {\n}\ntrack S {\n 24188\n}', "c.track")
        k = self.write('layout "K" {\n system "maerklin-k"\n}\ntrack S {\n 2200\n}', "k.track")
        state = LayoutState(c, stock)
        self.assertEqual(state.data["remainingStock"][0]["count"], 2)
        self.assertEqual(LayoutState(k, stock).data["inventory"], "K")
        self.assertFalse(state.refresh())
        (stock / "c.inventory").unlink()
        self.assertTrue(state.refresh())
        self.assertIsNone(state.data["remainingStock"])
        self.assertEqual([m for m in state.data["messages"] if m["severity"] == "error"], [])

    def test_folder_without_layouts(self):
        with self.assertRaisesRegex(ValueError, "No .track file"):
            Site(self.folder)


class LiveTest(FileTestCase):
    def start(self, path, inventory=None):
        """Address of a running preview and a function that waits for the next event."""
        output = self.folder / "output"
        server = create_server(path, "127.0.0.1", 0, output, inventory)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        stream = urllib.request.urlopen(f"{url}/live", timeout=5)
        self.addCleanup(stream.close)

        def changed():
            while not stream.readline().startswith(b"data: "):
                pass

        changed()
        time.sleep(0.05)
        return url, changed

    def get(self, url):
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.read().decode()

    def test_changes_are_announced_and_syntax_errors_keep_the_drawing(self):
        self.write("track S {\n 24188\n}")
        url, changed = self.start(self.folder / "plan.track", self.write("24188", "parts.inventory"))
        self.assertEqual(len(page_data(self.get(url))["plan"]["pieces"]), 1)

        def after(content, name="plan.track"):
            self.write(content, name)
            changed()
            return page_data(self.get(f"{url}/plan.html"))["plan"]

        plan = after("track S {\n 3x 24188\n}")
        self.assertEqual(len(plan["pieces"]), 3)
        self.assertIn("Inventory lacks 2 x 24188", plan["messages"][-1]["text"])
        self.assertEqual(after("3x 24188", "parts.inventory")["partsList"][0]["available"], 3)
        plan = after("track S {\n 3x broken\n}")
        self.assertTrue(plan["syntaxError"])
        self.assertEqual(len(plan["pieces"]), 3)

    def test_added_and_removed_layouts(self):
        self.write('layout "First" {\n}', "one.track")
        with mock.patch("trackplan.server.SCAN_SECONDS", 0.1):
            url, changed = self.start(self.folder)
            new = self.write('layout "Second" {\n}', "two.track")
            changed()
            self.assertEqual(len(page_data(self.get(f"{url}/one.html"))["layouts"]), 2)
            self.get(f"{url}/two.html")
            new.unlink()
            changed()
            while (self.folder / "output" / "two.html").exists():
                changed()
        with self.assertRaises(urllib.error.HTTPError):
            self.get(f"{url}/two.html")

    def test_only_generated_files_are_served(self):
        self.write("secret", "secret.txt")
        url, _ = self.start(self.write("track S {\n 24188\n}"))
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/../plan.track"):
            with self.subTest(path), self.assertRaises(urllib.error.HTTPError):
                self.get(url + path)


if __name__ == "__main__":
    unittest.main()
