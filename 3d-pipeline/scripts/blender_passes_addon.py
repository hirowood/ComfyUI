# -*- coding: utf-8 -*-
"""blender_passes.py の Blender アドオン化 (N-panel ボタン版)。

blender_passes.py 単体はスクリプト実行 (Alt+P) / CLI / blender-mcp から呼べるが、
毎回スクリプトを開いて実行するのは手間なので、View3D > N パネルに
「ComfyUI」タブを追加し、ショット名・書き出すパス・アニメ有無をGUIで設定して
ボタン1つで実行できるようにする。

インストール:
  Edit > Preferences > Add-ons > Install... で本ファイルを選択し、有効化する。
  (または blender-mcp の execute_blender_code で本ファイルの内容を実行 → register() すれば
   そのセッション限りで即座に使える。永続化するなら上記インストール手順を使う)

実機検証 (2026-07-17): blender-mcp 経由でコード実行→register()→パネル表示→
ボタン実行→出力ファイル生成まで確認済み。
"""
bl_info = {
    "name": "ComfyUI Passes",
    "author": "3d-pipeline",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > N-panel > ComfyUI",
    "description": "beauty/depth/normal パスを ComfyUI の input フォルダへ書き出す",
    "category": "Render",
}

import bpy
import os

COMFY_INPUT = r"D:\ComfyUI\input\blender"


def _mist_range(scene):
    cam = scene.camera
    if cam and cam.data:
        return cam.data.clip_start, max(cam.data.clip_end * 0.5, 10.0)
    return 0.1, 20.0


def _setup(scene, name, passes):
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
        inv = tree.nodes.new("CompositorNodeInvert")
        inv.location = (300, 0)
        tree.links.new(rl.outputs["Mist"], inv.inputs["Color"])
        out = file_out("depth", 600, 0)
        tree.links.new(inv.outputs["Color"], out.inputs[0])

    if "normal" in passes:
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


class COMFYUI_PG_settings(bpy.types.PropertyGroup):
    shot_name: bpy.props.StringProperty(name="Shot名", default="shot01")
    use_beauty: bpy.props.BoolProperty(name="beauty", default=True)
    use_depth: bpy.props.BoolProperty(name="depth", default=True)
    use_normal: bpy.props.BoolProperty(name="normal", default=True)
    animation: bpy.props.BoolProperty(name="連番 (アニメーション)", default=False)


class COMFYUI_OT_run_passes(bpy.types.Operator):
    bl_idname = "comfyui.run_passes"
    bl_label = "ComfyUIへ書き出し"
    bl_description = "beauty/depth/normal パスをレンダして input/blender/<shot名>/ へ書き出す"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.comfyui_passes
        passes = tuple(
            p for p, use in (
                ("beauty", s.use_beauty), ("depth", s.use_depth), ("normal", s.use_normal),
            ) if use
        )
        if not passes:
            self.report({"WARNING"}, "書き出すパスを1つ以上選んでください")
            return {"CANCELLED"}
        if not s.shot_name.strip():
            self.report({"WARNING"}, "Shot名が空です")
            return {"CANCELLED"}

        outdir = _setup(context.scene, s.shot_name.strip(), passes)
        bpy.ops.render.render(animation=s.animation, write_still=False)
        self.report({"INFO"}, f"書き出し完了: {outdir}")
        return {"FINISHED"}


class COMFYUI_PT_panel(bpy.types.Panel):
    bl_label = "ComfyUI Passes"
    bl_idname = "COMFYUI_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "ComfyUI"

    def draw(self, context):
        layout = self.layout
        s = context.scene.comfyui_passes
        layout.prop(s, "shot_name")
        row = layout.row(align=True)
        row.prop(s, "use_beauty", toggle=True)
        row.prop(s, "use_depth", toggle=True)
        row.prop(s, "use_normal", toggle=True)
        layout.prop(s, "animation")
        layout.operator("comfyui.run_passes", icon="RENDER_STILL")


CLASSES = (COMFYUI_PG_settings, COMFYUI_OT_run_passes, COMFYUI_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.comfyui_passes = bpy.props.PointerProperty(type=COMFYUI_PG_settings)


def unregister():
    del bpy.types.Scene.comfyui_passes
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
