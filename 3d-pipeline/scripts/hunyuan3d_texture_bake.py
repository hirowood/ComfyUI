# -*- coding: utf-8 -*-
"""Hunyuan3D (無UV・無テクスチャ) メッシュへのマルチビュー投影ベイク。

Tencent公式のテクスチャ生成 (custom_rasterizer, MSVC/CUDAビルド必須) を使わず、
Blender標準機能 (キューブ投影 + マテリアルスロット別Emissionベイク) だけで
6方向 (±X/±Y/±Z) の ComfyUI 生成画像を1枚のUVアトラスに焼き込む。

原理:
  1. 各面の法線から支配軸 (±X/±Y/±Z) を決め、その軸に垂直な2成分をUVとして
     Python側で直接計算する (bpy.ops.uv.cube_project / smart_project は
     headless実行だと一部の面のUVが退化することを実機検証で確認したため不使用)
  2. view用UV (0-1, 各面共通) でその軸に対応するComfyUI生成画像をサンプルし
     Emissionへ流す。atlas用UV は3x2グリッドの専用タイルへ焼き込み先を確保する
  3. 面の支配軸に応じて6マテリアルスロットに振り分け、bake(type='EMIT') を
     1回実行 → 面ごとのマテリアルに応じた画像がアトラスへ焼かれる

品質は公式パイプライン (拡散モデルによる本物のテクスチャ合成) には及ばないが、
ビルド不要・Blender標準オペレータ+ベイクのみで完結する。

実機検証 (2026-07-17, Blender接続経由): 6色テスト画像でアトラス全域に6色すべてが
正しいタイル位置で焼かれることを確認済み (黒残存なし)。

使い方 (blender-mcp の execute_blender_code から):
  from hunyuan3d_texture_bake import bake_cube_projection
  bake_cube_projection(
      bpy.data.objects["mesh_00001"],
      views={
          "pos_x": r"D:\ComfyUI\output\blender\view_right.png",
          "neg_x": r"D:\ComfyUI\output\blender\view_left.png",
          "pos_y": r"D:\ComfyUI\output\blender\view_back.png",
          "neg_y": r"D:\ComfyUI\output\blender\view_front.png",
          "pos_z": r"D:\ComfyUI\output\blender\view_top.png",
          "neg_z": r"D:\ComfyUI\output\blender\view_bottom.png",
      },
      atlas_size=2048,
  )
"""
import bpy
import os

AXES = {
    "pos_x": (1, 0, 0), "neg_x": (-1, 0, 0),
    "pos_y": (0, 1, 0), "neg_y": (0, -1, 0),
    "pos_z": (0, 0, 1), "neg_z": (0, 0, -1),
}
# 各軸で面をサンプルするときにUVとして使う (world/local座標の) 2成分
AXIS_UV_PLANE = {
    "pos_x": (1, 2), "neg_x": (1, 2),
    "pos_y": (0, 2), "neg_y": (0, 2),
    "pos_z": (0, 1), "neg_z": (0, 1),
}
# アトラス内の3x2グリッド配置 (タイル左下原点)
TILE = {
    "pos_x": (0 / 3, 0 / 2), "neg_x": (1 / 3, 0 / 2), "pos_y": (2 / 3, 0 / 2),
    "neg_y": (0 / 3, 1 / 2), "pos_z": (1 / 3, 1 / 2), "neg_z": (2 / 3, 1 / 2),
}
TILE_W, TILE_H = 1 / 3, 1 / 2


def _dominant_axis(normal):
    best_key, best_dot = None, -1.0
    for key, axis in AXES.items():
        d = normal[0] * axis[0] + normal[1] * axis[1] + normal[2] * axis[2]
        if d > best_dot:
            best_key, best_dot = key, d
    return best_key


def _build_uv_layers(obj, min_extent_fraction=0.1):
    """支配軸ベースのUVをPythonで直接計算する (オペレータ非使用)。戻り値: (view_uv名, atlas_uv名, {poly_index: axis_key})

    Hunyuan3D等の単一画像からの再構成メッシュは、ある軸だけ極端に薄い「浮き彫り状」に
    なることが多い (実機検証で確認: マグカップメッシュのY軸レンジが0.0076、他軸は1.96)。
    薄い軸をそのまま bbox 正規化に使うと、その軸を使う面のUVがサブピクセルの帯に潰れ、
    Cyclesベイクが書き込めず黒抜けになる (実機検証で確認)。
    正規化の分母に「全体最大レンジの min_extent_fraction 倍」を下限として設定し、
    薄い軸でも最低限のピクセル幅を確保する。
    """
    mesh = obj.data
    coords = [v.co for v in mesh.vertices]
    mins = [min(c[i] for c in coords) for i in range(3)]
    maxs = [max(c[i] for c in coords) for i in range(3)]
    centers = [(mins[i] + maxs[i]) / 2 for i in range(3)]
    overall_max_range = max(maxs[i] - mins[i] for i in range(3))
    min_extent = overall_max_range * min_extent_fraction
    safe_range = [max(maxs[i] - mins[i], min_extent, 1e-6) for i in range(3)]

    view_uv = mesh.uv_layers.new(name="hy3d_view")
    mesh.update()
    atlas_uv = mesh.uv_layers.new(name="hy3d_atlas")
    mesh.update()

    axis_by_poly = {}
    for p in mesh.polygons:
        key = _dominant_axis(p.normal)
        axis_by_poly[p.index] = key
        a, b = AXIS_UV_PLANE[key]
        tx0, ty0 = TILE[key]
        for li in p.loop_indices:
            vi = mesh.loops[li].vertex_index
            co = mesh.vertices[vi].co
            su = min(max((co[a] - centers[a]) / safe_range[a] + 0.5, 0.0), 1.0)
            sv = min(max((co[b] - centers[b]) / safe_range[b] + 0.5, 0.0), 1.0)
            view_uv.data[li].uv = (su, sv)
            atlas_uv.data[li].uv = (tx0 + su * TILE_W, ty0 + sv * TILE_H)

    return view_uv.name, atlas_uv.name, axis_by_poly


def _make_view_material(name, view_image_path, atlas_image, view_uv_name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(emit.outputs[0], out.inputs["Surface"])

    view_img = bpy.data.images.load(view_image_path, check_existing=True)
    view_tex = nt.nodes.new("ShaderNodeTexImage")
    view_tex.image = view_img
    view_tex.select = False
    uv_node = nt.nodes.new("ShaderNodeUVMap")
    uv_node.uv_map = view_uv_name
    nt.links.new(uv_node.outputs[0], view_tex.inputs[0])
    nt.links.new(view_tex.outputs[0], emit.inputs["Color"])

    # ベイク先 (アトラス) を各マテリアルに登録し active + selected image node にする
    # (Blenderのbakeは「active かつ selected」なImage Textureノードだけを書き込み先にする)
    atlas_tex = nt.nodes.new("ShaderNodeTexImage")
    atlas_tex.image = atlas_image
    atlas_tex.select = True
    nt.nodes.active = atlas_tex
    return mat


def _fallback_material(name, atlas_image, color=(0.5, 0.5, 0.5, 1.0)):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = color
    nt.links.new(emit.outputs[0], out.inputs["Surface"])
    atlas_tex = nt.nodes.new("ShaderNodeTexImage")
    atlas_tex.image = atlas_image
    atlas_tex.select = True
    nt.nodes.active = atlas_tex
    return mat


def bake_cube_projection(obj, views, atlas_size=2048, atlas_save_path=None, samples=32):
    """views: {"pos_x": path, "neg_x": path, ...} — 6方向すべて必須ではない (欠けた向きは灰色フォールバック)"""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples

    view_uv_name, atlas_uv_name, axis_by_poly = _build_uv_layers(obj)
    mesh = obj.data
    mesh.uv_layers.active = mesh.uv_layers[atlas_uv_name]

    atlas_image = bpy.data.images.new(f"{obj.name}_atlas", atlas_size, atlas_size)

    mat_by_axis = {}
    for key in AXES:
        path = views.get(key)
        if path and os.path.exists(path):
            mat_by_axis[key] = _make_view_material(f"{obj.name}_{key}", path, atlas_image, view_uv_name)
        else:
            mat_by_axis[key] = _fallback_material(f"{obj.name}_{key}_fallback", atlas_image)

    mesh.materials.clear()
    slot_index = {}
    for key in AXES:
        mesh.materials.append(mat_by_axis[key])
        slot_index[key] = len(mesh.materials) - 1
    mesh.polygons.foreach_set(
        "material_index",
        [slot_index[axis_by_poly[p.index]] for p in mesh.polygons],
    )
    mesh.update()

    with bpy.context.temp_override(active_object=obj, selected_objects=[obj], selected_editable_objects=[obj]):
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.bake(type="EMIT")

    out_path = atlas_save_path or os.path.join(r"D:\ComfyUI\output\3D", f"{obj.name}_atlas.png")
    atlas_image.filepath_raw = out_path
    atlas_image.file_format = "PNG"
    atlas_image.save()

    # レンダ用マテリアルへ差し替え (アトラスをBase Colorに使う通常マテリアル1枚)
    final_mat = bpy.data.materials.new(f"{obj.name}_baked")
    final_mat.use_nodes = True
    nt = final_mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = atlas_image
    uv_node = nt.nodes.new("ShaderNodeUVMap")
    uv_node.uv_map = atlas_uv_name
    nt.links.new(uv_node.outputs[0], tex.inputs[0])
    nt.links.new(tex.outputs[0], bsdf.inputs["Base Color"])
    mesh.materials.clear()
    mesh.materials.append(final_mat)

    print(f"[hunyuan3d_texture_bake] atlas saved -> {out_path}")
    return out_path
