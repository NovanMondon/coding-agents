# coding-agents

自分個人の WSL や Dev Container で、共通の設定とツールを使って Codex で作業を始められるようにするための設定群

## 導入・設定物

- Codex CLI
  - 利用者のCodex がこちらが想定しない方法で導入済みの場合、（同意を確認した上で）新しく導入するCodex CLIを優先的に利用するようにPATHを変更します。
- GitHub MCP
- agent-rollback
- リポジトリのツール群（初回導入時にPATHを設定し、手動利用できるようにする）
  - coding-agents-update
  - set-github-pat
- node/npm（既存のものが利用できる場合はそれを使用する、ない場合に導入）

## 制限

- git が導入されていること

## 導入・更新処理の各タイミング・フロー

### A. 初回導入

WSL 環境では、リポジトリのルートで `tools/coding-agents-install` を実行する。
C記載の、シェル開始時、Codex のセッション開始時の自動更新も導入する。

### B. Dev Container 作成時・自動環境導入

Dev Container の作成時に、自動で設定を導入する。
C記載の、Dev Container の起動・接続時、Codex のセッション開始時の自動更新も導入する。

### C. 日常利用中・自動更新

このリポジトリで管理するツールと設定の変更を自動で反映する。

- WSL のシェル開始時
- Dev Container の起動・接続時
- Codex のセッション開始時

自動更新では、短時間に複数の起動が重なった場合は、更新確認をまとめる。

### D. 手動更新

任意のディレクトリから `coding-agents-update` を実行すると、自動更新のタイミングを待たずに更新を確認し、C と同じ内容を反映する。

## ディレクトリ構成

- tools/ ツール群
- test/ ツールのテスト。回帰テスト中心。管理コストが増えすぎないよう、内容は少な目にしてある。
- codex/ codex cli設定ファイル群

## ツール群

- tools/coding-agents-install A・Bで起動。WSL では利用者が、Dev Container では作成時に Feature が呼ぶ。対象環境の前提を確認し、ツールと共通設定を初回導入する。
- tools/coding-agents-update C・Dで起動。導入済み環境のツールと設定を更新する。
- tools/coding-agents-check-env 他ツールから起動。現在のCodex CLI環境が想定通りかをチェックする。
- tools/set-github-pat github 利用者が起動する。 GitHub の PAT を登録・変更するときに使う。
- tools/agent-rollback-mcp Codex が config.toml の指定に従って呼び出し、対象リポジトリで agent-rollback の MCP サーバーを起動する。
- tools/github-mcp-headers Codex が github 接続時に自動で起動する、トークンを使ってMCP接続するのに必要なツール。config.tomlに記載。

## codex cli設定ファイル群

- AGENTS.md 共有されるエージェントへの命令
- config.toml 共有される設定。 MCP接続設定、デフォルトモデル、画面表示、基本的な権限設定など。
- skills/ 共有されるSKILLS
- hooks.json 共有される自動実行処理群
