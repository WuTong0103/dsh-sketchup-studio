#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DSH <-> SketchUp 桥的 Python 客户端。

用法（命令行）：
    python sk_client.py ping                       # 通不通
    python sk_client.py status
    python sk_client.py info                       # 模型概览
    python sk_client.py ruby "puts Sketchup.version"
    python sk_client.py run path/to/script.rb      # 跑一个 .rb 文件
    python sk_client.py shot --name look1          # 截图，返回文件路径
    python sk_client.py reload                     # 热重载插件命令层（不用重启 SketchUp）
    python sk_client.py undo 1
    python sk_client.py shell                      # 交互式，边聊边建

用法（当库）：
    from sk_client import SC
    c = SC()
    print(c.ping())
    c.ruby("ents = Sketchup.active_model.entities")
    print(c.shot("first-look"))

约定：
  * 所有坐标与尺寸对外一律毫米，桥那边负责换算。
  * 每条命令默认被包成一个 SketchUp 操作，撤销时是一步。
  * ruby(..., preview=True) 是干跑：执行完立刻撤销，先看效果。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time

HOST = "127.0.0.1"
PORT = 47321


def _studio_config() -> dict:
    """读合并后插件写的 config.json（%LOCALAPPDATA%\\dsh-su-studio\\config.json）。

    合并前端口写死 9877；现在端口/工作区由 Node 侧（su_ensure /
    su_install_extension）统一写进这份文件，桥和工具链读同一个真源。
    环境变量 DSH_STUDIO_CONFIG / DSH_STUDIO_PORT / DSH_STUDIO_HOST 可覆盖。
    """
    import json
    import os as _os
    p = _os.environ.get("DSH_STUDIO_CONFIG") or _os.path.join(
        (_os.environ.get("LOCALAPPDATA") or _os.environ.get("TEMP") or "."), "dsh-su-studio", "config.json")
    try:
        with open(p, encoding="utf-8") as fp:
            cfg = json.load(fp)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


_CFG = _studio_config()
_TOKEN = str(_CFG.get('token') or '')
HOST = str(_CFG.get("host") or os.environ.get("DSH_STUDIO_HOST") or HOST)
try:
    PORT = int(os.environ.get("DSH_STUDIO_PORT") or _CFG.get("port") or PORT)
except (TypeError, ValueError):
    PORT = 47321

# 工作区/截图目录：**每次 su_pipeline 调用**都会通过环境变量钉住当前会话的工作区，
# 所以多会话并行时各写各的，不会跟着 config.json 的"最后一个写入者"跑。
# 优先级：显式 SHOTS > 显式 WORKSPACE 下的 shots > config 的 shots > 兜底。
_ENV_WORKSPACE = os.environ.get("DSH_STUDIO_WORKSPACE")
WORKSPACE = str(_ENV_WORKSPACE or _CFG.get("workspace") or "")
SHOT_DIR = str(
    os.environ.get("DSH_STUDIO_SHOTS")
    or (os.path.join(_ENV_WORKSPACE, "shots") if _ENV_WORKSPACE else "")
    or _CFG.get("shots")
    or (os.path.join(WORKSPACE, "shots") if WORKSPACE else os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots"))
)


class BridgeError(RuntimeError):
    """桥返回的业务错误。"""

    def __init__(self, code: str, message: str, payload: dict | None = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.payload = payload or {}


class SC:
    """SketchUp 桥客户端。一条连接对一条命令，够简单也够稳。"""

    def __init__(
        self,
        host: str = HOST,
        port: int = PORT,
        token: str | None = None,   # 兼容旧调用；默认使用本机 config.json 中的会话 Token
        timeout: float = 120.0,
        debug: bool = False,
    ):
        self.host = host
        self.port = port
        self.token = token or _TOKEN  # 显式 Token 优先，否则使用共享配置 Token
        self.timeout = timeout
        self.debug = debug
        self._seq = 0

    # ------------------------------------------------------------ 底层

    def call(self, cmd: str, args: dict | None = None, timeout: float | None = None):
        """发一条命令，返回 result（dict）；失败抛 BridgeError。

        1.3.0 起服务端只有一种信封 `{"id":..,"cmd":..,...}`：旧 action 信封的
        翻译就放在这一层（调用方仍然按语义方法用，不需要知道协议长什么样）。
        超时默认用 self.timeout；便利方法不会偷偷覆盖它。
        """
        self._seq += 1
        req = {"id": f"{int(time.time()*1000)}-{self._seq}", "cmd": cmd}
        if args:
            req.update(args)
        if self.token:
            req['token'] = self.token
        line = (json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8")
        tmo = self.timeout if timeout is None else timeout
        if tmo is None:
            tmo = 120.0
        t0 = time.time()

        try:
            sock = socket.create_connection((self.host, self.port), timeout=min(tmo, 10.0))
        except OSError as e:
            raise BridgeError(
                "connect",
                f"连不上 SketchUp 桥 {self.host}:{self.port}（{e}）。"
                f"请确认：① SketchUp 正在运行 ② dsh-sketchup-studio 扩展已加载 "
                f"③ 在 SketchUp 菜单 Extensions > DSH SketchUp Studio > Status 能看到端口",
            ) from e

        try:
            try:
                sock.settimeout(tmo)
                sock.sendall(line)
                buf = bytearray()
                while b"\n" not in buf:
                    chunk = sock.recv(1 << 16)
                    if not chunk:
                        raise BridgeError(
                            "closed",
                            "桥关闭了连接（通常是 eval 里的 Ruby 抛错，或命令跑太久）。"
                            "请到 SketchUp 的 Ruby 控制台看报错原文。",
                        )
                    buf.extend(chunk)
                raw = buf.split(b"\n", 1)[0].decode("utf-8", "replace")
            except socket.timeout as e:
                # 必须放在 OSError 之前：socket.timeout 是 OSError 的子类
                raise BridgeError(
                    "timeout",
                    f"等待 {tmo:g} 秒没有回音。SketchUp 的 Ruby 跑在界面线程上，"
                    f"重命令会把窗口卡住；也可能是弹了模态对话框在等你点。",
                ) from e
            except OSError as e:
                raise BridgeError("io", f"和桥的通信中断（{e}）") from e
        finally:
            try:
                sock.close()
            except OSError:
                pass

        elapsed = (time.time() - t0) * 1000
        if self.debug:
            print(f"[debug] {cmd} {elapsed:.0f}ms {raw[:400]}", file=sys.stderr)

        try:
            reply = json.loads(raw)
        except json.JSONDecodeError as e:
            raise BridgeError("bad_reply", f"桥回传的不是 JSON：{raw[:300]!r}") from e

        if not reply.get("ok"):
            err = reply.get("error")
            if isinstance(err, dict):
                code = err.get("code", "unknown")
                message = err.get("message", "未知错误")
            else:
                code = reply.get("code") or "unknown"
                message = str(err or "未知错误")
            raise BridgeError(code, message, reply)

        result = reply.get("result")
        data = result if isinstance(result, dict) else {"value": result}
        data.setdefault("_ms", data.get("ms") if data.get("ms") is not None else round((time.time() - t0) * 1000, 1))
        return data

    # ------------------------------------------------------------ 语义化封装
    # 全部透传 timeout=None（= 用 self.timeout），方便需要时精确控制等待时长。

    def ping(self, timeout: float | None = None):
        return self.call("ping", timeout=timeout)

    def status(self, timeout: float | None = None):
        return self.call("status", timeout=timeout)

    def reload(self, timeout: float | None = None):
        return self.call("reload", timeout=timeout)

    def info(self, scope: str = "top", limit: int = 40, timeout: float | None = None, **kw):
        args = {"scope": scope, "limit": limit}
        args.update(kw)
        return self.call("info", args, timeout=timeout)

    def ruby(self, code, undo: bool = True, op_name: str = "DSH", preview: bool = False,
             want_values: bool = False, timeout: float | None = None):
        """执行 Ruby。code 可以是字符串或字符串列表。"""
        if isinstance(code, str):
            code = [code]
        return self.call(
            "eval",
            {"code": list(code), "undo": undo, "op_name": op_name,
             "preview": preview, "print": want_values},
            timeout=timeout,
        )

    def run_file(self, path: str, timeout: float | None = None, **kw):
        with open(path, "r", encoding="utf-8") as f:
            return self.ruby(f.read(), timeout=timeout, **kw)

    def shot(self, name: str | None = None, width: int = 1280, height: int = 800,
             camera: dict | None = None, restore: bool = True, zoom: bool = True,
             render_mode: int | None = None, timeout: float | None = None):
        """截图。

        render_mode（可选，实测于 SketchUp 2026）：
            0 = 线框 / 1 = 单色（**不显示材质颜色**）/ 2 = 着色+贴图（默认，能看材质）
        想验证材质必须用 2；没有"显示材质本色但不加光照"的模式。
        """
        args = {"name": name, "width": width, "height": height, "restore": restore, "zoom": zoom}
        if camera:
            args["camera"] = camera
        if render_mode is not None:
            args["render_mode"] = render_mode
        if SHOT_DIR:
            # 绝对路径 = 本次会话的目录（多会话隔离；桥不再用自己的默认目录）
            shot_name = name or time.strftime("shot-%H%M%S")
            args["path"] = os.path.join(SHOT_DIR, f"{shot_name}.png")
        return self.call("shot", args, timeout=timeout)

    def shot_path(self, *a, **kw) -> str | None:
        r = self.shot(*a, **kw)
        p = r.get("path") if isinstance(r, dict) else None
        return p

    def save(self, path: str | None = None, overwrite: bool = False, timeout: float | None = None):
        if not path and WORKSPACE:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = os.path.join(WORKSPACE, "models", f"model-{stamp}.skp")
        args = {"overwrite": overwrite}
        if path:
            args["path"] = path
        return self.call("save", args, timeout=timeout)

    def undo(self, count: int = 1, timeout: float | None = None):
        return self.call("undo", {"count": count}, timeout=timeout)

    def redo(self, count: int = 1, timeout: float | None = None):
        return self.call("redo", {"count": count}, timeout=timeout)

    def history(self, limit: int = 25, timeout: float | None = None):
        return self.call("history", {"limit": limit}, timeout=timeout)

    def select(self, ids, timeout: float | None = None):
        return self.call("select", {"ids": ids if isinstance(ids, list) else [ids]}, timeout=timeout)

    def erase(self, ids=None, all_: bool = False, confirm: bool = False, timeout: float | None = None):
        if all_:
            args: dict = {"all": True, "confirm": confirm}
        else:
            args = {"ids": ids if isinstance(ids, list) else [ids]}
        return self.call("erase", args, timeout=timeout)

    def focus(self, ids=None, timeout: float | None = None):
        return self.call("focus", {"ids": ids} if ids else {}, timeout=timeout)

    def measure(self, a, b, timeout: float | None = None):
        return self.call("measure", {"from": list(a), "to": list(b)}, timeout=timeout)

    def import_file(self, path: str, timeout: float | None = None):
        return self.call("import", {"path": path}, timeout=timeout)

    def export(self, path: str, allow_outside: bool = False, timeout: float | None = None):
        return self.call("export", {"path": path, "allow_outside": allow_outside}, timeout=timeout)


def latest_shot(directory: str = SHOT_DIR) -> str | None:
    """最近一张截图（按修改时间）。看图前先拿它比较省事。"""
    if not os.path.isdir(directory):
        return None
    files = [
        os.path.join(directory, f)
        for f in os.listdir(directory)
        if f.lower().endswith((".png", ".jpg"))
    ]
    if not files:
        return None
    return max(files, key=os.path.getmtime)


# ---------------------------------------------------------------- CLI


def _print(obj):
    if isinstance(obj, (dict, list)):
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(obj)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="DSH <-> SketchUp 桥客户端")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--debug", action="store_true", help="把原始往返打到 stderr")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("ping")
    sub.add_parser("status")
    sub.add_parser("reload")
    sub.add_parser("history")

    pi = sub.add_parser("info")
    pi.add_argument("--scope", default="top", choices=["top", "all", "faces", "edges", "selection"])
    pi.add_argument("--limit", type=int, default=40)

    pr = sub.add_parser("ruby")
    pr.add_argument("code")
    pr.add_argument("--preview", action="store_true", help="干跑：执行后立刻撤销")
    pr.add_argument("--no-undo", action="store_true", help="不包成一个操作")
    pr.add_argument("--values", action="store_true", help="回传表达式的值")
    pr.add_argument("--op-name", default="DSH")

    pf = sub.add_parser("run")
    pf.add_argument("path")
    pf.add_argument("--preview", action="store_true")

    ps = sub.add_parser("shot")
    ps.add_argument("--name")
    ps.add_argument("--width", type=int, default=1280)
    ps.add_argument("--height", type=int, default=800)

    pu = sub.add_parser("undo")
    pu.add_argument("count", nargs="?", type=int, default=1)
    pd = sub.add_parser("redo")
    pd.add_argument("count", nargs="?", type=int, default=1)

    psa = sub.add_parser("save")
    psa.add_argument("path", nargs="?", default=None)
    psa.add_argument("--overwrite", action="store_true")

    sub.add_parser("shell")

    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 2

    c = SC(port=args.port, debug=args.debug)

    try:
        if args.cmd == "ping":
            _print(c.ping())
        elif args.cmd == "status":
            _print(c.status())
        elif args.cmd == "reload":
            _print(c.reload())
        elif args.cmd == "history":
            _print(c.history())
        elif args.cmd == "info":
            _print(c.info(scope=args.scope, limit=args.limit))
        elif args.cmd == "ruby":
            _print(c.ruby(args.code, undo=not args.no_undo, op_name=args.op_name,
                         preview=args.preview, want_values=args.values))
        elif args.cmd == "run":
            _print(c.run_file(args.path, preview=args.preview))
        elif args.cmd == "shot":
            r = c.shot(name=args.name, width=args.width, height=args.height)
            _print(r)
            if isinstance(r, dict) and r.get("path"):
                print(f"\n截图: {r['path']}")
        elif args.cmd == "undo":
            _print(c.undo(args.count))
        elif args.cmd == "redo":
            _print(c.redo(args.count))
        elif args.cmd == "save":
            _print(c.save(args.path, overwrite=args.overwrite))
        elif args.cmd == "shell":
            return _shell(c)
    except BridgeError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


def _shell(c: SC) -> int:
    print("DSH SketchUp shell —— 直接敲 Ruby；:shot :info :reload :undo :q")
    while True:
        try:
            line = input("su> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in (":q", ":quit", "exit"):
            return 0
        try:
            if line == ":shot":
                _print(c.shot())
            elif line == ":info":
                _print(c.info())
            elif line == ":reload":
                _print(c.reload())
            elif line.startswith(":undo"):
                parts = line.split()
                _print(c.undo(int(parts[1]) if len(parts) > 1 else 1))
            else:
                _print(c.ruby(line))
        except BridgeError as e:
            print(f"✗ {e}")


if __name__ == "__main__":
    raise SystemExit(main())





