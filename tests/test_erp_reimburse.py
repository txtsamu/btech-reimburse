import contextlib
import datetime as dt
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import automation.erp_reimburse_runner as runner
import erp_reimburse as tool


def make_xlsx(sheet_name, cells):
    """Build a minimal xlsx with shared strings; cells is {(row, col_letter): text}."""
    rows = {}
    for (row, col), value in cells.items():
        rows.setdefault(row, []).append((col, value))
    shared = []
    shared_index = {}
    row_xml = []
    for row in sorted(rows):
        cells_xml = []
        for col, value in sorted(rows[row], key=lambda item: (len(item[0]), item[0])):
            if value not in shared_index:
                shared_index[value] = len(shared)
                shared.append(value)
            cells_xml.append(
                f'<c r="{col}{row}" t="s"><v>{shared_index[value]}</v></c>'
            )
        row_xml.append(f'<row r="{row}">' + "".join(cells_xml) + "</row>")
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>' + "".join(row_xml) + "</sheetData></worksheet>"
    )
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{value}</t></si>" for value in shared)
        + "</sst>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        archive.writestr("xl/sharedStrings.xml", shared_xml)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


class BuildContentTests(unittest.TestCase):
    def test_wfo_explanation_matches_filed_record(self):
        shifts = {
            "Shift 1": [6, 19, 20],
            "Shift 2": [26, 27],
            "Shift 3": [1, 7, 14, 15, 21, 22, 28, 29],
        }
        self.assertEqual(
            tool.build_wfo_explanation(12, shifts),
            "Transportasi WFO - 13 Hari\n\n"
            "Shift 1: 3 hari (Des 6, 19, 20)\n"
            "Shift 2: 2 hari (Des 26, 27)\n"
            "Shift 3: 8 hari (Des 1, 7, 14, 15, 21, 22, 28, 29)",
        )

    def test_meal_explanation_matches_filed_record(self):
        shifts = {
            "Shift 1": [6, 19, 20],
            "Shift 2": [26, 27],
            "Shift 3": [1, 7, 14, 15, 21, 22, 28, 29],
        }
        self.assertEqual(
            tool.build_meal_explanation(12, shifts),
            "Shift 2: 2 days (Des 26, 27)\n"
            "Shift 3: 8 days (Des 1, 7, 14, 15, 21, 22, 28, 29)\n\n"
            "10 x 40.000=400.000",
        )

    def test_parse_schedule_with_shifted_day_columns(self):
        cells = {
            (1, "A"): "No",
            (1, "B"): "Nama",
            (1, "D"): "Spesialisasi",
        }
        for offset, day in enumerate(range(1, 31)):
            col_num = 5 + offset  # starts at column E
            letters = ""
            n = col_num
            while n:
                n, rem = divmod(n - 1, 26)
                letters = chr(65 + rem) + letters
            cells[(1, letters)] = str(day)
        cells.update(
            {
                (7, "A"): "1",
                (7, "B"): "Tassamu Akhsan Nugroho",
                (7, "E"): "Shift 3",
                (7, "F"): "OFF",
                (7, "G"): "Shift 2",
                (7, "H"): "Shift 1",
                (7, "I"): "Standby",
                (7, "AH"): "Shift 3",
            }
        )
        parsed = tool.parse_schedule(
            make_xlsx("September", cells), 2026, 9, "Tassamu Akhsan Nugroho"
        )
        self.assertEqual(parsed["sheet"], "September")
        self.assertEqual(parsed["employee_row"], 7)
        self.assertEqual(parsed["shift_days"]["Shift 1"], [4])
        self.assertEqual(parsed["shift_days"]["Shift 2"], [3])
        self.assertEqual(parsed["shift_days"]["Shift 3"], [1, 30])
        self.assertEqual(parsed["other"], {"OFF": 1, "Standby": 1, "(blank)": 24})

    def test_load_cookies_and_domain_match(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
            handle.write("# Netscape HTTP Cookie File\n")
            handle.write("erp.example.test\tFALSE\t/\tFALSE\t0\tsession_id\tabc\n")
            handle.write("#HttpOnly_.sharepoint.com\tTRUE\t/\tTRUE\t0\tFedAuth\txyz\n")
            path = handle.name
        try:
            cookies = tool.load_cookies(path)
            session = tool.CookieSession(cookies)
            erp_header = session.cookie_header("https://erp.example.test/web")
            sp_header = session.cookie_header("https://tenant.sharepoint.com/file")
            self.assertEqual(erp_header, "session_id=abc")
            self.assertEqual(sp_header, "FedAuth=xyz")
        finally:
            os.unlink(path)


class FakeErpHandler(http.server.BaseHTTPRequestHandler):
    records = {}
    next_id = 101
    workbook = b""
    requests_seen = []

    def log_message(self, format, *args):
        return

    def _send(self, status, body, headers=None):
        self.send_response(status)
        data = body if isinstance(body, bytes) else body.encode()
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/file.xlsx"):
            if "sp_session=ok" not in self.headers.get("Cookie", ""):
                self._send(200, b"<html>login</html>", {"Content-Type": "text/html"})
                return
            self._send(
                200,
                self.workbook,
                {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
            )
            return
        if "download=1" not in self.path:
            self._send(404, b"not found")
            return
        if "sp_session=ok" not in self.headers.get("Cookie", ""):
            self._send(200, b"<html>login</html>", {"Content-Type": "text/html"})
            return
        self._send(302, b"", {"Location": "/file.xlsx"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        method = self.path.rsplit("/", 1)[-1]
        params = payload.get("params", {})
        args = params.get("args", [])
        kwargs = params.get("kwargs", {})
        if "odoo_session=ok" not in self.headers.get("Cookie", ""):
            self._send(
                200,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "error": {
                            "code": 100,
                            "message": "Odoo Session Expired",
                            "data": {"name": "odoo.http.SessionExpiredException", "message": "Session expired"},
                        },
                    }
                ),
                {"Content-Type": "application/json"},
            )
            return
        model = params.get("model")
        result = None
        if model == "hr.employee":
            result = [{"id": 268, "name": tool.DEFAULT_NAME}]
        elif model == "bt_personal_act.category_reimburse":
            result = [
                {"id": 4, "category_name": "Transportasi WFO"},
                {"id": 5, "category_name": "Meal Allowance"},
            ]
        elif model == "res.currency":
            result = [{"id": 12, "name": "IDR"}]
        elif model == "bt_personal_act.reimburse":
            if method == "search_read":
                domain = args[0]
                rows = list(self.records.values())
                if domain:
                    if domain[-1][0] == "id":
                        wanted = domain[-1][2]
                        rows = [row for row in rows if row["id"] == wanted]
                    else:
                        # Non-empty existing-record guard queries return no rows.
                        rows = []
                result = rows
            elif method == "create":
                values = args[0]
                record_id = self.next_id
                type(self).next_id += 1
                record = dict(values)
                record.update(
                    {
                        "id": record_id,
                        "category_id": [
                            values["category_id"],
                            "Transportasi WFO" if values["category_id"] == 4 else "Meal Allowance",
                        ],
                        "periodic": "January 2027",
                        "status": "belum_diverifikasi",
                    }
                )
                self.records[record_id] = record
                result = record_id
        self._send(200, json.dumps({"jsonrpc": "2.0", "result": result}), {"Content-Type": "application/json"})


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        cells = {
            (1, "A"): "No",
            (1, "B"): "Nama",
            (1, "G"): "1",
            (1, "H"): "2",
            (8, "A"): "7",
            (8, "B"): tool.DEFAULT_NAME,
            (8, "G"): "Shift 3",
            (8, "H"): "Shift 2",
        }
        FakeErpHandler.workbook = make_xlsx("Desember", cells)
        FakeErpHandler.records = {}
        FakeErpHandler.next_id = 101
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeErpHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.cookie_file = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        self.cookie_file.write(
            "# Netscape HTTP Cookie File\n"
            f"127.0.0.1\tFALSE\t/\tFALSE\t0\tsp_session\tok\n"
            f"127.0.0.1\tFALSE\t/\tFALSE\t0\todoo_session\tok\n"
        )
        self.cookie_file.close()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        os.unlink(self.cookie_file.name)

    def run_cli(self, extra):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = tool.main(
                [
                    "--cookies",
                    self.cookie_file.name,
                    "--sp-url",
                    self.base + "/share?e=x",
                    "--odoo-url",
                    self.base,
                    "--month",
                    "2026-12",
                    "--date",
                    "2026-12-29",
                    "--json",
                ]
                + extra
            )
        return code, output.getvalue()

    def test_dry_run_then_submit_and_duplicate_guard(self):
        code, output = self.run_cli(["--dry-run"])
        self.assertEqual(code, 0, output)
        data = json.loads(output)
        self.assertEqual([plan["category"] for plan in data["planned"]], ["Transportasi WFO", "Meal Allowance"])
        self.assertEqual(data["planned"][0]["days"], 2)
        self.assertEqual(data["planned"][0]["amount"], 80000)
        self.assertEqual(data["planned"][1]["days"], 2)
        self.assertEqual(data["planned"][1]["amount"], 80000)
        self.assertEqual(FakeErpHandler.records, {})

        code, output = self.run_cli(["--submit"])
        self.assertEqual(code, 0, output)
        data = json.loads(output)
        self.assertEqual([item["id"] for item in data["created"]], [101, 102])
        self.assertEqual(len(FakeErpHandler.records), 2)
        wfo = FakeErpHandler.records[101]
        meal = FakeErpHandler.records[102]
        self.assertEqual(wfo["category_id"][0], 4)
        self.assertTrue(wfo["is_reimburse_wfo"])
        self.assertFalse(wfo["external"])
        self.assertEqual(wfo["total_wfo"], 2)
        self.assertEqual(wfo["amount"], 80000)
        self.assertEqual(meal["category_id"][0], 5)
        self.assertEqual(meal["external"], self.base + "/share?e=x")
        self.assertEqual(meal["total_wfo"], 0)
        self.assertEqual(meal["amount"], 80000)

    def test_expired_cookie_message(self):
        with open(self.cookie_file.name, "w") as handle:
            handle.write(
                "# Netscape HTTP Cookie File\n"
                "127.0.0.1\tFALSE\t/\tFALSE\t0\tsp_session\tok\n"
                "127.0.0.1\tFALSE\t/\tFALSE\t0\todoo_session\tbad\n"
            )
        code, output = self.run_cli(["--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("ERP session expired", output)

    def test_require_complete_rejects_blank_days(self):
        code, output = self.run_cli(["--dry-run", "--require-complete"])
        self.assertEqual(code, 2)
        self.assertIn("is incomplete; blank days:", output)


class FakeDateTime(dt.datetime):
    current = dt.datetime(2027, 1, 31, 4, 0, tzinfo=dt.timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current


class RunnerTests(unittest.TestCase):
    def test_summarize_schedule_counts_and_blanks(self):
        cells = {
            (1, "B"): "Nama",
            (8, "B"): tool.DEFAULT_NAME,
        }
        for day in range(1, 32):
            cells[(1, _column_letter(6 + day))] = str(day)
        cells[(8, "G")] = "Shift 1"
        cells[(8, "H")] = "Shift 2"
        cells[(8, "I")] = "Shift 3"
        cells[(8, "J")] = "OFF"
        workbook = make_xlsx("Januari", cells)
        parsed = tool.parse_schedule(
            workbook, 2027, 1, tool.DEFAULT_NAME, explicit_sheet="Januari"
        )
        summary = runner.summarize_schedule(parsed, 2027, 1)
        self.assertEqual(summary["wfo_days"], 3)
        self.assertEqual(summary["meal_days"], 2)
        self.assertEqual(summary["last_filled_day"], 4)
        self.assertEqual(summary["blank_days"], list(range(5, 32)))

    def test_submit_skips_when_year_or_day_mismatch(self):
        config = {
            "sp_url": "https://sp.example/share",
            "odoo_url": "https://erp.example",
            "schedule_year": 2027,
        }
        for current in (
            dt.datetime(2026, 12, 31, 4, 0, tzinfo=dt.timezone.utc),
            dt.datetime(2027, 1, 30, 4, 0, tzinfo=dt.timezone.utc),
        ):
            FakeDateTime.current = current
            with mock.patch.object(runner, "dt", types.SimpleNamespace(datetime=FakeDateTime)), mock.patch.object(
                runner, "refresh_sessions"
            ) as refresh:
                self.assertEqual(runner.submit_reimbursement(config), 0)
                refresh.assert_not_called()

    def test_submit_on_last_day_runs_guarded_tool_and_removes_cookie(self):
        FakeDateTime.current = dt.datetime(2027, 1, 31, 4, 0, tzinfo=dt.timezone.utc)
        config = {
            "sp_url": "https://sp.example/share",
            "odoo_url": "https://erp.example",
            "schedule_year": 2027,
        }
        cookie = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        cookie.close()
        proc = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(
                {"created": [], "message": "No reimbursement records were created."}
            ),
            stderr="",
        )
        output = io.StringIO()
        with mock.patch.object(runner, "dt", types.SimpleNamespace(datetime=FakeDateTime)), mock.patch.object(
            runner, "refresh_sessions"
        ) as refresh, mock.patch.object(
            runner, "extract_cookies", return_value=cookie.name
        ), mock.patch.object(runner, "run_tool", return_value=proc) as run_tool, contextlib.redirect_stdout(
            output
        ):
            code = runner.submit_reimbursement(config)
        self.assertEqual(code, 0)
        self.assertIn("No reimbursement records were created.", output.getvalue())
        refresh.assert_called_once_with(config)
        self.assertFalse(os.path.exists(cookie.name))
        extra = run_tool.call_args[0][2]
        self.assertIn("--submit", extra)
        self.assertIn("--require-complete", extra)
        self.assertEqual(extra[extra.index("--month") + 1], "2027-01")
        self.assertEqual(extra[extra.index("--date") + 1], "2027-01-31")

    def test_check_prints_only_when_snapshot_changes(self):
        cells = {
            (1, "B"): "Nama",
            (8, "B"): tool.DEFAULT_NAME,
            (1, "G"): "1",
            (1, "H"): "2",
            (8, "G"): "Shift 1",
            (8, "H"): "Shift 3",
        }
        workbook = make_xlsx("Januari", cells)
        config = {
            "sp_url": "https://sp.example/share",
            "odoo_url": "https://erp.example",
            "employee_name": tool.DEFAULT_NAME,
            "schedule_year": 2027,
        }
        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = os.path.join(tmp, "cookies.txt")
            open(cookie_path, "w").close()
            with mock.patch.object(runner, "refresh_sessions"), mock.patch.object(
                runner, "extract_cookies", return_value=cookie_path
            ), mock.patch.object(
                runner.tool, "load_cookies", return_value=[]
            ), mock.patch.object(
                runner.tool, "CookieSession", return_value=object()
            ), mock.patch.object(
                runner.tool, "download_schedule", return_value=workbook
            ):
                first = io.StringIO()
                with contextlib.redirect_stdout(first):
                    self.assertEqual(runner.check_schedule(config, tmp), 0)
                second = io.StringIO()
                with contextlib.redirect_stdout(second):
                    self.assertEqual(runner.check_schedule(config, tmp), 0)
            self.assertIn(
                "Schedule updated for 2027-01 (sheet Januari): "
                "Transportasi WFO 2 day(s), Meal Allowance 1 day(s), "
                "last filled day 2, 29 blank day(s).",
                first.getvalue(),
            )
            self.assertEqual(second.getvalue(), "")
            self.assertTrue(os.path.isfile(os.path.join(tmp, "2027-01.json")))


def _column_letter(number):
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


if __name__ == "__main__":
    unittest.main()
