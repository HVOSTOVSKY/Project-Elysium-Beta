[English](skills.md) · [Русский](skills.ru.md) · [日本語](skills.ja.md) · [中文](skills.zh.md)

[Project Elysium](../README.ja.md) · [使い方](guide.ja.md)

# スキル一覧

エリザは依頼に合った手順を最大2件提案し、ツールの使用時にも関連するスキルを案内します。下書きは名前を指定して確認できます。自動提案と意味検索には承認済みの版だけを使用します。使った手順は同じセッションで一度評価できます。未評価は失敗に数えません。起動時には配布版と確認でき、付属ファイルも一致する場合に限り更新します。個人の編集内容は保持され、以前の版は履歴に残ります。履歴には元の依頼が表示されます。エリザに届くスキルの案内は、その作業を行ったセッション内に限られます。

ローカルモデルの応答が遅い場合は、[サーバーのメモ](../bundled_skills/llama-tuning/flags.md) で入力処理と生成の時間を比較できます。[Python のチェックリスト](../bundled_skills/python-craft/checklist.md) では書き込み失敗時の処理や会話の分離を確認できます。[プレゼンテーションの資料](../bundled_skills/presentation-design/lib/README.md) では画面操作とマークアップの対応、単独の HTML ファイルをオフラインで確認する手順を紹介しています。

依頼やツールの実行結果にヒントが追加されると、同じチャットの同じセッションでは、そのスキルを30分間再提案しません。処理がタイムアウトしたりエラーになったりした場合は、次の関連する依頼で再び提案できます。

**必要な節だけを読む。** プロジェクトを提出する前に、エリザに最終確認を頼んでみてください。`skill_load(name="project-workflow", section="Verification")` では最終確認の節だけを読み込みます。大文字と小文字を区別せずに見出しの完全一致を優先し、該当する見出しがなければ最初に部分一致した節を使います。下位の節も含まれます。

**いつの検査結果ですか？** エリザに夜間チェックの下書き `nightly-tests`から「Check the date before reporting a result」を開くよう頼みます。スケジューラは実行を予約した日に `tests_day` を記録します。結果の日付は `tests.at` を現地時間に変換して確認してください。`installed` の成功は導入済みのファイルとモジュールに関するものです。機能に不具合があれば、該当するテストの結果を確認します。

写真の背景を消して眼鏡を残したい場合は、`image-prompting` の **Edit a photo or reuse a reference** を開きます。部分修正には、この会話にある元画像と編集指示が必要です。[Imagine Comics](imagine-comics.ja.md) で別の角度から描くときは、採用した画像を参考に新しいシーンを準備します。

**タグが一致しない場合**　意味検索の索引が準備できていれば、エリザは日本語、英語、ロシア語、中国語の依頼に合うスキルを1件提案できます。対象は所有者の標準チャットとローカルのウェブチャットです。事実や教訓と分けて手順を比較します。`プロンプト：` 以降の文章は元のメッセージに残り、スキルの検索には使われません。

**フィードバックの仕組み**　エリザが一つの作業で二つのスキルを使った場合、それぞれを個別に評価できます。評価の対象は、そのセッションで読んだ版です。同じターンに節を読み直しても再評価はできません。下書きと中断した作業は対象外です。改訂後は新しい版を読んで使ってから評価します。

**絵コンテから章を作る**　3コマの作例 (`image-prompting`)を [Imagine Comics](imagine-comics.ja.md) に貼り付けると、画像を生成せずにセリフや小道具の変化を確認できます。DDRK の手引き (`draw-settings`)で、2回目の処理が行われる条件とステップ数による計算方法の違いを確認できます。

**ライブラリの更新**　起動時に Skills が手順書と添付ファイルを照合します。過去の配布版と一致する場合は旧版を履歴に残して更新します。手順書を編集した場合や自分のファイルを追加した場合はフォルダーがそのまま残ります。新しい手順を取り込む前に配布版と比較してください。

**2 小節で試す**　エリザに `music-composer` の `Replace a measure safely` を開くよう頼みます。譜例のコピーで第 1 小節だけを書き換え、第 2 小節がラで始まりミで終わることを確かめます。置換時に範囲を省略すると、選んだ声部のトラック全体が書き換わります。

全言語共通のスキルは43件です。基本2件、検証済み34件、下書き7件が含まれます。ロシア語版だけに校正、文法、文体、組版、英露翻訳の検証済みスキル5件とロシア語の文章チェック機能、辞書を追加します。コードの検査は全言語で使えます。

**同梱の43スキル** は調査、執筆、開発、デザイン、作曲、ゲームなどの手順をまとめたものです。レビューにはファイルへのアクセスが、テスト合格の判断には実行結果が必要です。シェル、ファイル編集、デスクトップ操作などは明示的に有効にして使います。

**プレゼンテーションの準備**　目的に合わせて [31 種類の HTML テンプレート](../bundled_skills/presentation-design/templates/index.md) から選べます。サンプルの本文はロシア語です。聞き手に合わせて本文、ラベル、数値の表記を調整するようエリザに依頼してください。各サンプルはローカルフォントでオフライン表示できます。パビリオンの例ではスライダーで時刻と日陰の割合を確認できます。3D 表示のボタンを押した場合のみ unpkg.com に接続します。

**下書きを試すには。** `daily-planning`を手動で開き、明日の09:30に書類を持って行くようエリザに頼みます。現地の日付と時刻、通知先のチャットを確認し、予定されているリマインダーの一覧を開いてください。日時は未来の現地時刻を `YYYY-MM-DD HH:MM` 形式でも指定できます。平日の朝に定期配信する場合は、タスク一覧と Telegram の個人チャットへの配信を確認してください。登録後もモデルの起動を待っている場合があります。

| ID | 用途 | 段階 |
| --- | --- | --- |
| [project-workflow](../bundled_skills/project-workflow/SKILL.md) | 目標と工程、受け入れ条件 | 検証済み |
| [long-task](../bundled_skills/long-task/SKILL.md) | 中断した依頼の再開 | 検証済み |
| [daily-planning](../bundled_skills/daily-planning/SKILL.md) | 制約に合わせた一日の予定 | 下書き |
| [memory-hygiene](../bundled_skills/memory-hygiene/SKILL.md) | 記憶の検証と重複整理 | 検証済み |
| [web-research](../bundled_skills/web-research/SKILL.md) | 情報源の比較と出典 | 検証済み |
| [data-analysis](../bundled_skills/data-analysis/SKILL.md) | データの確認と仮説検証 | 検証済み |
| [explaining](../bundled_skills/explaining/SKILL.md) | 例を使った仕組みの解説 | 検証済み |
| [music-composer](../bundled_skills/music-composer/SKILL.md) | モチーフの展開と編曲 | 検証済み |
| [studio-workflow](../bundled_skills/studio-workflow/SKILL.md) | 制作ツール間の受け渡し | 下書き |
| [voice-workflow](../bundled_skills/voice-workflow/SKILL.md) | 録音準備とテイク比較 | 下書き |
| [image-prompting](../bundled_skills/image-prompting/SKILL.md) | 被写体、構図、光の指定 | 検証済み |
| [draw-settings](../bundled_skills/draw-settings/SKILL.md) | サンプリング、解像度と速度 | 検証済み |
| [design-direction](../bundled_skills/design-direction/SKILL.md) | 配色と視線誘導 | 検証済み |
| [ui-ux-design](../bundled_skills/ui-ux-design/SKILL.md) | 操作手順と画面状態の設計 | 検証済み |
| [presentation-design](../bundled_skills/presentation-design/SKILL.md) | 発表の構成とスライド設計 | 検証済み |
| [telegram-ux](../bundled_skills/telegram-ux/SKILL.md) | スマホで読みやすい会話 | 検証済み |
| [longform](../bundled_skills/longform/SKILL.md) | 長文の構成と推敲 | 基本 |
| [storytelling](../bundled_skills/storytelling/SKILL.md) | 場面と物語の展開 | 検証済み |
| [russian-editing](../bundled_skills/russian-editing/SKILL.md) | ロシア語原稿の編集 | 検証済み |
| [russian-grammar](../bundled_skills/russian-grammar/SKILL.md) | ロシア語の文法確認 | 検証済み |
| [russian-style](../bundled_skills/russian-style/SKILL.md) | ロシア語の文体調整 | 検証済み |
| [russian-typography](../bundled_skills/russian-typography/SKILL.md) | ロシア語の記号と空白 | 検証済み |
| [translation-en-ru](../bundled_skills/translation-en-ru/SKILL.md) | 英露翻訳 | 検証済み |
| [gamesmith-guide](../bundled_skills/gamesmith-guide/SKILL.md) | Linux ゲーム起動の診断 | 下書き |
| [gm-campaign](../bundled_skills/gm-campaign/SKILL.md) | キャンペーンの準備と進行 | 基本 |
| [gm-system-dev](../bundled_skills/gm-system-dev/SKILL.md) | ゲームルールの開発と検証 | 検証済み |
| [code-ladder](../bundled_skills/code-ladder/SKILL.md) | 実装を検証可能な手順に分ける | 検証済み |
| [code-reading](../bundled_skills/code-reading/SKILL.md) | 未知のコードの流れを追う | 検証済み |
| [app-scaffold](../bundled_skills/app-scaffold/SKILL.md) | 最初に動くアプリの骨格 | 検証済み |
| [web-frontend](../bundled_skills/web-frontend/SKILL.md) | ブラウザー画面の実装 | 検証済み |
| [python-craft](../bundled_skills/python-craft/SKILL.md) | 保守しやすい Python | 検証済み |
| [sqlite-craft](../bundled_skills/sqlite-craft/SKILL.md) | クエリとスキーマ変更 | 検証済み |
| [http-integration](../bundled_skills/http-integration/SKILL.md) | API 連携と障害対応 | 検証済み |
| [shell-linux](../bundled_skills/shell-linux/SKILL.md) | 環境に合うコマンド | 検証済み |
| [git-workflow](../bundled_skills/git-workflow/SKILL.md) | 作業ツリーと履歴の確認 | 検証済み |
| [debugging](../bundled_skills/debugging/SKILL.md) | 不具合の再現と切り分け | 検証済み |
| [testing](../bundled_skills/testing/SKILL.md) | 回帰テスト作成 | 検証済み |
| [performance](../bundled_skills/performance/SKILL.md) | 変更前後の性能測定 | 検証済み |
| [refactoring](../bundled_skills/refactoring/SKILL.md) | 動作を保つ構造改善 | 検証済み |
| [code-review](../bundled_skills/code-review/SKILL.md) | 変更による不具合の確認 | 検証済み |
| [security-review](../bundled_skills/security-review/SKILL.md) | リリース前の保護設定の確認 | 検証済み |
| [self-diagnosis](../bundled_skills/self-diagnosis/SKILL.md) | 回答と操作記録の照合 | 検証済み |
| [nightly-tests](../bundled_skills/nightly-tests/SKILL.md) | 夜間テストの要約 | 下書き |
| [llama-tuning](../bundled_skills/llama-tuning/SKILL.md) | ローカルモデルの設定と速度 | 検証済み |
| [elysium-craft](../bundled_skills/elysium-craft/SKILL.md) | モジュールの作成と検証 | 下書き |
| [self-improve](../bundled_skills/self-improve/SKILL.md) | 所有者に改善案を提出 | 検証済み |
| [skill-authoring](../bundled_skills/skill-authoring/SKILL.md) | 手順をスキルにまとめる | 検証済み |
| [skill-assessment](../bundled_skills/skill-assessment/SKILL.md) | スキルが役立つ条件の評価 | 下書き |

[Project Elysium](../README.ja.md) · [使い方](guide.ja.md)
