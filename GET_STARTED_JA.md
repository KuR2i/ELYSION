# はじめての ELYSION

**目標を、計画・担当・成果物・確認の流れに整理する。**
ELYSION は、個人でも複数の役割に分けて仕事を管理できる、ローカルで動くオープンソースのツールです。

## まずは無料で動かしてみる（Windows）

必要なものは Windows PC と Python 3.10 以上です。最初の体験ではアカウント、AIとの通信、追加料金は不要です。

1. [公開版のダウンロードページ](https://github.com/KuR2i/ELYSION/releases)を開きます。
2. Releases の Assets から ELYSION の **source.zip** をダウンロードし、右クリックして「すべて展開」します。開発者向け wheel や GitHub の自動生成 Source code より、名前に preview-source がある配布用 ZIP を選んでください。
3. Python が未導入なら [Python 公式サイト](https://www.python.org/downloads/) から入手します。
4. 配布 ZIP にある `TRY-ELYSION.cmd` をダブルクリックします。初回体験用の新しいフォルダに、サンプルの仕事と計画書が作られます。画面に表示される draft.txt を開いて内容を確認できます。

このデモは「連休中に取り組みたいことを整理する」というサンプルです。実際の AI の回答ではなく、仕事の進め方を整理するオフラインのひな形です。PC内のファイルを勝手に調べたり、通信したり、外部へ投稿したりはしません。

> TRY-ELYSION.cmd が含まれていない旧 v0.1.0-preview では下の手動手順が使えます。旧 ZIP の内容は変更せず、新版でのみ同梱予定です。

## 自分の仕事を作る

展開したフォルダを開き、エクスプローラーのアドレス欄に `cmd` と入力して Enter。以下を1行ずつ実行します。

```bat
py -3 -m elysion_dev --workspace .\my-work init --roles planner,researcher,reviewer
py -3 -m elysion_dev --workspace .\my-work start
py -3 -m elysion_dev --workspace .\my-work plan holiday "連休の予定を整理する" --kind research
py -3 -m elysion_dev --workspace .\my-work work holiday --actor researcher --expected-revision 0 --offline-draft
py -3 -m elysion_dev --workspace .\my-work artifact holiday
py -3 -m elysion_dev --workspace .\my-work stop
```

`py` が見つからない場合は各行の `py -3` を `python` に替えてください。自分の仕事を続けるときは `resume` を使います。一度作った仕事の状態は `queue`、成果物は `artifact` で確認できます。完成物を自分で作って取り込む場合は README の `--artifact-file` と別担当のレビュー手順へ進んでください。

## AI につなぐ場合

オフライン体験とは別に、利用者自身が持つ対応済みの公式 AI CLI を接続する実験的な仕組みがあります。AI アカウントや利用枠は同梱しません。モデルの接続は既定で無効です。

公開配布物で接続確認が済んだ具体的な実行環境・モデルだけをリリースページに記載します。それ以外は実機での成功未確認です。接続手順は `PROVIDERS.md` にあり、隔離環境と利用枠の確認が必要です。現時点ではスマホだけで使えるアプリ、GUI、24時間自律稼働を保証するものではありません。

困ったときは、先にリリースページ記載の対象バージョンと対応環境を確認し、個人情報・認証情報・私的なファイルパスを除いて [Issues](https://github.com/KuR2i/ELYSION/issues) で報告してください。


## 自分向けの役割・人格・業務プロンプトに変更する（任意）

初期設定のままで使えます。言語・キャラクター・人格を固定していません。既存の役割プリセットはそのまま使い、好きな役割名を `my_writer:writer` のように設定できます。

次の例は既に初期化した `my-work` を使います。先に仕事を登録してください（ここでは `holiday`）。

```bat
py -3 -m elysion_dev --workspace .\my-work prompt init
py -3 -m elysion_dev --workspace .\my-work prompt set default --persona "簡潔で分かりやすく"
py -3 -m elysion_dev --workspace .\my-work prompt set preset researcher --duty "根拠を整理する"
py -3 -m elysion_dev --workspace .\my-work prompt set job holiday --instruction "具体案を3つにまとめる"
py -3 -m elysion_dev --workspace .\my-work prompt preview holiday
```

表示された `.elysion/prompt-profiles.json` をメモ帳などで直接編集しても構いません。 `persona`（人格・話し方）、`duty`（職務）、`instruction`（成果物・業務指示）の各欄を設定できます。仕事ごとの設定 ＞ 個別名の役割 ＞ プリセット ＞ 共通設定の順に優先し、空欄なら上位の共通設定を使います。個別役割を追加する場合は、従来どおり停止中に `role-add my_writer:writer`、再開後に `prompt set role my_writer --persona "親しみやすく"` と指定できます。

`prompt preview` は次の選択済み業務文を手元で表示するだけで、AI通信・課金はありません。オンライン処理を明示的に選んだときだけ、選択された設定が業務文に含まれます。パスワードや認証情報、業務に無関係な個人情報を設定ファイルに書かないでください。設定を編集しても権限、承認・課金境界や完了済みの仕事は変わりません。オフラインの計画・確認は引き続きAIアカウント不要です。


## 目的から仕事を進める（BLOOM）

README の goal と signal ファイルで目的を登録した後、BLOOM の前面実行で新しい入力を待ち、仕事の配分・計画・確認を進められます。次の例は AI 通信なしです。

    py -3 -m elysion_dev --workspace .\my-work bloom capacity
    py -3 -m elysion_dev --workspace .\my-work bloom run --ticks 10 --interval 1 --watch --draft
    py -3 -m elysion_dev --workspace .\my-work bloom status

停止は Ctrl+C または別端末の stop を使います。常駐・スケジューラは自動設定しません。既定のローカル作業上限は4ですが、実際の能力・案件設定でも制限され、現在のモデル実行は1作業レーンです。AI 接続は別設定と明示した provider-turns の範囲のみで、利用枠不足・送信結果不明の自動再送はしません。

LttF は関連する現在有効なローカル知識・共有スキル・監査済み経験を役割の範囲内で参照し、REBOOT は独立レビューの結果を自動記録します。任意の Notion 指定1ページ読み取りは既定OFFで、実認証・通信は未確認です。外部エクスポートのsnapshot取り込みとは別です。詳しくは KNOWLEDGE.md。公式 Codex CLI 0.179.0 の限定した実業務と独立評価を確認しています。0.1.1a8 では Hermes の公式設定によるツール選択と模擬受領を確認しました。Hermes の実モデル接続・認証・課金は未確認です。
