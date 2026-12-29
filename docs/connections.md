# Connect a model

[English](guide.md#models) · [Русский](guide.ru.md#models) · [日本語](guide.ja.md#models) · [中文](guide.zh.md#models)

The [profile installer](setup.md) writes [roles.chat] and optional role sections to `ely.toml`. These take precedence over the single connection in `connection.json`. Edit those sections to change an installed role. The `ely-connect` command below comes with the pip package and is useful for discovering a local server or configuring a standalone core.

[Русский](#русский) · [中文](#中文) · [日本語](#日本語)

Run these commands after installing the preview core. The server must provide a chat completions API. This command connects to an existing service. It never installs or starts a model.

## Local discovery

```sh
ely-connect
ely-connect --save
```

The first command lists model IDs from four loopback endpoints on ports 8000, 8080, 11434 and 1234. It sends only a GET request to each /v1/models endpoint, without credentials or messages. The second command saves a connection only when exactly one result matches. Check that the ID is a chat model. An embedding model or a remote model exposed by a local gateway may also appear.

Choose a specific result by copying its address and model ID. Replace the sample ID in this command.

```sh
ely-connect --url http://127.0.0.1:11434/v1 --model "your-model-id" --context 8192 --save
```

Use the actual context window of the server. The compatible mode estimates token use locally and omits engine-specific sampling fields. Use `--native` only for a server that accepts native sampler and template settings and exposes /tokenize. Native mode can send text for token counting.

## Hosted server

Use an endpoint you trust with conversation content, attachments and tool results. The preview requires HTTPS outside loopback. Set ELY_API_KEY in your environment using your normal secret management method. Do not include a key in the URL. Use `--use-key` with an explicit URL to enable bearer authentication. Only the choice to use a key is saved.

```sh
ely-connect --url https://example.org/api/v1 --model "your-model-id" --use-key --manual --save
```

Replace the example URL and ID. A bare host gets /v1 appended. Include the complete API prefix for a custom path. Omit `--manual` to check the server's model list before saving. Manual setup makes no network requests. The status check still uses the model list and may report unavailable when the endpoint only supports chat. Provider-specific APIs, tool support and context limits vary.

## Change a connection

With `[roles.chat]`, the app ignores `connection.json`, `ELY_MODEL_URL` and `ELY_MODEL_NAME`. Saving a connection still writes the file and prints a reminder.

Without `[roles.chat]`, the profile file `connection.json` overrides the model address, ID, authentication and protocol from ely.toml. It does not edit ely.toml. Use `--save --replace` to replace the saved connection. Restart running clients after changes. To switch back, move connection.json out of the profile. The ELY_MODEL_URL variable bypasses the saved connection. For a temporary override set ELY_MODEL_NAME as well and check ELY_API_KEY, which is used with that URL. ELY_MODEL_NAME alone overrides the model ID.

## Русский

Запусти локальный сервер и выполни `ely-connect`. Для единственного найденного варианта используй `ely-connect --save`. Если моделей несколько, укажи адрес и идентификатор через `--url` и `--model`. Пример приведён выше. Для облака проверь адрес HTTPS, задай ELY_API_KEY и добавь `--use-key`. Ключ в профиль не записывается. Параметр `--manual` пропускает запрос списка моделей. Во время диалога выбранный сервер получает контекст беседы. Для замены подключения укажи `--save --replace` и перезапусти клиент.

## 中文

启动本地服务后运行 `ely-connect`。如果只有一个结果，运行 `ely-connect --save` 保存连接。如果有多个结果，请用 `--url` 和 `--model` 指定地址和模型 ID。连接云端服务时，请确认 HTTPS 地址，设置环境变量 ELY_API_KEY 并添加 `--use-key`。密钥不会写入配置文件。`--manual` 会跳过模型列表查询。聊天时，所选服务会收到对话上下文。更换连接时使用 `--save --replace`，然后重启客户端。

## 日本語

ローカルサーバーを起動して `ely-connect` を実行します。候補が一つの場合は `ely-connect --save` で保存できます。複数ある場合は `--url` と `--model` で接続先とモデル ID を指定します。クラウドを使う場合は HTTPS の接続先を確認し、環境変数 ELY_API_KEY を設定して `--use-key` を追加してください。キーは設定ファイルに保存されません。`--manual` を付けるとモデル一覧の取得を省略できます。チャット中は選択したサーバーに会話の文脈が送信されます。接続先の変更には `--save --replace` を使い、クライアントを再起動してください。
