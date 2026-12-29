[English](imagine-comics.md) · [Русский](imagine-comics.ru.md) · [日本語](imagine-comics.ja.md) · [中文](imagine-comics.zh.md)

[Project Elysium](../README.ja.md#imagine) · [image-prompting](../bundled_skills/image-prompting/SKILL.md) · [draw-settings](../bundled_skills/draw-settings/SKILL.md)

# Imagine Comics

## 最初の章

インストール時にデスクトップと Imagine を選びます。コマンドでは `--channels workstation --add imagine` を追加し、計画を確認してから `--fetch` で不足分を取得します。編集には PySide6 と Pillow、作画には対応する ComfyUI とモデルが必要です。**Imagine → コミック・マンガ** から開くと、現在のセッションに接続します。

1. **新規** で原案や脚本を渡すと、選んだ言語モデルが絵コンテを作ります。自分で作る場合は **手動の絵コンテ** を選んで自動作画を解除します。手持ちの絵の配置に言語モデルは不要です。
2. 1行に1コマずつ、場面、セリフ、カンマ区切りの登場人物、物の変化を入力します。場面を英語で書けば翻訳を省けます。セリフは別レイヤーです。
3. **作品** で画風、読む方向、人物の参照画像を設定します。タイトルとページ番号は別々に切り替えられます。**コマを配置** は手動の配置を置き換えます。Ctrl+Z で戻せます。

```text
A courier at the gate | 手紙？ | Mina | letter=sealed
Close-up of an opened envelope | 読んで。 | Mina | letter=open
```

## 作画と確認

まず1コマを試します。**新しい場面 · MOSS** は対応モデルでノイズから描き、人物、場所、画風の参照画像を合計6枚まで使えます。ポーズが似すぎたら強度を下げます。部分修正には **キャラクターと参照画像** を選びます。停止はコマの区切りで反映され、完成した絵は残ります。

カラー作品では背景と人物を分けられます。輪郭を確認し、必要なら **候補** から元の絵を選びます。画像確認には視覚対応モデルが必要です。クラウドを選ぶと、文章や参照画像が外部に送られる場合があります。人物 LoRA の学習には異なる画像3～24枚、対応する分割モデルと ComfyUI の学習ノードが必要です。

## コマの中のエリザと自画像

エリザが登場するコマにだけキャラクターカードを追加します。背景を選ぶ際、Imagine は今回登場しない人物が写ったコマを候補から外します。漫画の編集には所有者の自画像用の資料を自動で使いません。

MOSS で自画像を描く場合、所有者はプロファイルの `imagegen/eliza/` に任意の PNG を置けます。外見には `design.png` と `expressions.png`、照明には `night.png`、`music.png`、`workshop.png`、`cinema.png` を使います。「ピアノを弾く自分の姿を描いて」と頼んでみてください。参考画像や別の画風を指定すると自動選択は行いません。個人の参考画像は同梱されません。

初期設定では作品を保持します。空き容量が不足したときに古いファイルをゴミ箱に移してよい場合は、大切な作品を別の場所に保存してから、`ely.toml` の `[imagegen]` に `auto_cleanup_on_low_disk = true` を設定します。

## 保存と移動

プロフィールの `comics/<id>/book.json` と同じフォルダーに画像、履歴、`exports` が保存されます。別のウィンドウで編集された場合は最新版を開き直します。閲覧用は PDF または CBZ、ページ単位では PNG または WebP を選びます。編集を続けるには ZIP を別のフォルダーに展開し、`book.json` を開きます。共有前に下絵、セリフ、参照画像を確認してください。
