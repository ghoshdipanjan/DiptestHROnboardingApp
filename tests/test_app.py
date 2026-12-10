import base64
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

from app import create_app


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "DATABASE": os.path.join(self.directory.name, "test.sqlite3"),
            "HR_USERNAME": "test",
            "HR_PASSWORD": "password",
            "PAYROLL_URL": "https://payroll.example.test/people",
            "PAYROLL_TOKEN": "test-token",
        })
        self.client = self.app.test_client()
        credentials = base64.b64encode(b"test:password").decode()
        self.headers = {"Authorization": "Basic " + credentials}
        self.person = {
            "name": "Alex Smith", "email": "alex@example.test", "worker_type": "Employee",
            "department": "Operations", "manager": "Sam", "job_title": "Analyst",
            "start_date": "2027-01-15",
        }

    def tearDown(self):
        self.directory.cleanup()

    def create_person(self):
        return self.client.post("/api/people", json=self.person, headers=self.headers)

    def test_authentication_and_cross_origin_protection(self):
        self.assertEqual(self.client.get("/api/people").status_code, 401)
        headers = dict(self.headers, Origin="https://attacker.example")
        self.assertEqual(self.client.post("/api/people", json=self.person, headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/people", data="{}", headers=self.headers).status_code, 415)

    def test_create_update_list_and_validation(self):
        response = self.create_person()
        self.assertEqual(response.status_code, 201)
        person_id = response.json["id"]
        self.assertEqual(self.client.get("/api/people", headers=self.headers).json[0]["manager"], "Sam")
        updated = dict(self.person, manager="Taylor", worker_type="Contractor")
        response = self.client.put(f"/api/people/{person_id}", json=updated, headers=self.headers)
        self.assertEqual(response.json["manager"], "Taylor")
        self.assertEqual(response.json["payroll_status"], "not sent")
        for field, value in (("email", "bad"), ("start_date", "2027-02-30"), ("worker_type", "Other")):
            response = self.client.post("/api/people", json=dict(self.person, **{field: value}), headers=self.headers)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.put("/api/people/999", json=updated, headers=self.headers).status_code, 404)

    def test_integration_success_failure_and_configuration(self):
        person_id = self.create_person().json["id"]
        path = f"/api/people/{person_id}/sync/"
        self.assertEqual(self.client.post(path + "identity", json={}, headers=self.headers).status_code, 503)
        self.assertEqual(self.client.post(path + "unknown", json={}, headers=self.headers).status_code, 404)
        with patch("app.build_opener") as opener:
            opener.return_value.open.side_effect = URLError("unavailable")
            self.assertEqual(self.client.post(path + "payroll", json={}, headers=self.headers).status_code, 502)
            opener.return_value.open.side_effect = None
            opener.return_value.open.return_value.__enter__.return_value.status = 200
            response = self.client.post(path + "payroll", json={}, headers=self.headers)
            self.assertEqual(response.json["payroll_status"], "sent")
            outbound = opener.return_value.open.call_args.args[0]
            self.assertEqual(outbound.get_header("Authorization"), "Bearer " + self.app.config["PAYROLL_TOKEN"])
            self.assertIn(b'"name": "Alex Smith"', outbound.data)
        response = self.client.put(f"/api/people/{person_id}", json=self.person, headers=self.headers)
        self.assertEqual(response.json["payroll_status"], "not sent")

    def test_change_during_sync_is_not_marked_sent(self):
        person_id = self.create_person().json["id"]
        with patch("app.build_opener") as opener:
            response_context = opener.return_value.open.return_value
            response_context.__enter__.return_value.status = 200

            def change_record(*args, **kwargs):
                with sqlite3.connect(self.app.config["DATABASE"]) as connection:
                    connection.execute("UPDATE people SET manager=? WHERE id=?", ("New manager", person_id))
                return response_context

            opener.return_value.open.side_effect = change_record
            response = self.client.post(f"/api/people/{person_id}/sync/payroll", json={}, headers=self.headers)
        self.assertEqual(response.json["manager"], "New manager")
        self.assertEqual(response.json["payroll_status"], "not sent")

    def test_credentials_must_be_configured(self):
        self.app.config["HR_PASSWORD"] = ""
        self.assertEqual(self.client.get("/", headers=self.headers).status_code, 503)

    def test_assistant_counts_records(self):
        self.create_person()
        response = self.client.post("/api/assistant", json={"message": "How many people?"}, headers=self.headers)
        self.assertIn("1 person", response.json["reply"])
        self.assertEqual(self.client.post("/api/assistant", json={"message": ""}, headers=self.headers).status_code, 400)


if __name__ == "__main__":
    unittest.main()
