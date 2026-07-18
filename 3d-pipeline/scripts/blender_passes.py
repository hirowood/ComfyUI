# -*- coding: utf-8 -*-
"""Blender → ComfyUI 制御パス書き出しスクリプト

beauty / depth / normal を1回のレンダで D:\ComfyUI\input\blender\<name>\ へ書き出す。
Grease Pencil はそのまま beauty に描画される (= グリペン線画レーンの入力になる)。
lineart / pose 抽出は ComfyUI 側の controlnet_aux プリプロセッサで行う (Blender側の仕事は幾何の真値だけ)。

使い方:
  GUI:        Text Editor で開き、末尾 CONFIG を編集して Run Script (Alt+P)
  CLI:        blender -b scene.blend -P blender_passes.py -- --name shot01 --animation
  blender-mcp: execute_blender_code で run(name="shot01", animation=False) を呼ぶ

出力:
  <COMFY_INPUT>\<name>\beauty_####.png   … 通常レンダ (GP含む)
  <COMFY_INPUT>\<name>\depth_####.png    … Mist反転 (近=白/遠=黒, ControlNet depth 互換, フレーム間で安定)
  <COMFY_INPUT>\<name>\normal_####.png   … カメラ空間法線を 0-1 に写像
ComfyUI の LoadImage には "blender/<name>/beauty_0001.png" のように相対パスで渡せる。
"""
import bpy
import os
import sys

COMFY_INPUT = r"D:\ComfyUI\input\blender"


def _mist_range(scene):
    """カメラの clip 範囲から Mist の start/depth を決める (未設定なら 0.1〜20m)。"""
    cam = scene.camera
    if cam and cam.data:
        return cam.data.clip_start, max(cam.data.clip_end * 0.5, 10.0)
    return 0.1, 20.0


def setup(scene, name, passes=("beauty", "depth", "normal")):
    vl = scene.view_layers[0]
    outdir = os.path.join(COMFY_INPUT, name)
    os.makedirs(outdir, exist_ok=True)

    if "depth" in passes:
        vl.use_pass_mist = True
        world = scene.world or bpy.data.worlds.new("World")
        scene.world = world
        start, depth = _mist_range(scene)
        world.mist_settings.start = start
        world.mist_settings.depth = depth
        world.mist_settings.falloff = "LINEAR"
    if "normal" in passes:
        vl.use_pass_normal = True

    scene.use_nodes = True
    tree = scene.node_tree
    tree.nodes.clear()
    rl = tree.nodes.new("CompositorNodeRLayers")
    rl.location = (0, 0)

    def file_out(label, x, y):
        n = tree.nodes.new("CompositorNodeOutputFile")
        n.label = label
        n.base_path = outdir
        n.location = (x, y)
        n.format.file_format = "PNG"
        n.format.color_depth = "8"
        n.file_slots[0].path = label + "_"
        return n

    if "beauty" in passes:
        out = file_out("beauty", 600, 200)
        tree.links.new(rl.outputs["Image"], out.inputs[0])

    if "depth" in passes:
        # Mist は遠=1 なので反転して 近=白 にする (MiDaS系 ControlNet depth の慣習)
        inv = tree.nodes.new("CompositorNodeInvert")
        inv.location = (300, 0)
        tree.links.new(rl.outputs["Mist"], inv.inputs["Color"])
        out = file_out("depth", 600, 0)
        tree.links.new(inv.outputs["Color"], out.inputs[0])

    if "normal" in passes:
        # -1..1 のカメラ空間法線を 0..1 へ: n*0.5+0.5
        mul = tree.nodes.new("CompositorNodeMixRGB")
        mul.blend_type = "MULTIPLY"
        mul.inputs[2].default_value = (0.5, 0.5, 0.5, 1.0)
        mul.location = (250, -250)
        add = tree.nodes.new("CompositorNodeMixRGB")
        add.blend_type = "ADD"
        add.inputs[2].default_value = (0.5, 0.5, 0.5, 1.0)
        add.location = (420, -250)
        tree.links.new(rl.outputs["Normal"], mul.inputs[1])
        tree.links.new(mul.outputs["Image"], add.inputs[1])
        out = file_out("normal", 600, -250)
        tree.links.new(add.outputs["Image"], out.inputs[0])

    comp = tree.nodes.new("CompositorNodeComposite")
    comp.location = (600, 400)
    tree.links.new(rl.outputs["Image"], comp.inputs[0])
    return outdir


def run(name="shot", animation=False, passes=("beauty", "depth", "normal")):
    scene = bpy.context.scene
    outdir = setup(scene, name, passes)
    bpy.ops.render.render(animation=animation, write_still=False)
    print(f"[blender_passes] done -> {outdir}")
    return outdir


if __name__ == "__main__":
    # CLI 引数 (`--` 以降) を拾う
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="shot")
    p.add_argument("--animation", action="store_true")
    p.add_argument("--passes", default="beauty,depth,normal")
    a = p.parse_args(argv)

    # ===== CONFIG (GUIから実行する場合はここを編集) =====
    NAME = a.name
    ANIMATION = a.animation
    PASSES = tuple(a.passes.split(","))
    # ===================================================
    run(NAME, ANIMATION, PASSES)
