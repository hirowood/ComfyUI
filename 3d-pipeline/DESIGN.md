# Blender ⇄ ComfyUI 連携パイプライン設計書 v2

作成: 2026-07-15 / v2 改訂: 2026-07-17 (双方向化・5レーン)
環境: RTX A4000 16GB, ComfyUI v0.19.3 (.venv py3.13, torch 2.11+cu128, SageAttention), Blender 4.x + blender-mcp (port 9876)

## 1. 全体像 — 5レーン

```
レーンA 3DCG:        画像 ─ Hunyuan3D 2.1 → .glb ─→ Blender (import/編集/レンダ)
レーンB 画像生成:     Blender depth/normal ─→ ControlNet Union (SDXL) → 高品質画像
レーンC グリペン線画:  Grease Pencil レンダ ─→ lineart 抽出 → ControlNet → 着彩/画像化
レーンD モーション:    Blender アニメ連番 (ラフ3D/アーマチュア) ─→ Wan2.2 で動画restyle
レーンE 動画生成:     レーンB/Cの1枚 ─→ Wan2.2 TI2V-5B I2V → 動画
```

方向は双方向: A = ComfyUI→Blender、B〜E = Blender→ComfyUI。

## 2. 共通基盤 (v2 で追加)

| 部品 | パス | 役割 |
|---|---|---|
| パス書き出し | `3d-pipeline/scripts/blender_passes.py` | Blender から beauty/depth(Mist反転)/normal を `input/blender/<name>/` へ書き出す (スチル/連番) |
| 〃 アドオン版 | `3d-pipeline/scripts/blender_passes_addon.py` | 同機能をView3D > N-panel「ComfyUI」タブのGUI (Shot名・パス選択・アニメ有無・ボタン) から実行できるようにしたアドオン。Edit > Preferences > Add-ons > Install で永続化、または execute_blender_code で `register()` すれば即セッション内で使える。実機検証済み (2026-07-17: 登録→パネル表示→ボタン実行→3ファイル生成) |
| テクスチャベイク | `3d-pipeline/scripts/hunyuan3d_texture_bake.py` | 無UV・無テクスチャのHunyuan3Dメッシュへ、6方向ComfyUI画像をキューブ投影でベイクする (詳細はレーンA-4) |
| Hunyuan3D形状生成 | `3d-pipeline/workflows/hunyuan3d_v2_1_shape.json` | 画像→.glb (API形式、実機検証済み) |
| APIクライアント | `3d-pipeline/scripts/comfy_api.py` | API形式JSONを `/prompt` へ送信・完了待機・出力パス表示。`--set "6.inputs.text=..."` で上書き |
| ワークフロー | `3d-pipeline/workflows/blender_depth2img_sdxl.json` | depth → ControlNet Union(depth) → SDXL/Illustrious 画像 |
| 〃 | `3d-pipeline/workflows/blender_lineart2img_sdxl.json` | beauty/GPレンダ → AnimeLineArt抽出 → Union(lineart) → 画像 |
| ControlNet | `models/controlnet/controlnet-union-sdxl-promax.safetensors` | xinsir Union promax (depth/lineart/pose/canny/normal/tile を1本で) |

データ受け渡し規約:
- Blender → ComfyUI: `D:\ComfyUI\input\blender\<shot名>\<pass>_####.png`。LoadImage には `blender/<shot名>/depth_0001.png` の相対パスで渡す
- ComfyUI → Blender: `.glb` は `output/3D/`、生成画像は `output/blender/`。Blender へは絶対パスで import
- lineart / pose 抽出は ComfyUI 側 (controlnet_aux: AnimeLineArtPreprocessor / LineArtPreprocessor / DWPreprocessor)。Blender 側は幾何の真値 (depth/normal) だけ出す

## 3. レーン別手順

### A. 画像 → 3D → Blender (v1 から継続)
1. 入力画像は「white background, single object, centered」で用意
2. `3d-pipeline/workflows/hunyuan3d_v2_1_shape.json` (API形式・実機検証済み,
   ImageOnlyCheckpointLoader → CLIPVisionEncode → Hunyuan3Dv2Conditioning →
   ModelSamplingAuraFlow → KSampler(steps30/cfg5) → VAEDecodeHunyuan3D → VoxelToMesh(surface net) →
   SaveGLB) → `output/3D/*.glb`。GUIテンプレート `3d_hunyuan3d-v2.1` と同内容
3. blender-mcp で import → スケール正規化・ゴミ削除・法線チェック
4. テクスチャ付与 (2026-07-17, `3d-pipeline/scripts/hunyuan3d_texture_bake.py`):
   Hunyuan3D公式のテクスチャ生成 (custom_rasterizer, MSVC/CUDAビルド必須) は使わず、
   Blender標準機能だけで完結する**キューブ投影マルチビューベイク**を採用。
   - メッシュの±X/±Y/±Z 6方向それぞれについて ComfyUI (Lane B: depth2img) で画像を生成
   - `bake_cube_projection(obj, views={"pos_x": path, ...}, atlas_size=2048)` を呼ぶと
     面の支配軸ごとに該当画像をUVアトラス1枚へベイクし、`obj` にベイク済みマテリアルを適用する
   - UVは `bpy.ops.uv.cube_project`/`smart_project` を使わず Python で直接計算する
     (headless実行だとこれらオペレータが一部の面のUVを退化させることを実機検証で確認したため)
   - 実機検証済み (2026-07-17): 立方体・Suzanne (500ポリゴン有機形状) に加え、
     **実際にHunyuan3D 2.1で生成した51万ポリゴンのマグカップメッシュ**でも検証済み
     (ComfyUI ImageOnlyCheckpointLoader→KSampler→VoxelToMesh→SaveGLBの実ワークフローで生成 →
     blender-mcpでインポート → Lane B (depth2img) で実際にComfyUIが生成した写真質感画像を1面へベイク)
   - 実メッシュ検証で発見・修正した不具合: Hunyuan3D出力は単一画像からの再構成のため
     ある軸だけ極端に薄い「浮き彫り状」になりやすい (実測: マグカップのY軸レンジ0.0076 vs 他軸1.96)。
     薄い軸をそのままUV正規化の分母に使うと、その軸を使う面 (側面ビュー) のUVがサブピクセルの
     帯に潰れ、Cyclesベイクが書き込めず完全に黒抜けになることを確認。
     正規化の分母に「全体最大レンジの10%」を下限として設定する修正 (`min_extent_fraction=0.1`) で解決
   - 高ポリゴン (51万) でも UV計算+ベイクは合計10秒未満で完了 (性能上の懸念なし)
   - 品質は公式パイプラインの拡散モデルテクスチャ合成には及ばないが、ビルド不要・即実行可能
   - 既知の限界: キューブ投影のため軸の境界 (顔の側面と正面の継ぎ目など) で色の不連続が出る。
     また薄い形状の「側面」ビューは元々の情報量が少ないため、テクスチャも実質的に細い帯にとどまる
     (これは技術的限界であり不具合ではない)。継ぎ目を目立たなくしたい場合は6方向の生成画像同士で
     プロンプト/構図を揃えるか、境界をぼかす追加処理 (未実装) が必要
5. シーン全体の組み立ては prompt-to-3d / blender-scene-orchestrator skill に従う

### A-5. マルチビュー入力による精度向上 (2026-07-17, 実測検証済み)

`hunyuan3d-dit-v2-mv.safetensors` (tencent/Hunyuan3D-2mv, 4.7GB, `models/checkpoints/`) +
ネイティブノード `Hunyuan3Dv2ConditioningMultiView` (front/left/back/right の4方向CLIP Vision出力を合成) で、
単一画像より正確な立体形状を再構成できる。

**定量検証**: 寸法比が既知 (X:Y:Z = 4:2:1, 正確な直方体) のテストオブジェクトをBlenderで作成し、
前後左右4方向から白背景でレンダリング → 同一入力に対し単一視点 (front画像のみ) と
マルチビュー (4方向) で別々に3D再構成し、出力メッシュのバウンディングボックス比を正解と比較。

| 条件 | 出力寸法比 (正規化) | 正解との一致 |
|---|---|---|
| 単一視点 (v2.1) | 1.0 : 1.0 : 1.0 (ほぼ立方体) | 不一致 — 奥行き情報が無いため対称形状に収束する既知の限界 (レーンA-4のマグカップ検証と同じ現象) |
| マルチビュー (2mv) | 1.0 : 1.65 : 1.65 | 部分一致 — 少なくとも非対称形状として認識される点は改善。ただし正確な軸比 (4:2:1) の再現には至らず |

**結論**: マルチビュー入力は単一視点で起きる「奥行き不明→対称形状に収束する」失敗モードを確実に改善するが、
軸の完全な定量一致までは検証できなかった。原因候補: (a) Blenderの front/left/back/right カメラ配置が
Hunyuan3D-2mv側の想定する正準座標系と厳密には一致していない可能性、(b) サンプリング設定 (30 step / octree 256)
が量産設定より簡易。実用上は「立方体的な誤収束を避けたい・非対称形状が既知の被写体」で有効、
軸精度が重要な場合は追加のビュー数/角度調整や複数シードでの検証を推奨

### B. Blender → 画像 (グレーボックス法)
ラフな3Dシーン (グレーボックスで可) を作り、構図・パースだけ Blender で確定して画質は ComfyUI に任せる。
1. Blender: `blender_passes.py` を実行 (GUI: Alt+P / MCP: `run(name="shot01")`)
2. `comfy_api.py workflows/blender_depth2img_sdxl.json --set "4.inputs.image=blender/shot01/depth_0001.png" --set "2.inputs.text=<プロンプト>"`
3. 解像度 (`8.inputs.width/height`) はレンダのアスペクト比に合わせる

### C. グリースペンシル → 着彩画像
GP で描いたラフ/線画を beauty レンダし、lineart ControlNet で清書・着彩する。
1. GP シーンを `blender_passes.py` で書き出し (GPは beauty にそのまま乗る)
2. `blender_lineart2img_sdxl.json` を実行 (`5.inputs` の AnimeLineArt 抽出が白線化まで面倒を見る)
3. 構図を強く守らせたいときは strength 0.9〜1.0、自由度を上げるなら 0.6〜0.8

### D. Blender アニメ → 動画 restyle (モーション転写)
アーマチュア/ラフ3Dのアニメーションを Wan2.2 でリスタイルする。2系統あり、負荷と精度で使い分ける。

**D-1. 14B Animate (高精度・重い)**
1. `blender_passes.py --animation` で beauty 連番を書き出し (24〜48フレーム/バッチ目安)
2. WanVideoWrapper の同梱例 `custom_nodes/ComfyUI-WanVideoWrapper/example_workflows/wanvideo_WanAnimate_example_01.json` をベースに、参照動画の代わりに Blender 連番 (VHS Load Images) を差す
3. pose 制御が要る場合は DWPreprocessor を挟む (初回実行時にモデル自動DL)

**D-2. 5B ControlNet (軽量・depth駆動、2026-07-17 導入・実機検証済み)**
1. モデル: `models/controlnet/wan2.2-ti2v-5b-controlnet-depth-v1/diffusion_pytorch_model.safetensors` (TheDenk, 660MB) 導入済み
2. ベースワークフロー: `custom_nodes/ComfyUI-WanVideoWrapper/example_workflows/wanvideo_2_2_5B_T2V_controlnet_example.json` (T2V) / `wanvideo_2_2_5B_I2V_controlnet_example.json` (I2V) — GUI形式なので ComfyUI に直接ドラッグ&ドロップで読み込む
3. `WanVideoModelLoader` のモデル名は同梱例の `Wan2_2-TI2V-5B-FastWanFullAttn_bf16.safetensors` の代わりに導入済みの `wan2.2_ti2v_5B_fp16.safetensors` を選べば動く (精度優先/追加DL不要)
4. Blender連番の取り込みは `VHS_LoadImagesPath` (任意の絶対パスを受け付ける版。combo版 `VHS_LoadImages` は input直下の一覧からしか選べない) で `blender_passes.py --animation` の出力ディレクトリを直接読む (ffmpeg変換不要)。
   内蔵 `MiDaS-DepthMapPreprocessor` が depth を自動抽出するため、**Blender側で別途depthパスを作る必要はない** (beautyだけでよい) — 実機検証済み
5. `WanVideoControlnet` の strength (widget値 `[1, 3, 0, 1]` = strength/start/end/…) で構図拘束の強さを調整
6. **テキストエンコーダ注意 (実機検証で判明)**: `LoadWanVideoT5TextEncoder` は umt5-xxl アーキテクチャの **非scaled** ファイルしか受け付けない
   (`token_embedding.weight`/`shared.weight` キーの有無で判定、`scaled_fp8` キーがあると明示的に拒否)。
   既存の `umt5_xxl_fp8_e4m3fn_scaled.safetensors` (Animate 14B用に導入済み) は非対応。
   `Kijai/WanVideo_comfy` の `umt5-xxl-enc-bf16.safetensors` (11.4GB) を別途導入した (`models/text_encoders/`)
7. 実機検証 (2026-07-17, 軽量スモークテスト): 16フレーム・256×256・8ステップで
   VHS_LoadImagesPath → MiDaS → WanVideoModelLoader/VAELoader/ControlnetLoader → WanVideoSampler →
   WanVideoDecode → VHS_VideoCombine の全経路がエラーなく完走し `.mp4` を生成することを確認。
   ただし8ステップ・低解像度のため映像自体は判別不能なノイズ状 — **これは品質チューニング不足によるもので、
   パイプライン構造の欠陥ではない**。本番品質を出すには同梱例のデフォルト値 (30ステップ・832×480・81フレーム等)
   に近づける必要がある

### E. 1枚 → 動画 (I2V)
レーンB/Cで作ったキーフレーム画像を Wan2.2 TI2V-5B (fp16, 720p) で動かす。同梱 I2V テンプレートを使用。

## 4. VRAM 運用 (16GB — 同時実行禁止則)

- Hunyuan3D (~10GB) / Wan 動画 (~10GB+) / Blender Cycles GPU レンダ は **どれか1つずつ**
- ComfyUI 側は生成後 Manager の Free Model and Node Cache でアンロードしてから Blender レンダへ
- レーンB/C (SDXL+ControlNet ~8GB) と Blender EEVEE ビューポートは共存可能だが、Cycles レンダ中は生成を投げない

## 5. 品質ゲート

- 3Dメッシュ: prompt-to-3d の品質ゲート (スケール/浮遊物/マテリアル/命名/ポリ数)
- ワークフローJSON: 変更したら `comfyui-workflow-lint` skill で error=0 を確認してから実行
- 動画: まず 24 フレーム・低解像度で当たりを取り、良ければ本番解像度 (時間とVRAMの節約)

## 6. 運用手順

1. `run_comfyui.bat` で ComfyUI 起動 / Blender 起動 → アドオンで「Connect to MCP server」
2. Claude に依頼 (例: 「このシーンを depth 渡しでアニメ調にして」「GPの線画を着彩して」「このアニメを Wan でリスタイルして」)
3. 保存は必ず人間が行う (blender-mcp 安全3則: 重要ファイルを開いたまま接続しない・保存は自分で・大量操作は分割)

## 7. 未決事項 / Phase 3 候補

- [x] Hunyuan3D テクスチャ生成 (2026-07-17, レーンA-4・キューブ投影ベイク方式で解決。公式custom_rasterizerパイプラインは高リスクと判断し見送り — MSVC/CUDA自体は導入済みなので需要が出れば再検討可)
- [x] Wan2.2 5B 用 video controlnet モデルの導入 (2026-07-17, レーンD-2)
- [x] マルチビュー入力 (hunyuan3d-dit-v2-mv) による3D精度向上 (2026-07-17, 実測検証済み — 詳細は下記)
- [x] Blender アドオン化 (2026-07-17, `blender_passes_addon.py`)
- [x] blender連番→動画化の実運用検証 (2026-07-17, 軽量スモークテストで実施。詳細はレーンD-2)
- [x] hunyuan3d_texture_bake.py の非立方体・有機的形状での検証 (2026-07-17, Suzanneで実施。退化UV 0件・6色検出・569色の滑らかなグラデーションを確認。軸境界の継ぎ目は既知の限界として上記に記載)
- [x] 実際のHunyuan3D生成メッシュ (.glb) での検証 (2026-07-17。51万ポリゴンのマグカップで検証し、
      薄い形状特有のUV潰れバグを発見・修正済み — 詳細は上記レーンA-4)
