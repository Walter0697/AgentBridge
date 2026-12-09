import unittest
import app

class Mailbox(unittest.TestCase):
    def test_lifecycle(self):
        app.identity.set("dot")
        req = app.create_request("test", "instructions", "specialist", [{"type":"url","value":"https://example.com"}])
        rid = req["id"]
        self.assertEqual(req["refs"][0]["type"], "url")
        with self.assertRaises(ValueError):
            app.accept_request(rid)
        app.identity.set("specialist")
        app.accept_request(rid)
        with self.assertRaises(ValueError):
            app.accept_request(rid)
        app.submit_response(rid, "answer")
        with self.assertRaises(ValueError):
            app.acknowledge_response(rid)
        app.identity.set("dot")
        self.assertEqual(app.get_request(rid)["response"], "answer")
        self.assertIsNotNone(app.acknowledge_response(rid)["acknowledged"])
        app.identity.set("unrelated")
        with self.assertRaises(ValueError):
            app.get_request(rid)

if __name__ == "__main__":
    unittest.main()
