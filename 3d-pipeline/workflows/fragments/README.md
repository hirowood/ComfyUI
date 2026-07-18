# fragments — 検証済み部分グラフ (マシン固有: モデルファイル名はこの環境の在庫実名)

skill `comfyui-workflow-factory` Stage 4 の部品置き場。**ここに無い構造だけ新規に書く。**
各JSONは冒頭 `_comment` に接続点を記載。結合時は `_comment` を削り、node ID が衝突したら
後から足す断片側を連番リネームする (リンク `["id", n]` の付け替えを忘れない)。

| 断片 | 内容 | 接続点 |
|---|---|---|
| sdxl_base.json | SDXL t2i 基幹 (loader→encode→sample→save) | KSampler.positive/negative を差し替えて拡張 |
| controlnet_union_sdxl.json | ControlNet Union 挿入部 | in: 制御画像 (node4)・CLIP条件 (2/3)・VAE (1,2) → out: 7の0/1 を KSampler へ |
| lineart_preprocess.json | 画像→lineart 前処理 | out: 5の0 を controlnet 断片の image へ |
| hunyuan3d_shape.json | 画像→glb 完結グラフ | 2.inputs.image を差し替えるだけで使える |

Wan2.2 系 (5B controlnet / Animate 14B) は自作断片でなく WanVideoWrapper 同梱
`custom_nodes/ComfyUI-WanVideoWrapper/example_workflows/` を正とする (patterns.md 参照)。

組み立て後は `comfy_api.py --dry-run` → comfyui-workflow-lint → 縮小スモークの三層検証へ。
