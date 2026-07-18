# -*- coding: utf-8 -*-
r"""ComfyUI API クライアント — API形式ワークフローJSONを /prompt へ投げて完了を待つ。

使い方:
  D:\ComfyUI\.venv\Scripts\python.exe comfy_api.py workflow.json ^
      --set "20.inputs.image=blender/shot01/depth_0001.png" ^
      --set "6.inputs.text=1girl, cyberpunk city, masterpiece"

  --set はノードID.inputs.フィールド=値 の形式で何個でも指定可 (数値は自動変換)。
  完了後、出力ファイルの絶対パスを1行ずつ表示する。

Blender の bpy からも使える (標準ライブラリのみ):
  from comfy_api import queue_and_wait
  outs = queue_and_wait(json.load(open("wf.json")), {"6.inputs.text": "..."})
"""
import json
import sys
import time
import uuid
import urllib.request
import urllib.error

HOST = "http://127.0.0.1:8188"
OUTPUT_DIR = r"D:\ComfyUI\output"


def _coerce(v):
    for t in (int, float):
        try:
            return t(v)
        except ValueError:
            pass
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    return v


def apply_overrides(workflow, overrides):
    """{"20.inputs.image": "foo.png"} 形式でネストされた値を上書きする。"""
    for path, value in (overrides or {}).items():
        keys = path.split(".")
        node = workflow
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = value
    return workflow


def queue_and_wait(workflow, overrides=None, host=HOST, timeout=1800):
    apply_overrides(workflow, overrides)
    client_id = str(uuid.uuid4())
    body = json.dumps({"prompt": workflow, "client_id": client_id}).encode()
    req = urllib.request.Request(host + "/prompt", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"queue failed: {e.read().decode()[:2000]}")
    prompt_id = resp["prompt_id"]

    deadline = time.time() + timeout
    while time.time() < deadline:
        with urllib.request.urlopen(f"{host}/history/{prompt_id}") as r:
            hist = json.load(r).get(prompt_id)
        if hist:
            status = hist.get("status", {})
            if status.get("status_str") == "error":
                msgs = [m for m in status.get("messages", []) if m[0] == "execution_error"]
                raise SystemExit(f"execution error: {json.dumps(msgs, ensure_ascii=False)[:2000]}")
            if hist.get("outputs"):
                return _collect_outputs(hist["outputs"])
        time.sleep(2)
    raise SystemExit(f"timeout after {timeout}s (prompt_id={prompt_id})")


def _collect_outputs(outputs):
    paths = []
    for node_out in outputs.values():
        for key in ("images", "gifs", "video", "mesh", "3d"):
            for item in node_out.get(key, []):
                sub = item.get("subfolder", "")
                folder = OUTPUT_DIR if item.get("type", "output") == "output" else r"D:\ComfyUI\temp"
                p = "\\".join(x for x in (folder, sub, item["filename"]) if x)
                paths.append(p)
    return paths


def dry_run(workflow, host=HOST):
    """queueせず /object_info と照合する。class_type存在・必須リンク先・combo値を確認。
    注意: 動的INPUT_TYPESノード (VHS系) は object_info が実態とズレうる (pitfalls.md 参照)。"""
    with urllib.request.urlopen(host + "/object_info") as r:
        info = json.load(r)
    problems = []
    nodes = {k: v for k, v in workflow.items()
             if isinstance(v, dict) and "class_type" in v}
    for nid, node in nodes.items():
        ct = node["class_type"]
        schema = info.get(ct)
        if schema is None:
            problems.append(f"{nid}: class_type '{ct}' がサーバーに存在しない")
            continue
        inputs = node.get("inputs", {})
        required = schema.get("input", {}).get("required", {})
        for name in required:
            if name not in inputs:
                problems.append(f"{nid} ({ct}): 必須入力 '{name}' が無い")
        for name, val in inputs.items():
            if isinstance(val, list) and len(val) == 2 and str(val[0]) in workflow:
                if str(val[0]) not in nodes:
                    problems.append(f"{nid} ({ct}): '{name}' のリンク先 {val[0]} が不正")
                continue
            spec = required.get(name) or schema.get("input", {}).get("optional", {}).get(name)
            if spec and isinstance(spec[0], list) and val not in spec[0]:
                # upload型 (LoadImage等) はファイルが実行時差し替え前提なので警告扱い
                opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if opts.get("image_upload") or opts.get("video_upload"):
                    print(f"warn: {nid} ({ct}): '{name}'={val!r} は input/ に未存在 (実行前に用意 or --set)")
                else:
                    problems.append(f"{nid} ({ct}): '{name}'={val!r} は combo候補に無い")
    return problems


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("workflow")
    p.add_argument("--set", action="append", default=[], metavar="PATH=VALUE")
    p.add_argument("--host", default=HOST)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--dry-run", action="store_true",
                   help="queueせず /object_info 照合のみ (問題0なら 'dry-run OK')")
    a = p.parse_args()

    with open(a.workflow, encoding="utf-8") as f:
        wf = json.load(f)
    overrides = {}
    for s in a.__dict__["set"]:
        path, _, value = s.partition("=")
        overrides[path] = _coerce(value)

    if a.dry_run:
        problems = dry_run(apply_overrides(wf, overrides), a.host)
        if problems:
            print("\n".join(problems))
            raise SystemExit(1)
        print("dry-run OK")
        return

    for path in queue_and_wait(wf, overrides, a.host, a.timeout):
        print(path)


if __name__ == "__main__":
    main()
