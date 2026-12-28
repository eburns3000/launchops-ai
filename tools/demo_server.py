"""Try the interface on your own machine with everything simulated. Never use this for real launches."""
import json
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/support"))
from world import PEOPLE, World, boto3, handlers  # noqa: E402

w = World().__enter__()
handlers.Service = lambda: w.svc
handlers.wake = lambda svc, lid: (setattr(w, "lid", lid), w.run())
who = {"name": "tpm"}
lock = threading.Lock()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("content-type", kind)
        self.end_headers()
        self.wfile.write(body)

    def do(self):
        with lock:
            path, body = self.path.split("?")[0], self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
            if path.startswith("/as/"):
                who["name"] = path[4:]
                return self.send(200, b"{}")
            if path == "/config.json":
                return self.send(200, json.dumps({"api": f"http://127.0.0.1:{PORT}/api", "signIn": "", "clientId": "demo", "issuer": "https://demo.example"}).encode())
            if path.startswith("/api"):
                p = path[4:].strip("/").split("/")
                pattern = {1: f"/{p[0]}", 2: "/launches/{id}", 3: f"/launches/{{id}}/{p[-1]}", 4: "/launches/{id}/concerns/{concern}"}[len(p)]
                a = w.who(who["name"])
                e = {"routeKey": f"{self.command} {pattern}", "body": body, "pathParameters": {"id": p[1] if len(p) > 1 else None, "concern": p[-1]},
                     "requestContext": {"authorizer": {"jwt": {"claims": {"token_use": "id", "sub": a["sub"], "email": a["email"], "email_verified": "true", "cognito:groups": a["groups"], "auth_time": a["auth_time"], "custom:github_login": a["github"]}}}}}
                r = (handlers.approvals if pattern.endswith("approvals") else handlers.api)(e)
                if pattern == "/launches" and self.command == "POST" and r["statusCode"] == 200:
                    w.lid = json.loads(r["body"])["launch_id"]
                    w.run()
                return self.send(r["statusCode"], r["body"].encode())
            f = ROOT / "web" / (path.strip("/") or "index.html")
            if f.parent == ROOT / "web" and f.is_file():
                return self.send(200, f.read_bytes(), {"js": "text/javascript", "css": "text/css"}.get(f.suffix[1:], "text/html"))
            self.send(404, b"{}")
    do_GET = do_POST = do


PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
iam = boto3.client("iam").create_role(RoleName="r", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
handlers.os.environ["STATE_MACHINE_ARN"] = boto3.client("stepfunctions").create_state_machine(name="launchops", roleArn=iam, definition='{"StartAt":"A","States":{"A":{"Type":"Wait","Seconds":9999,"End":true}}}')["stateMachineArn"]
print(f"Simulated LaunchOps at http://127.0.0.1:{PORT}  People: {', '.join(PEOPLE)}")
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
