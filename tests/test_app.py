import unittest
from io import BytesIO

from app import app


class DatasetAuditApiTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def upload(self, path, content, **fields):
        return self.client.post(
            path,
            data={"file": (BytesIO(content), "sample.csv"), **fields},
            content_type="multipart/form-data",
        )

    def test_demo_is_reproducible_without_numeric_identifier_false_positives(self):
        first = self.client.get("/api/demo")
        second = self.client.get("/api/demo")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json, second.json)
        self.assertEqual(first.json["dataset"]["rows"], 488)
        self.assertEqual(first.json["metrics"]["duplicate_rows"], 8)
        age_groups = next(group for group in first.json["groups"] if group["name"] == "age")
        self.assertTrue(age_groups["binned"])
        self.assertEqual(len(age_groups["groups"]), 4)
        self.assertFalse(
            any("Possible identifier: annual_income" == issue["title"] for issue in first.json["issues"])
        )
        self.assertFalse(
            any("Possible identifier: requested_amount" == issue["title"] for issue in first.json["issues"])
        )

    def test_uploaded_csv_reports_missingness_and_group_outcome_gap(self):
        rows = ["group,score,outcome"]
        rows.extend(f"A,{index},yes" for index in range(10))
        rows.extend(f"B,{'' if index == 0 else index},no" for index in range(10))
        csv = ("\n".join(rows) + "\n").encode()

        inspected = self.upload("/api/inspect", csv)
        analyzed = self.upload("/api/analyze", csv, target="outcome")

        self.assertEqual(inspected.status_code, 200)
        self.assertEqual(inspected.json["suggested_target"], "outcome")
        self.assertEqual(analyzed.status_code, 200)
        self.assertEqual(analyzed.json["metrics"]["missing_cells"], 1)
        self.assertTrue(
            any("outcome gap" in issue["title"].lower() for issue in analyzed.json["issues"])
        )

    def test_rejects_csv_without_enough_columns(self):
        response = self.upload("/api/analyze", b"value\n1\n2\n", target="value")

        self.assertEqual(response.status_code, 400)
        self.assertIn("at least two columns", response.json["error"])


if __name__ == "__main__":
    unittest.main()
