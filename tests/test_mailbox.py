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

    def test_workspace_isolation(self):
        try:
            for owner in ("alice", "bob"):
                for name in ("dot", "specialist"):
                    app.run("INSERT INTO participants(owner,name,token_hash) VALUES (?,?,?)",(owner,name,owner+name))
            app.workspace.set("alice")
            app.identity.set("dot")
            req=app.create_request("private","secret","specialist")
            app.workspace.set("bob")
            self.assertEqual(app.list_requests(),[])
            with self.assertRaises(ValueError):
                app.get_request(req["id"])
            app.identity.set("specialist")
            with self.assertRaises(ValueError):
                app.accept_request(req["id"])
            with self.assertRaises(ValueError):
                app.submit_response(req["id"],"wrong")
            app.identity.set("dot")
            with self.assertRaises(ValueError):
                app.acknowledge_response(req["id"])
        finally:
            app.workspace.set("legacy")

if __name__ == "__main__":
    unittest.main()
