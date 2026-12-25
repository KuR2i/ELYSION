"""First-start offline example using the existing ELYSION public CLI."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

def main():
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required. See https://www.python.org/downloads/")
        return 2
    root = Path(__file__).resolve().parent
    if not (root / "elysion_dev" / "__main__.py").is_file():
        print("Extract the ELYSION source archive before running this file.")
        return 2
    workspace = Path(tempfile.mkdtemp(prefix="elysion-demo-", dir=root))
    command = [sys.executable, "-B", "-m", "elysion_dev", "--workspace", str(workspace)]
    def cli(*args):
        result = subprocess.run(command + list(args), cwd=root, capture_output=True,
                                encoding="utf-8", errors="replace")
        if result.returncode:
            raise RuntimeError(result.stdout.strip() or result.stderr.strip() or f"Exit {result.returncode}")
        return json.loads(result.stdout)
    started = False
    try:
        print("ELYSION 初回オフライン体験 / AI通信やアカウントは不要です。")
        cli("init", "--roles", "planner,researcher,reviewer")
        cli("start")
        started = True
        cli("plan", "holiday", "連休中に取り組むことを整理する", "--kind", "research",
            "--context", "自分のやりたいことと次に進める作業を整理する。")
        cli("work", "holiday", "--actor", "researcher", "--expected-revision", "0", "--offline-draft")
        artifact = cli("artifact", "holiday")
        target = workspace / "draft.txt"
        target.write_text(artifact["artifact"], encoding="utf-8")
        cli("stop")
        started = False
        print("\n計画書のひな形ができました（AIが完成させた成果物ではありません）:")
        print(artifact["artifact"])
        print("\n保存した計画書を開く:")
        print(target)
        print("\n外部アカウント・課金・モデル通信・外部接続・公開は行っていません。")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Could not finish the demo: {exc}")
        print(f"Your isolated demo folder: {workspace}")
        return 2
    finally:
        if started:
            try:
                cli("stop")
            except (OSError, ValueError, RuntimeError):
                print("The demo did not finish normally. See the demo workspace.")

if __name__ == "__main__":
    raise SystemExit(main())
