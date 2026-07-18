# ComfyUI Workflow Factory 設計書 — Web調査×知識ベースで高品質ワークフローを一発生成する

作成: 2026-07-18 / 状態: **実装済み (2026-07-19, P1-P4 完了)** — skill = `~/.claude/skills/comfyui-workflow-factory/`, 断片 = `workflows/fragments/`, comfy_api.py 改修済み ("3d"キー + --dry-run), P4 実測 = SDXL inpaint を修正往復ゼロで一発生成 (§6 の4条件すべて充足)
前提環境: RTX A4000 16GB / ComfyUI v0.19.3 / 導入済みモデル・ノードは memory (comfyui-environment) が正本

## 1. 目的と現状の問題

**目的**: 「◯◯するワークフローを作って」の依頼に対し、修正往復なしで動く高品質な
API形式ワークフローを一発で出す。

**現状の問題 (2026-07-17 セッションの実測)**: 既存資産 (comfyui-workflow-lint +
comfy_api.py) だけでは一発で動かなかった。実際に起きた失敗:

| # | 失敗 | 根本原因 |
|---|---|---|
| 1 | SDXL用ControlNetにSD1.5チェックポイントを指定し実行時エラー ("y is None") | モデル族の互換性知識が手順化されていない |
| 2 | `LoadWanVideoT5TextEncoder` が導入済みの scaled_fp8 版 umt5 を拒否 → 11.4GB追加DL | ノード固有のモデル形式制約が事前に分からない |
| 3 | `VHS_VideoCombine` の必須入力を live `/object_info` を信じて削り実行時エラー | 動的INPUT_TYPESノードは object_info と実検証が食い違う |
| 4 | `VHS_LoadImages` (combo版) が input直下しか読めず差し替え | 同名系ノードの選択知識 (Path版を使う) がない |
| 5 | lint が io API 型名 (CONTROL_NET等) を誤検出 → 都度ソース精読で裁定 | 既知誤検知のリストが無く毎回調べ直す |
| 6 | comfy_api.py が SaveGLB の出力 (historyキー "3d") を拾えず空出力に見えた | 出力キー網羅の不足 (実害は軽微だが誤診を誘う) |

共通構造 = **知識が会話ログにしか残らず、次回また踏む**。これを解くのが本設計。

## 2. 全体アーキテクチャ

```
依頼 「◯◯するワークフローが欲しい」
  │
  ▼
[Stage 1] 要件1行化: タスク型 × モデル族 × 入出力 × 品質/速度優先
  │
  ▼
[Stage 2] ローカル知識ルックアップ (skill references/ — 調査より先)
  │   ├ patterns.md   : タスク型×モデル族の定石グラフ・推奨パラメータ
  │   ├ pitfalls.md   : 実測の落とし穴 (上表6件が初期シード)
  │   └ 環境正本      : memory の導入済みモデル一覧・16GB VRAM運用則
  │
  ├─ 既知パターン → Stage 4 へ直行 (Web調査しない)
  ▼
[Stage 3] Web調査 (未知パターンのときだけ / researcher agent へ委譲可)
  │   調査先の優先順: ①同梱テンプレート・custom_nodes/*/example_workflows (ローカル)
  │   ②docs.comfy.org / comfy.org/workflows ③ノード作者のGitHub (Kijai等)
  │   ④ComfyWorkflows.com / Civitai (鮮度・ライセンス・要求モデルを必ず確認)
  │   成果 = ノードグラフ構造 + パラメータ根拠を patterns.md へ追記 (次回はStage 2で済む)
  ▼
[Stage 4] 組み立て: fragments/ の検証済み部分グラフを接続して API形式JSON を生成
  │   (ゼロから書かない — 一発品質の核は検証済み部品の再利用)
  ▼
[Stage 5] 三層検証 (機械ゲート)
  │   ①静的lint: comfyui-workflow-lint error=0 (既知誤検知は pitfalls.md で即裁定)
  │   ②live照合: サーバー稼働中なら /object_info で class_type・入力名・combo値を実照合
  │   ③スモーク実行: 縮小パラメータ (低解像度・少step・少frame) で comfy_api.py 実行
  │      → 出力ファイル実在 + 内容確認 (黒画像・ノイズ検出) まで見る
  ▼
[Stage 6] 本番化: スモークOKのJSONを本番パラメータへ戻して納品。
        発見した新しい落とし穴は pitfalls.md へ1行追記 (知識の複利)
```

## 3. コンポーネント設計

### 3.1 新規 skill: `comfyui-workflow-factory` (グローバル)

- SKILL.md: 上記6 Stageの手順 + 「Web調査は未知パターンのときだけ」の分岐規範
- references/patterns.md: タスク型×モデル族の定石 (t2i-SDXL / t2i-Z-Image /
  i2v-Wan5B / video-controlnet-Wan / img2mesh-Hunyuan3D / controlnet-Union-SDXL…)。
  各定石に「出典 + 検証日 + 検証済みパラメータ」を付す
- references/pitfalls.md: 実測落とし穴 (§1の6件が初期シード)。1件1行+根本原因
- references/sources.md: 調査先リストと使い分け・鮮度/ライセンス注意
- evals.md: 3本 (既知パターン即組み / 未知パターン調査経由 / 動的ノードの検証迂回)

### 3.2 project側資産 (D:\ComfyUI — マシン固有なので skill に入れない)

- `3d-pipeline/workflows/fragments/`: 検証済み部分グラフ (JSON断片 + 接続点の説明)。
  初期シード = 検証済みの既存5本 (depth2img / lineart2img / hunyuan3d_shape /
  mv系2本) を部品分解したもの
- `3d-pipeline/scripts/comfy_api.py` 改修: history出力キーに "3d" を追加 (§1-6の修正)、
  `--dry-run` (queueせず /object_info 照合のみ) を追加
- モデル在庫は memory が正本のまま (二重管理しない)

### 3.3 既存資産との接続 (新設せず再利用)

| 資産 | 役割 |
|---|---|
| comfyui-workflow-lint | Stage 5-① (静的層)。誤検知裁定を pitfalls.md が高速化 |
| comfy_api.py | Stage 5-③ / Stage 6 の実行系 |
| researcher agent | Stage 3 の委譲先 (出典付きレポート) |
| image-gen-prompt-studio | プロンプト部分の品質 (グラフ構造とは分離) |
| blender-passes / DESIGN.md 5レーン | Blender連携系依頼の入出力規約 |
| axis-align-3d | 3D系で座標系問題が出たときの整合 |

## 4. 設計判断とその理由

- **D1 断片ライブラリ方式** (ゼロから生成しない): 一発品質の実績は「検証済み構造の
  再利用」からしか出ない (今回、同梱example_workflowsをベースにした箇所は成功し、
  スクラッチ箇所で6件失敗した)
- **D2 三層検証**: 静的lint・live照合・スモーク実行は検出範囲が重ならない
  (§1-3は静的が正しくliveが誤り、§1-5は逆)。どれか1層に寄せると必ず漏れる
- **D3 調査は未知のときだけ**: 毎回Web調査するとトークン・時間で負ける。調査結果を
  patterns.md へ書き戻すことで「調査回数が減っていく」構造にする
- **D4 skill (可搬知識) と project (マシン固有) の分離**: モデルファイル名・VRAM則は
  この環境専用 → memory/fragments 側。落とし穴・定石・手順は環境非依存 → skill 側
- **D5 スモーク→本番の2段実行**: 16GB VRAMで本番パラメータの失敗は数十分の損失。
  縮小実行で構造欠陥を数分で洗う (Wan検証で有効性を実証済み)

## 5. 実装計画 (承認後)

| Phase | 内容 | 規模 |
|---|---|---|
| P1 | skill 骨格 + pitfalls.md/sources.md 初期シード (§1の6件+調査先) | 小 |
| P2 | patterns.md へ検証済み5ワークフローの定石化 + fragments/ 分解 | 中 |
| P3 | comfy_api.py 改修 ("3d"キー / --dry-run) + 動作確認 | 小 |
| P4 | エンドツーエンド検証: 未知タスク1本 (例: SDXL inpaint) を skill 経由で
     一発生成できるか実測 → evals.md へ記録 | 中 |

## 6. 完了条件 (実装後に照合)

- [x] 既知パターンの依頼が Web調査なし・修正往復なしでスモークまで通る (patterns.md 6定石収載)
- [x] 未知パターンの依頼が 調査→patterns.md追記→生成 の1周で通り、2回目は既知になる
      (2026-07-19 実測: SDXL inpaint → inpaint-SDXL として既知化)
- [x] §1 の6失敗を再現する依頼を投げても pitfalls.md 参照で回避される (6件+新規2件収載)
- [x] スモーク実行の出力ファイル実在確認までが手順に含まれ、黒画像・ノイズを「成功」と
      報告しない (SKILL.md Stage 5-③ に明記・P4 で目視確認実施)
