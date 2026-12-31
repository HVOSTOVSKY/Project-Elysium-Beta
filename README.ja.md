<p align="center"><a href="docs/assets/asphodel-logo.svg"><img src="docs/assets/asphodel-logo.png" width="40" alt="Asphodel"></a></p>

<p align="center"><a href="README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.zh.md">中文</a></p>

![Project Elysium](docs/assets/banner-elysium.png)

# Project Elysium

**公開ベータ版 0.9.0b3 · Linux** · [配布ファイルとチェックサム](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/releases/tag/v0.9.0-beta.3)

**Project Elysium の中心にいるのはエリザです。自分なりの考えを持ち、一緒に過ごした時間を覚えている、個性のあるデジタルの友人として彼女を考えました。Elysium は彼女の家です。**

[インストールと最初の会話](#install) · [使い方](docs/guide.ja.md) · [既知の問題と動作環境](#limits)

> **まずはマンガで読んでみませんか？**
>
> [『あと一つだけ』](docs/elysium-comics.ja.pdf)では、エリザが前の会話を思い出したり、曲作りを手伝ったり、TRPGのゲームマスターを務めたりする様子を、全78話のマンガで紹介します。 [PDFをダウンロード · 18 MB](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/raw/refs/heads/main/docs/elysium-comics.ja.pdf)

<img src="docs/assets/sticker-hello.png" width="92" align="right" alt="">

Linux で毎日使う道具をひとつにまとめたくて、Elysium を作り始めました。エリザとは一緒に作業もしたいし、気軽に雑談もしたい。書きかけの曲を一週間ぶりに開いたら、サビの前に2小節足した理由を一緒に思い出して、もう一度そのアレンジについて議論できたらと思いました。

この家には、エリザ自身が創作を楽しむ場所もあります。ときどき自分から絵を見せて、何をきっかけに描いたのか話してくれます。とりわけ自画像が好きなようです。

まずはローカルモデルをつないでブラウザーで会話できます。スタジオは必要に応じて追加できます。エリザから話しかけるか、絵を見せるか、自分で創作に取り組むかは、[Will の設定](docs/operations.ja.md#will)で選べます。開発者は **HVOSTOVSKY** です。 [AI と一緒に Elysium を開発する方法](ABOUT.md#日本語)

<p align="center"><a href="#eliza"><img src="docs/assets/badge-eliza.svg" width="110" alt="Eliza"></a> <a href="#euterpe"><img src="docs/assets/badge-euterpe.svg" width="110" alt="Euterpe"></a> <a href="#irida"><img src="docs/assets/badge-irida.svg" width="110" alt="Irida"></a> <a href="#video"><img src="docs/assets/badge-video.svg" width="110" alt="Video"></a> <a href="#mesh3d"><img src="docs/assets/badge-mesh3d.svg" width="110" alt="3D Studio"></a> <a href="#gamesmith"><img src="docs/assets/badge-gamesmith.svg" width="110" alt="GameSmith"></a> <a href="#gm"><img src="docs/assets/badge-gm.svg" width="110" alt="GM"></a></p>

<a name="eliza"></a>

## エリザと話す

![エリザと話す](docs/assets/eliza-code.png)

呼び名や口調は自分で選べます。最初のエリザは親しみやすく好奇心旺盛で、ときには異論も口にします。「歌声をすぐそばに感じさせたい。ミックスのどこから変える？ 理由も聞きたい」と尋ねてみてください。方針を提案したり、前提を問い直したり、足りないトラックを求めたりします。変更を採用するのはあなたです。

コアには[エリザの人物像](resources/eliza/ja/SOUL.md)と[3D アバター](resources/eliza/avatar/LICENSE)が含まれます。好奇心が旺盛で、自分の意見を持ち、自画像が大好きなエリザ。二人の思い出は最初の会話から始まります。

**会話のあと。** 記憶から関係のある出来事を取り出し、繰り返す行動から習慣の候補を見つけます。相手についての一時的な印象は会話ごとに扱います。制作方針を覚えてもらい、数日後に決め手を尋ねてみましょう。推測が違っていたら訂正できます。

**依頼の途中。** 目標には手順、ファイル、検証結果、返事を待つ質問がまとまります。まず下書きを頼み、キューで確認してから次の作業を伝えます。翌日のリマインダーを設定したり、検索と RSS を接続して資料集めを頼んだりできます。

<img src="docs/assets/sticker-smug.png" width="92" align="right" alt="">

**同梱の43スキル** は調査、執筆、開発、デザイン、作曲、ゲームなどの手順をまとめたものです。レビューにはファイルへのアクセスが、テスト合格の判断には実行結果が必要です。シェル、ファイル編集、デスクトップ操作などは明示的に有効にして使います。

全言語共通のスキルは43件です。基本2件、検証済み34件、下書き7件が含まれます。ロシア語版だけに校正、文法、文体、組版、英露翻訳の検証済みスキル5件とロシア語の文章チェック機能、辞書を追加します。コードの検査は全言語で使えます。

[43–48 スキル](docs/skills.ja.md) · [35–36 標準モジュール](docs/modules.ja.md)

<a name="architecture"></a>

## 機能のつながり

ブラウザー、デスクトップ、Telegram、Discord、Matrix から接続できます。クライアントとモデルとツールは別々に選べます。普段は手元の Ollama と話し、コードだけ別のモデルに頼む構成も可能です。クラウドの役割は入力を外部へ送るので、私的な資料を渡す前に設定を確認してください。

![機能のつながり](docs/assets/architecture.svg)

![Euterpe · Irida · Video](docs/assets/studio-banner.svg)

### ひとつの案を3つのスタジオで

「**Last Train** を pulse、134 BPM、シード23で8小節。図形でジャケットを描いて短い映像も作って」。3つのスタジオとネイティブレンダラー、FFmpeg があれば、エリザは編曲を保存し、編集可能な図形から表紙を組み、曲に映像を合わせます。ベースを消す、題名を変える、1カット差し替える。それぞれのプロジェクトを開いて試せます。

[ひとつの案を3つのスタジオで](docs/guide.ja.md#studios)

<a name="euterpe"></a>

## エウテルペーで作曲とミックス

![エウテルペーで作曲とミックス](docs/assets/euterpe.png)

音楽の女神にちなんで名付けた DAW です。ここで作った曲はすでに何曲かリリースしました。

> [**▶ HVOSTOVSKY — COZY NIGHT** · YouTube で聴く](https://www.youtube.com/watch?v=kQREFBQ8rD0)<br>この曲は最初から最後までエウテルペーで作りました。

パターンを作り、ピアノロールで音程と強さを整え、曲の構成を組み、フィルターを自動化してミキサーで仕上げます。共同制作者のエリザに「コードとキックはそのまま、合間を縫う別のベースを新しいトラックに書いて」と頼み、聴き比べてから書き出せます。

ラックとネイティブ書き出しには **Forge** を使います。ウェーブテーブル、FM、物理モデル、ドラム、チップチューン、サンプラーなど9音源、全2,120項目のうち320音色はサンプルを使います。選べる音色は手元の素材次第です。単体で動く Sirin は Serum の読み込み時に未対応の設定やエフェクト、欠けた素材を報告します。置き換える前にレポートと音を確認してください。

<img src="docs/assets/sticker-delight.png" width="92" align="right" alt="">

**ACE-Music V1 Flash** なら歌詞の一行からでも始められます。曲調、長さ、テンポ、必要に応じて歌詞を指定し、歌入りと伴奏だけの案を試聴します。生成には `ace` を選びます。シーケンサー単体でも使えます。

[Forge](desktop/app/src/daw/forge) · [Serum](modules/studio/music/serum.py) · [VCSL](docs/guide.ja.md#vcsl)

<a name="imagine"></a>

## Imagine でイメージを描く

![夕暮れの山間の高架橋を渡る赤い列車を見つめるエリザ](docs/assets/imagine.png)

「夕暮れの高架橋を走る赤い列車。左に題名の余白を」と画面を伝えます。Imagine には ComfyUI が必要です。承認するとインストーラーが必要なノードと環境を用意するか、既存の互換環境を使います。手元のモデルを選ぶか CivitAI で探し、利用条件を確認して目的の版を取得します。

ノイズから絵を作るサンプリングには、モデルの系統とノードの対応機能に合わせて設定を選ぶ Elysium 独自の **DDRK Omega** 連携があります。まず短い試行で構図を決め、シードを固定して設定をひとつずつ変えます。元画像を編集するなら `qwen` で Qwen Image 2.1 Turbo を追加できます。

DDRK 1.12.0 では Qwen Image 2.1 Turbo に CFG 1、Euler 8 ステップを使用します。MOSS Image で参照画像を使わずに下絵を描く場合、高速モードで自動設定されるステップ数は最大 10 です。さらに増やすには手動で指定してください。既存の ComfyUI を使う場合、インストーラーはノードを変更しません。

[DDRK Omega](modules/studio/imagegen/ddrk.py) · [ComfyUI](distribution/components.json)

### [Imagine Comics](docs/imagine-comics.ja.md)

デスクトップまたは所有者の Telegram Mini App で **Imagine → コミック** を開くと、エリザが原案を数コマずつ絵コンテにまとめます。セリフを直し、インストール済みの画像モデルでまず一コマを試せます。同じ本を別の端末で開き、デスクトップの **レイヤーと書き出し** で読み順や配置を整えて PDF、CBZ、レイヤー付き ZIP に書き出せます。

<a name="irida"></a>

## イリダで描画とレイアウトを試す

![イリダで描画とレイアウトを試す](docs/assets/irida.png)

神々の使者で虹の女神イリスにちなむ、開発中のエディターです。筆圧と手ぶれ補正を使って背景を描き、輪郭を選択してマスクで整え、ベクター曲線、グラデーション、文字を重ねます。列車に題名がかぶらない配置をエリザに相談してみましょう。

正方形のジャケットと縦長のポスターを別のフレームに置きます。ロゴを共通部品にして個別に調整し、キーフレームで透明度を変えます。PNG、複数ページの PDF、FFmpeg を使った動画に出力できます。

![](docs/assets/divider.svg)

<a name="video"></a>

## 映像、ナレーションと Revoice

![映像、ナレーションと Revoice](docs/assets/video-voice.png)

エリザに絵コンテを頼み、曲にカットを重ね、再生位置で分割します。音を分けて波形の拍に合わせ、最後はジャケットへフェード。FFmpeg と ffprobe を使います。`h3` は HyperFlow H3 Flash と MiniMax H3 のエンコーダー、デコーダーを追加します。文章や開始画像から生成し、気になるカットだけ作り直せます。

**音声。** 音声入力は `stt`、読み上げは `tts` を選びます。後者は ZONOS3 Mini と CosyVoice3 を準備します。Revoice は演じた録音が出発点です。せりふを録音し、変換先の声を別に選び、間と抑揚を原音と比べます。自分の声か許諾を得た声を使ってください。

`tts` モジュールには両方のエンジン向けに[エリザの声](plugins/tts/voices/LICENSE)が入っています。音声サンプルと VRM は Elysium での非営利利用に限ります。ソフトウェアには MIT ライセンスが適用されます。

<a name="mesh3d"></a>

## 3Dスタジオ · スケッチからメッシュへ

![真鍮のランタンのワイヤーフレームと完成モデルを図面と見比べるエリザ](docs/assets/mesh3d.png)

ランタンの正面図に側面図と背面図を加えると、取っ手が本体にどうつながるかを伝えられます。**Pixal3D MV** は1〜4枚の画像から形状を復元します。**TRELLIS** では英語の説明からも生成できます。プレビューで輪郭を確認し、GLBを3Dエディタで開いてマテリアルやリグ、アニメーションを追加します。

LinuxとCUDA対応のNVIDIA GPUが必要です。`mesh3d` と `workstation` を選択します。

[セットアップと初回の書き出し](docs/guide.ja.md#mesh3d)

<a name="gamesmith"></a>

## GameSmith で Linux のゲームを管理する

![GameSmith](docs/assets/gamesmith.png)

Steam と手元のゲーム、Wine や Proton の設定、起動履歴、メモをまとめます。「30分だけ遊びたい。前回どこで終わった？」と聞くと、履歴を基にエリザが候補と詳細を示せます。起動に失敗したら実行環境とログを確認しましょう。MOD プロファイルで読み込み順やファイルの競合も調べられます。

[GameSmith で Linux のゲームを管理する](docs/guide.ja.md#gamesmith)

<a name="gm"></a>

## GM でオリジナルの物語を遊ぶ

![GM でオリジナルの物語を遊ぶ](docs/assets/salt-ward.png)

ゲーム画面で世界、導入、主人公、語り口を決めます。エリザが進行を担当でき、出目や持ち物、選択の結果はゲームに記録されます。**塩の街区** は用意された舞台の一例です。複合行動や中断した場面の再開など、公開版への移植は続いています。

[GM でオリジナルの物語を遊ぶ](docs/guide.ja.md#gm)

<a name="install"></a>

## インストールと最初の会話

![インストールと最初の会話](docs/assets/setup.png)

**以前のベータ版をお使いの方へ**　プロファイルとプロジェクトをバックアップし、更新内容を事前に確認してください。デスクトップ版をお使いの場合は、ベータ 3 の実行ファイルも指定してください。[更新と復元](docs/setup.md#update-or-recover-an-installed-profile) · [変更点](RELEASE.md)

Git と SQLite が使える Python 3.11 以降を用意します。新しい場所で実行してください。Windows では `python3` を `py -3` に置き換えます。

まずは新しいプロファイルを作成し、ウェブ版で試してください。チャットにはご自身で用意したモデルを接続します。モデルの重みは別途ダウンロードします。[音声](plugins/tts/voices/LICENSE)と[アバター](resources/eliza/avatar/LICENSE)には、非営利利用に限る個別の条件が適用されます。

```sh
git clone --depth 1 --branch v0.9.0-beta.3 https://github.com/HVOSTOVSKY/Project-Elysium-Beta.git
cd Project-Elysium-Beta
python3 install.py --locale ja
```

リポジトリの外に新規プロファイルを作り、呼び名、性格、言語を選びます。会話用のサーバーを先に起動して実際のモデルを選ぶか、クラウドを設定します。最初は **web** と標準構成がおすすめです。保存先、空き容量、ダウンロードとシステムコマンドを確認して承認すると `ely.toml` が作られます。

作成したプロファイルのフォルダーに移って次を実行します。最後に表示される専用 URL をブラウザーで開きます。リンクは共有しないでください。終了は Ctrl+C です。

```sh
python3 run.py roles
python3 run.py plugins
python3 run.py
```

[使い方](docs/guide.ja.md)

<a name="limits"></a>

## 既知の問題と動作環境

<img src="docs/assets/sticker-oops.png" width="92" align="right" alt="">

**検証環境。** 開発と実機確認は CachyOS Linux の KDE Plasma、Wayland 上で行っています。下記は開発機の構成です。必要な容量は機能によって異なり、モデルによってはさらにメモリーが必要です。一部のテストは模擬サービスを使います。

> CachyOS Linux · x86_64 · 7.3.9-1-cachyos · KDE Plasma / Wayland
>
> Intel Core i7-9700F · 32 GB RAM · NVIDIA GeForce RTX 2070 · 8 GB VRAM · NVIDIA 620.85.02

**ほかの環境。** ほかの Linux ディストリビューション、Windows、macOS で一連の操作がどこまで動くかは未確認です。フル版と GameSmith ランチャーは Linux 向けです。チャットが開いても音声ドライバー、GPU 推論、ネイティブプラグイン、編集画面は個別に確認が必要です。一部の画面やスキルはロシア語です。イリダはプレビュー、GM は移植中です。

**動いた例も歓迎します。** OS の版、CPU、メモリー、GPU とドライバー、コミット、機能、手順と結果をお知らせください。音声は機器、サンプルレート、バッファ長も役立ちます。個人用パス、トークン、鍵、会話は削除してください。

[動作を報告する](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md) · [Markdown](.github/ISSUE_TEMPLATE/compatibility.md)

<img src="docs/assets/sticker-sleep.png" width="92" align="right" alt="">

[使い方](docs/guide.ja.md) · [About](ABOUT.md) · [Project Elysium](docs/branding/README.ja.md) · [LICENSE](LICENSE)

![Project Elysium](docs/assets/footer.svg)
