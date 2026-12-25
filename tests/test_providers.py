"""Provider boundaries with an actual harmless Python fake subprocess."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from elysion_dev import providers as p, app_server_provider as a

FAKE_CODEX = """
import json,sys,os
text=sys.stdin.read()
for event in [
 {"type":"thread.started","thread_id":"fixture-thread"},
 {"type":"turn.started"},
 {"type":"item.completed","item":{"id":"msg","type":"agent_message","text":text}},
 {"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":1}}
]:
 print(json.dumps(event,ensure_ascii=False))
"""
FAKE_HERMES = """
import json,sys
text=sys.stdin.read()
for event in [
 {"type":"system","subtype":"init","session_id":"fixture"},
 {"type":"text","text":text},
 {"type":"result","session_id":"fixture","exit_code":0,"text":text}
]:
 print(json.dumps(event,ensure_ascii=False))
"""


def raw_events(*objects):
    return ("\n".join(json.dumps(x, ensure_ascii=False) for x in objects)+"\n").encode()


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.work = self.root/"workspace"
        self.work.mkdir()
        self.exe = self.root/("codex.exe" if os.name == "nt" else "codex")
        self.exe.write_bytes(b"pinned fake executable identity; never launched")
        if os.name != "nt":
            self.exe.chmod(0o700)

    def config(self, kind="codex", **changes):
        if kind == "hermes":
            executable = self.root/("hermes.exe" if os.name == "nt" else "hermes")
            if not executable.exists():
                executable.write_bytes(b"pinned fake Hermes identity")
                if os.name != "nt":
                    executable.chmod(0o700)
        else:
            executable = self.exe
        values = {
            "kind": kind, "executable": str(executable),
            "executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
            "workspace_root": str(self.work), "isolation_policy": p.ISOLATION_POLICY,
            "enabled": True, "timeout_seconds": 2, "max_output_bytes": 4096,
        }
        if kind == "hermes":
            values.update(model="configured/model", provider="openai-codex")
        values.update(changes)
        return p.ProviderConfig(**values)

    def actual_fake(self, config, script, prompt="literal $(not-a-command) --flag 日本語"):
        real = p._run_bounded
        calls = []
        def wrapper(argv, raw, **kwargs):
            calls.append((argv, raw, kwargs))
            # Runs a local Python fake. The production command selection is
            # captured and asserted, never passed to the actual provider CLI.
            return real([sys.executable, "-c", script], raw, **kwargs)
        with patch.object(a,"read_only_allowance",return_value=True), patch.object(p, "_run_bounded", side_effect=wrapper):
            result = p.OfficialCLIProvider(config).run(prompt, cwd=self.work, request_id="job-1")
        self.assertEqual(len(calls), 1)
        return result, calls[0]

    def test_default_disabled_and_invalid_owner_config(self):
        result = p.provider_from_owner_config(None).run("hello",cwd=self.work,request_id="job")
        self.assertEqual(result.state,p.DISABLED)
        self.assertFalse(result.receipt["launched"])
        with patch.dict(os.environ, {},clear=True):
            self.assertIsInstance(p.config_from_env(),p.DisabledProvider)
        with self.assertRaises(ValueError):
            p.provider_from_owner_config({"enabled":True,"command":"untrusted"})

    def test_codex_command_and_literal_stdin(self):
        prompt = "literal $(not-a-command) --flag 日本語"
        result,(argv,raw,kwargs)=self.actual_fake(self.config(),FAKE_CODEX,prompt)
        self.assertEqual(result.state,p.VERIFIED_OUTPUT)
        self.assertEqual(result.text,prompt)
        self.assertEqual(raw,prompt.encode())
        self.assertNotIn(prompt,argv)
        self.assertEqual(argv[0],str(self.exe))
        self.assertEqual(argv[-1],"-")
        self.assertIn("--sandbox",argv)
        self.assertEqual(argv[argv.index("--sandbox")+1],"read-only")
        self.assertIn("--ignore-user-config",argv)
        self.assertIn("--json",argv)
        self.assertNotIn("--yolo",argv)
        self.assertFalse(result.receipt["automatic_retry"])
        self.assertFalse(result.receipt["fact_verified"])
        self.assertFalse(result.receipt["isolation_verified"])
        self.assertEqual(result.receipt["output_sha"],hashlib.sha256(prompt.encode()).hexdigest())

    def test_hermes_command_and_exact_result(self):
        home=self.root/"hermes-profile"
        home.mkdir()
        profile=Path(__file__).resolve().parent.parent/"elysion_dev"/"hermes-text-profile.example.json"
        (home/"config.yaml").write_bytes(profile.read_bytes())
        with patch.dict(os.environ,{"HERMES_HOME":str(home)}):
            result,(argv,raw,kwargs)=self.actual_fake(self.config("hermes"),FAKE_HERMES,"一度だけ")
        self.assertEqual(result.state,p.VERIFIED_OUTPUT)
        self.assertEqual(result.text,"一度だけ")
        self.assertNotIn("--safe-mode",argv)
        self.assertNotIn("--toolsets",argv)
        self.assertIn("--ignore-rules",argv)
        self.assertEqual(argv[argv.index("--source")+1],"tool")
        self.assertEqual(kwargs["env"]["HERMES_HOME"],str(home))
        self.assertEqual(argv[argv.index("--query-file")+1],"-")
        self.assertEqual(argv[argv.index("--format")+1],"stream-json")
        self.assertNotIn("--api-key",argv)
        self.assertNotIn("--yolo",argv)

    def test_hermes_text_profile_refuses_tools_fallback_and_missing_before_launch(self):
        home=self.root/"hermes-profile"
        home.mkdir()
        profile=Path(__file__).resolve().parent.parent/"elysion_dev"/"hermes-text-profile.example.json"
        config_path=home/"config.yaml"
        fixture=json.loads(profile.read_text(encoding="utf-8"))
        with patch.dict(os.environ,{"HERMES_HOME":str(home)}), patch.object(p,"_run_bounded") as runner:
            for data in (None, dict(fixture,platform_toolsets={"cli":["file"]}),
                         dict(fixture,fallback_providers=[{"provider":"other"}]),
                         dict(fixture,fallback_model={"provider":"other"}),
                         dict(fixture,compression={"enabled":True}),
                         dict(fixture,auxiliary=dict(fixture["auxiliary"],title_generation={"enabled":True})),
                         dict(fixture,hooks={"pre_tool_call":[{}]}),
                         dict(fixture,mcp_servers={"other":{}})):
                if data is not None:
                    config_path.write_text(json.dumps(data),encoding="utf-8")
                result=p.OfficialCLIProvider(self.config("hermes")).run("test",cwd=self.work,request_id="job")
                self.assertEqual(result.state,p.HOLD_LOCAL_CONFIG)
                self.assertFalse(result.receipt["launched"])
            runner.assert_not_called()

    def test_hash_mismatch_workspace_and_isolation_refused_before_launch(self):
        cfg=self.config()
        self.exe.write_bytes(b"changed bytes")
        with patch.object(p,"_run_bounded") as runner:
            a=p.OfficialCLIProvider(cfg).run("x",cwd=self.work,request_id="job")
            self.assertEqual(a.state,p.HOLD_LOCAL_CONFIG)
            b=p.OfficialCLIProvider(self.config()).run("x",cwd=self.root,request_id="job")
            self.assertEqual(b.state,p.HOLD_LOCAL_CONFIG)
            c=p.OfficialCLIProvider(self.config(isolation_policy="read-only-isolated-maybe")).run("x",cwd=self.work,request_id="job")
            self.assertEqual(c.state,p.HOLD_LOCAL_CONFIG)
            runner.assert_not_called()

    def test_disabled_hermes_missing_model_or_implicit_provider(self):
        for changes in ({"model":None},{"provider":"auto"},{"provider":"custom"},{"provider":"ollama"}):
            with patch.object(p,"_run_bounded") as runner:
                a=p.OfficialCLIProvider(self.config("hermes",**changes)).run("x",cwd=self.work,request_id="job")
                self.assertEqual(a.state,p.HOLD_LOCAL_CONFIG)
                runner.assert_not_called()

    def test_no_credentials_in_child_or_receipt(self):
        with patch.dict(os.environ,{"OPENAI_API_KEY":"secret-test","GITHUB_TOKEN":"secret2",
                                    "HERMES_ACCEPT_HOOKS":"1","ELYSION_PROVIDER_ENABLED":"1","HOME":str(self.root)}):
            env=p._environment("codex")
            for key in ("OPENAI_API_KEY","GITHUB_TOKEN","HERMES_ACCEPT_HOOKS","ELYSION_PROVIDER_ENABLED"):
                self.assertNotIn(key,env)
            script=FAKE_CODEX.replace("text=sys.stdin.read()","text='present' if os.getenv('OPENAI_API_KEY') else 'absent'\nsys.stdin.read()")
            result,_=self.actual_fake(self.config(),script)
        self.assertEqual(result.text,"absent")
        self.assertNotIn("secret-test",str(result.receipt))

    def test_tool_or_bad_stream_after_launch_is_unknown_no_retry(self):
        scripts=[
            FAKE_CODEX.replace('"type":"agent_message","text":text','"type":"command_execution","command":"fake"'),
            'import sys;sys.stdin.read();print("not json")',
            'import sys;sys.stdin.read();sys.exit(9)',
            FAKE_CODEX.replace('{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":1}}','{"type":"turn.failed"}'),
        ]
        for script in scripts:
            result,_=self.actual_fake(self.config(),script)
            self.assertEqual(result.state,p.HOLD_UNKNOWN_SEND)
            self.assertTrue(result.receipt["launched"])
            self.assertIsNone(result.text)
            self.assertFalse(result.receipt["automatic_retry"])

    def test_output_bound_and_timeout(self):
        result,_=self.actual_fake(self.config(), 'import sys;sys.stdin.read();sys.stdout.write("x"*100000)')
        self.assertEqual(result.state,p.HOLD_UNKNOWN_SEND)
        self.assertEqual(result.receipt["reason"],"OUTPUT_BOUND")
        result,_=self.actual_fake(self.config(timeout_seconds=1),'import sys,time;sys.stdin.read();time.sleep(10)')
        self.assertEqual(result.state,p.HOLD_UNKNOWN_SEND)
        self.assertIn(result.receipt["reason"],("PROCESS_TIMEOUT","PROCESS_TERMINATION_UNKNOWN"))

    def test_parser_ambiguous_duplicate_and_hermes_tool_event(self):
        with self.assertRaises(ValueError):
            p._parse_codex(b'{"type":"thread.started","type":"turn.started"}\n')
        with self.assertRaises(ValueError):
            p._parse_hermes(raw_events(
                {"type":"system","subtype":"init","session_id":"x"},
                {"type":"tool_use","name":"terminal"},
                {"type":"result","session_id":"x","exit_code":0,"text":"done"}))
        with self.assertRaises(ValueError):
            p._parse_hermes(raw_events(
                {"type":"system","subtype":"init","session_id":"x"},
                {"type":"result","session_id":"other","exit_code":0,"text":"done"}))
    def test_request_and_prompt_bounds(self):
        q=p.OfficialCLIProvider(self.config())
        with patch.object(p,"_run_bounded") as runner:
            self.assertEqual(q.run("x"*(p.MAX_PROMPT_BYTES+1),cwd=self.work,request_id="job").state,p.HOLD_LOCAL_CONFIG)
            with self.assertRaises(ValueError):
                q.run("x",cwd=self.work,request_id="invalid\nrequest")
            runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
