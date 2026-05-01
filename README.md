# QBot Agent 校园智能客服机器人

QBot 是一个面向 QQ 群的校园智能助手。项目基于最新的 Agent 架构重构，使用 FastAPI 接收 QQ Bot webhook，通过 Kafka 解耦消息接收、AI 处理和消息发送，使用 Redis 做幂等、限流和上下文记忆存储，并接入 SiliconFlow 兼容 OpenAI API 的大模型能力。

## 使用展示

- AI智能助手：
![img4.webp](img_show%2Fimg4.webp)

![img5.webp](img_show%2Fimg5.webp)

## 核心特性

- **多 Agent 意图路由架构**：基于大模型的 Intent Router 自动分发请求，支持闲聊（Chit-chat）、查老师（Teacher Query）、问校园（Campus Info）及复杂任务规划（Plan-and-Execute）等多种 Skill 技能。
- **MCP 工具标准**：标准化 Agent 工具调用（Model Context Protocol），支持工具隔离与动态挂载。包含工具：教师电话查询、RAG 知识库查询、图片检索发送、长任务中间态消息反馈。
- **智能对话记忆**：基于 Redis 的群聊上下文动态组装，精准提取单用户最近 10 分钟发言并附带群内全局背景，多轮对话更连贯。
- **高阶 RAG 知识库**：
  - 支持 `simple` 关键词和 `embedding` 向量检索。
  - 引入 BGE Reranker 模型重排机制，大幅提高知识检索精准度。
- **高可用消息流水线**：
  - Webhook 接入，默认处理 `shou` 开头指令。
  - Kafka 异步化缓冲，大模型缓慢生成也不阻塞 Webhook。
  - Redis 防重、防并发、发送幂等及全局频率限流。
  - 多 QQ 账号发送池（按 `bot_id` 优先分配或轮询）。

## 项目结构

```text
.
+-- app/
|   +-- api/                    # FastAPI 路由
|   +-- agent/                  # Agent、工具调用、RAG 知识库
|   +-- common/                 # 发送账号等公共配置
|   +-- message_service/        # 接收、处理、发送消息的流水线
|   +-- search_service/         # 教师信息和图片资源服务
|   +-- utils/                  # Kafka、Redis、SQLite、日志工具
|   +-- config.py               # 环境变量配置
|   +-- main.py                 # 应用入口
+-- qbotdocker/
|   +-- docker-compose.yml      # Redis + Kafka 本地依赖
+-- img_show/                   # README 展示图片
+-- .env.example                # 环境变量示例
+-- requirements.txt
+-- README.md
```

运行时会自动创建并使用以下本地目录，它们默认不会提交到 git：

- `app/datas/`：SQLite 数据库、知识库、图片目录索引、向量索引
- `app/static/`：可由机器人发送的静态图片资源
- `app/logs/`：日志目录

## 环境要求

- Python 3.10+
- Docker / Docker Compose
- 可访问 SiliconFlow API 的网络环境
- 一个兼容 OneBot / go-cqhttp 风格 HTTP API 的 QQ Bot 服务

## 快速启动

1. 安装 Python 依赖：

```bash
pip install -r requirements.txt
```

2. 启动 Redis 和 Kafka：

```bash
cd qbotdocker
docker compose up -d
cd ..
```

3. 创建本地环境变量文件：

```bash
cp .env.example .env
```

按需修改 `.env`，至少需要配置：

```env
SILICONFLOW_API_KEY_chat=sk-xxx
SILICONFLOW_API_KEY_embedding=sk-xxx
BOT_QQ=123456789
PUBLIC_BASE_URL=http://127.0.0.1:8080
```

4. 配置 QQ 发送账号：

编辑 `app/common/response_account.py`：

```python
RESPONSE_ACCOUNTS = [
    {"qq": "你的机器人QQ号", "port": 3000},
]
```

这里的 `port` 需要对应本机 QQ Bot HTTP API 的端口。QBot 发送群消息时会请求：

```text
http://127.0.0.1:{port}/send_group_msg
```

5. 启动 QBot：

```bash
python -m app.main
```

默认服务地址为：

```text
http://127.0.0.1:8080
```

## Webhook 配置

在 QQ Bot 端把上报地址配置为：

```text
POST http://你的服务地址:8080/message
```

QBot 当前只接收群消息，并且只处理以 `shou` 开头的内容。例如：

```text
shou 今天有什么校园通知？
shou 查询张三老师的联系方式
```

接口返回：

```json
{"status": "accepted"}
```

或：

```json
{"status": "ignored"}
```

`ignored` 通常表示消息类型不支持、没有命中触发词、内容为空或重复消息。

## 消息流程

```text
QQ Bot webhook
      |
      v
FastAPI /message
      |
      v
MessageReceiver (校验群消息/CQ码解析/触发词/Redis去重)
      |
      v
Kafka topic: qq_messages
      |
      v
MessageProcessorPool (多 worker 并发消费)
      | -> 提取 Redis Context 记忆
      | -> Intent Router 意图路由
      | -> Agent Orchestrator (Tool Call / RAG + Rerank)
      | -> 异步返回/发送阶段性消息 (Kafka)
      v
Kafka topic: qq_send_messages
      |
      v
MessageSender (发送账号池轮询/防重复发送/HTTP Call)
      |
      v
QQ 群
```

## RAG 知识库

默认知识库目录：

```text
app/datas/knowledge/
```

将 `.txt` 文件放入该目录。单个文件内可以用 `###` 分隔多个知识片段：

```text
第一段知识内容

###

第二段知识内容
```

构建索引：

```bash
python -m app.agent.rag
```

生成的索引默认位于：

```text
app/datas/vector_store/
```

RAG 后端通过 `.env` 的 `RAG_BACKEND` 控制：

```env
RAG_BACKEND=auto
```

可选值：

- `auto`：如果配置了 embedding key，则使用向量检索，否则使用 simple
- `embedding`：使用 SiliconFlow embedding 接口构建向量索引
- `simple`：使用本地关键词检索，不依赖 embedding 接口

## 教师信息库

教师信息默认读取 SQLite：

```text
app/datas/teacher_data.db
```

也可以通过 `.env` 指定：

```env
DB_PATH=D:/path/to/teacher_data.db
```

代码会查询表 `data`，字段包括：

```text
name, department, telephone, landline, email
```

## 图片资源

可发送图片放在：

```text
app/static/
```

支持格式：

```text
.png, .jpg, .jpeg, .gif, .webp, .bmp
```

应用启动时会扫描图片并写入目录索引：

```text
app/datas/image_resources.txt
```

图片发送依赖 `PUBLIC_BASE_URL`，因为 QQ Bot 最终拿到的是类似下面的 URL：

```text
http://127.0.0.1:8080/static/example.png
```

如果 QBot 和 QQ Bot 不在同一台机器，请将 `PUBLIC_BASE_URL` 改成 QQ Bot 能访问到的地址。

## 常用环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SILICONFLOW_API_KEY_chat` | 空 | 聊天模型 API key |
| `SILICONFLOW_API_KEY_embedding` | 空 | embedding 与 reranking API key |
| `SILICONFLOW_BASE_URL` | `https://api.siliconflow.cn/v1` | SiliconFlow API 地址 |
| `ROUTER_MODEL` | `deepseek-ai/DeepSeek-V3` | 意图路由判定模型 |
| `CHAT_MODEL` | `Pro/zai-org/GLM-5.1` | Agent 主力聊天模型 |
| `EMBEDDING_MODEL` | `Qwen/Qwen3-Embedding-4B` | RAG 向量模型 |
| `RERANKING_MODEL` | `Qwen/Qwen3-Reranker-4B` | RAG 检索重排模型 |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Kafka 地址 |
| `INBOUND_TOPIC` | `qq_messages` | 入站消息 topic |
| `OUTBOUND_TOPIC` | `qq_send_messages` | 出站消息 topic |
| `PROCESSOR_WORKER_COUNT` | `3` | AI 处理 worker 数量 |
| `REDIS_HOST` | `localhost` | Redis 主机 |
| `REDIS_PORT` | `6379` | Redis 端口 |
| `APP_HOST` | `0.0.0.0` | FastAPI 监听地址 |
| `APP_PORT` | `8080` | FastAPI 监听端口 |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8080` | 静态资源公网或内网访问地址 |
| `BOT_QQ` | 空 | 机器人 QQ 号 |
| `DAILY_REPLY_LIMIT` | `200` | 每日回复上限，`0` 表示不限制 |
| `RAG_TOP_K` | `4` | RAG 返回片段数量 |
| `RAG_BACKEND` | `auto` | RAG 后端 |

## 本地测试

可以直接向 webhook 发一条模拟群消息：

```bash
curl -X POST http://127.0.0.1:8080/message \
  -H "Content-Type: application/json" \
  -d '{
    "post_type": "message",
    "message_type": "group",
    "self_id": 123456789,
    "message_id": 1,
    "group_id": 10001,
    "user_id": 10002,
    "message": "shou 你好"
  }'
```

如果 Kafka、Redis、模型配置和发送端都正常，消息会进入处理流水线，并最终通过配置的 QQ Bot HTTP API 发送到群里。

## 注意事项

- 不要提交 `.env`，里面包含 API key 和本地部署信息。
- `app/datas/`、`app/static/` 默认被 `.gitignore` 忽略，适合放本地数据库、知识库、图片和索引文件。
- 首次使用 RAG 前需要先放入知识库 `.txt` 并执行 `python -m app.agent.rag`。
- 如果图片无法发送，优先检查 `PUBLIC_BASE_URL` 是否能被 QQ Bot 访问。
- 如果服务启动时报 `No response accounts configured`，请检查 `app/common/response_account.py` 是否配置了发送账号。
